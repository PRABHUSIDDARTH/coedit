"""GoogleDriveBackend behaviours the shared contract does not cover, against the fake Drive
(tests/storage_contract/fake_drive.py). Nothing here reaches Google."""

import hashlib

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.models import FileVersion, StorageConnection
from app.services import crypto, gdrive, gdrive_oauth, storage_drive
from app.services.storage import StorageMissing
from app.services.storage_contract import (
    StoragePermissionDenied,
    StorageQuotaExceeded,
    StorageUnavailable,
)
from tests.conftest import register
from tests.storage_contract.fake_drive import CLIENT_ID, CLIENT_SECRET, FakeDrive


class Bytes:
    def __init__(self, data: bytes) -> None:
        self.data = data

    async def read(self, size: int = -1) -> bytes:
        chunk, self.data = self.data[:size], self.data[size:]
        return chunk


@pytest.fixture
def drive(tmp_path, monkeypatch) -> FakeDrive:
    monkeypatch.setattr(gdrive, "_BACKOFF", 0)
    return FakeDrive(tmp_path)


def backend(drive: FakeDrive, refresh: str, **kw) -> gdrive.GoogleDriveBackend:
    return gdrive.GoogleDriveBackend(
        refresh, client_id=CLIENT_ID, client_secret=CLIENT_SECRET, http=drive.client, **kw
    )


async def test_access_token_is_reused_and_folder_is_made_once(drive) -> None:
    refresh = drive.new_account()
    saved: list[str] = []
    b = backend(drive, refresh, on_folder=saved.append)
    for _ in range(3):
        await b.put(Bytes(b"x" * 10), 1000)
    token_calls = [c for c in drive.calls if c == ("POST", "/token")]
    assert len(token_calls) == 1
    assert len(saved) == 1 and b.folder_id == saved[0]
    folders = [f for f in drive.accounts[refresh].files.values() if f.path is None]
    assert len(folders) == 1
    # a second backend (a restart) finds the folder instead of making another
    again = backend(drive, refresh)
    await again.put(Bytes(b"y"), 10)
    assert len([f for f in drive.accounts[refresh].files.values() if f.path is None]) == 1


async def test_objects_use_an_opaque_name_inside_the_coedit_folder(drive) -> None:
    refresh = drive.new_account()
    b = backend(drive, refresh)
    await b.put(Bytes(b"private notes"), 1000)
    (item,) = drive.objects(refresh)
    assert item.name == "coedit-blob"
    assert item.parents == [b.folder_id]


async def test_sha256_is_computed_by_the_client(drive) -> None:
    b = backend(drive, drive.new_account())
    data = bytes(range(256)) * 5000  # spans several upload chunks
    stored = await b.put(Bytes(data), 10**9)
    assert stored.sha256 == hashlib.sha256(data).hexdigest() and stored.size == len(data)
    assert stored.backend == "gdrive"


async def test_revoked_refresh_token_is_denied_and_flags_reconnect(drive) -> None:
    refresh = drive.new_account()
    b = backend(drive, refresh)
    await b.put(Bytes(b"x"), 10)
    drive.accounts[refresh].revoked = True
    b._access = None  # as if the cached access token had expired
    with pytest.raises(StoragePermissionDenied):
        await b.list()
    assert b.needs_reconnect


async def test_expired_access_token_is_refreshed_once_and_the_call_succeeds(drive) -> None:
    refresh = drive.new_account()
    b = backend(drive, refresh)
    stored = await b.put(Bytes(b"data"), 10)
    drive.access.clear()  # Google no longer honours the cached access token
    assert b"".join([c async for c in await b.get(stored.key)]) == b"data"
    assert len([c for c in drive.calls if c == ("POST", "/token")]) == 2


async def test_rate_limits_are_retried_then_reported_as_unavailable(drive, monkeypatch) -> None:
    refresh = drive.new_account()
    b = backend(drive, refresh)
    await b.put(Bytes(b"x"), 10)
    real = drive._drive
    failures = {"left": 2}

    async def flaky(request, body, path, query, acct):
        if path == "/drive/v3/about" and failures["left"] > 0:
            failures["left"] -= 1
            return drive._error(403, "userRateLimitExceeded")
        return await real(request, body, path, query, acct)

    monkeypatch.setattr(drive, "_drive", flaky)
    assert (await b.quota()).measured is True  # two 403 rate limits, then success
    failures["left"] = 99
    with pytest.raises(StorageUnavailable):
        await b.quota()


async def test_full_google_account_is_quota_exceeded_not_unavailable(drive) -> None:
    refresh = drive.new_account()
    drive.accounts[refresh].capacity = 1024 * 1024
    b = backend(drive, refresh)
    with pytest.raises(StorageQuotaExceeded):
        await b.put(Bytes(b"z" * (2 * 1024 * 1024)), 10**9)
    assert drive.objects(refresh) == []


async def test_file_the_user_trashed_in_drive_reads_as_missing(drive) -> None:
    refresh = drive.new_account()
    b = backend(drive, refresh)
    stored = await b.put(Bytes(b"x"), 10)
    drive.accounts[refresh].files[stored.key].trashed = True
    with pytest.raises(StorageMissing):
        await b.get(stored.key)
    assert await b.list() == []


@pytest.mark.parametrize("key", ["../etc/passwd", "a/b", "short", "x" * 200, "id with space", ""])
async def test_keys_that_are_not_drive_ids_never_reach_the_api(drive, key) -> None:
    b = backend(drive, drive.new_account())
    before = len(drive.calls)
    with pytest.raises(StorageMissing):
        await b.get(key)
    await b.delete(key)  # idempotent, and still no request
    assert len(drive.calls) == before


async def test_list_pages_through_every_object(drive) -> None:
    refresh = drive.new_account()
    b = backend(drive, refresh)
    for _ in range(5):
        await b.put(Bytes(b"x"), 10)
    # force paging with a tiny page size
    real = drive._list

    def small(query, acct):
        return real({**query, "pageSize": 2}, acct)

    drive._list = small
    assert len(await b.list()) == 5


# --- through the real download route ------------------------------------------------------------


@pytest.fixture
def configured(drive, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "google_oauth_client_id", CLIENT_ID)
    monkeypatch.setattr(s, "google_oauth_client_secret", SecretStr(CLIENT_SECRET))
    monkeypatch.setattr(s, "google_oauth_redirect_uri", "http://test/cb")
    monkeypatch.setattr(gdrive_oauth, "new_client", drive.client)
    storage_drive._backends.clear()
    return drive


async def drive_file(client, drive: FakeDrive, content: bytes):
    """A file whose only version lives in a (fake) Drive connection of the caller."""
    user = await register(client)
    ws = (await client.post("/api/workspaces", json={"name": "w"})).json()["id"]
    resp = await client.post(
        "/api/files/upload",
        data={"workspace_id": ws},
        files={"file": ("a.txt", b"placeholder", "text/plain")},
    )
    file = resp.json()
    refresh = drive.new_account()
    stored = await backend(drive, refresh).put(Bytes(content), 10**6)
    ciphertext, nonce = crypto.encrypt_storage_token(refresh, user["id"], "gdrive")
    async with SessionLocal() as db:
        conn = StorageConnection(
            user_id=user["id"],
            kind="gdrive",
            account_email="me@x.example",
            ciphertext=ciphertext,
            nonce=nonce,
            scopes="drive.file",
        )
        db.add(conn)
        await db.flush()
        version = await db.scalar(select(FileVersion).where(FileVersion.file_id == file["id"]))
        version.storage_backend, version.storage_key = "gdrive", stored.key
        version.storage_connection_id = conn.id
        await db.commit()
        return file, conn.id, refresh


async def test_download_streams_from_the_owners_drive(client, configured) -> None:
    file, _, _ = await drive_file(client, configured, b"from drive")
    resp = await client.get(f"/api/files/{file['id']}/versions/1/download")
    assert resp.status_code == 200 and resp.content == b"from drive"
    assert "attachment" in resp.headers["content-disposition"]


async def test_download_after_google_revokes_is_502_and_marks_reconnect(client, configured) -> None:
    file, conn_id, refresh = await drive_file(client, configured, b"gone")
    configured.accounts[refresh].revoked = True
    resp = await client.get(f"/api/files/{file['id']}/versions/1/download")
    assert resp.status_code == 502 and resp.json()["detail"] == "Storage is unavailable"
    async with SessionLocal() as db:
        assert (await db.get(StorageConnection, conn_id)).status == "needs_reconnect"
    again = await client.get(f"/api/files/{file['id']}/versions/1/download")
    assert again.status_code == 502  # refused up front now, no call to Google


async def test_download_hides_which_secret_failed(client, configured, caplog) -> None:
    caplog.set_level("DEBUG")
    file, _, refresh = await drive_file(client, configured, b"x")
    configured.down = True
    resp = await client.get(f"/api/files/{file['id']}/versions/1/download")
    assert resp.status_code == 502
    assert refresh not in resp.text + caplog.text and CLIENT_SECRET not in caplog.text


async def test_connection_that_cannot_be_decrypted_is_refused(client, configured) -> None:
    file, conn_id, _ = await drive_file(client, configured, b"x")
    async with SessionLocal() as db:
        conn = await db.get(StorageConnection, conn_id)
        conn.ciphertext = b"\x00" * len(conn.ciphertext)
        await db.commit()
    resp = await client.get(f"/api/files/{file['id']}/versions/1/download")
    assert resp.status_code == 502
