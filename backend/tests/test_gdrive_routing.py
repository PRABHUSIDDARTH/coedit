"""Where new bytes go once a user has chosen Google Drive, quotas, and moving files back.
Fake Drive only (tests/storage_contract/fake_drive.py)."""

from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.models import FileVersion, StorageConnection
from app.services import crypto, quota
from tests.conftest import World, register

CONTENT = b"drive me " * 200


async def connect(drive, user_id: str, *, enabled: bool = True) -> tuple[str, str]:
    """A connection row for `user_id` on a fresh fake Drive account: (refresh, connection id)."""
    refresh = drive.new_account()
    ciphertext, nonce = crypto.encrypt_storage_token(refresh, user_id, "gdrive")
    async with SessionLocal() as db:
        conn = StorageConnection(
            user_id=user_id,
            kind="gdrive",
            account_email="me@gmail.example",
            ciphertext=ciphertext,
            nonce=nonce,
            scopes="drive.file",
            use_for_new_files=enabled,
        )
        db.add(conn)
        await db.commit()
        return refresh, str(conn.id)


async def upload(client, workspace_id: str, content: bytes = CONTENT, name: str = "a.txt"):
    return await client.post(
        "/api/files/upload",
        data={"workspace_id": workspace_id},
        files={"file": (name, content, "text/plain")},
    )


async def workspace(client) -> str:
    return (await client.post("/api/workspaces", json={"name": "w"})).json()["id"]


async def version_rows(file_id: str) -> list[FileVersion]:
    async with SessionLocal() as db:
        rows = await db.scalars(select(FileVersion).where(FileVersion.file_id == file_id))
        return list(rows)


async def test_preference_needs_a_connection_and_a_healthy_one(client, configured) -> None:
    user = await register(client)
    assert (
        await client.put("/api/storage/gdrive/preference", json={"enabled": True})
    ).status_code == 404
    _, conn_id = await connect(configured, user["id"], enabled=False)
    resp = await client.put("/api/storage/gdrive/preference", json={"enabled": True})
    assert resp.status_code == 200 and resp.json()["use_for_new_files"] is True
    async with SessionLocal() as db:
        (await db.get(StorageConnection, conn_id)).status = "needs_reconnect"
        await db.commit()
    assert (
        await client.put("/api/storage/gdrive/preference", json={"enabled": True})
    ).status_code == 409
    off = await client.put("/api/storage/gdrive/preference", json={"enabled": False})
    assert off.status_code == 200 and off.json()["use_for_new_files"] is False


async def test_new_upload_goes_to_the_owners_drive_and_reads_back(client, configured) -> None:
    user = await register(client)
    refresh, conn_id = await connect(configured, user["id"])
    resp = await upload(client, await workspace(client))
    assert resp.status_code == 201, resp.text
    (version,) = await version_rows(resp.json()["id"])
    assert (version.storage_backend, str(version.storage_connection_id)) == ("gdrive", conn_id)
    assert len(configured.objects(refresh)) == 1
    got = await client.get(f"/api/files/{resp.json()['id']}/versions/1/download")
    assert got.status_code == 200 and got.content == CONTENT
    status_ = (await client.get("/api/storage/gdrive")).json()
    assert status_["versions_in_drive"] == 1 and status_["use_for_new_files"] is True
    async with SessionLocal() as db:  # the folder id was remembered
        assert (await db.get(StorageConnection, conn_id)).folder_id


async def test_without_the_choice_uploads_stay_on_the_server(client, configured) -> None:
    user = await register(client)
    refresh, _ = await connect(configured, user["id"], enabled=False)
    resp = await upload(client, await workspace(client))
    (version,) = await version_rows(resp.json()["id"])
    assert version.storage_backend == "local" and version.storage_connection_id is None
    assert configured.objects(refresh) == []


async def test_an_editors_new_version_goes_to_the_file_owners_drive(
    world: World, configured
) -> None:
    refresh, conn_id = await connect(configured, world.users["owner"]["id"])
    other_refresh, _ = await connect(configured, world.users["editor"]["id"])  # editor opted in too
    made = await upload(world.owner, world.workspace_id)  # the owner's own file, in Drive
    assert made.status_code == 201, made.text
    file_id = made.json()["id"]
    resp = await world.editor.post(
        f"/api/files/{file_id}/versions", files={"file": ("v.txt", CONTENT, "text/plain")}
    )
    assert resp.status_code == 201, resp.text
    newest = max(await version_rows(file_id), key=lambda v: v.version_no)
    assert str(newest.storage_connection_id) == conn_id
    assert len(configured.objects(refresh)) == 2 and configured.objects(other_refresh) == []
    assert str(newest.created_by) == world.users["editor"]["id"]


async def test_a_chosen_drive_that_needs_reconnecting_refuses_not_falls_back(
    client, configured
) -> None:
    user = await register(client)
    _, conn_id = await connect(configured, user["id"])
    async with SessionLocal() as db:
        (await db.get(StorageConnection, conn_id)).status = "needs_reconnect"
        await db.commit()
    resp = await upload(client, await workspace(client))
    assert resp.status_code == 409 and "reconnect" in resp.json()["detail"]


async def test_full_drive_is_a_clear_507_and_leaves_nothing(client, configured) -> None:
    user = await register(client)
    refresh, _ = await connect(configured, user["id"])
    configured.accounts[refresh].capacity = 1024
    resp = await upload(client, await workspace(client), b"z" * 4096)
    assert resp.status_code == 507 and "Google Drive is full" in resp.json()["detail"]
    assert configured.objects(refresh) == []


async def test_drive_down_is_502_and_keeps_no_row(client, configured) -> None:
    user = await register(client)
    await connect(configured, user["id"])
    configured.down = True
    ws = await workspace(client)
    resp = await upload(client, ws)
    assert resp.status_code == 502
    tree = await client.get(f"/api/workspaces/{ws}/tree")
    assert "a.txt" not in tree.text


async def test_drive_bytes_do_not_count_against_the_server_quota(
    client, configured, monkeypatch
) -> None:
    user = await register(client)
    await connect(configured, user["id"])
    monkeypatch.setattr(get_settings(), "storage_user_quota_bytes", 100)  # far below CONTENT
    resp = await upload(client, await workspace(client))
    assert resp.status_code == 201, resp.text  # not refused: the room is in Google, not here
    async with SessionLocal() as db:
        assert await quota.usage(db, user["id"]) == 0


async def test_move_back_copies_checks_and_frees_the_drive(client, configured) -> None:
    user = await register(client)
    refresh, _ = await connect(configured, user["id"])
    ws = await workspace(client)
    ids = [
        (await upload(client, ws, CONTENT + bytes([i]), f"{i}.txt")).json()["id"] for i in range(3)
    ]
    assert len(configured.objects(refresh)) == 3
    assert (await client.delete("/api/storage/gdrive")).status_code == 409
    resp = await client.post("/api/storage/gdrive/move-back")
    assert resp.json() == {"moved": 3, "remaining": 0, "stopped": None}
    assert configured.objects(refresh) == []
    for i, file_id in enumerate(ids):
        (version,) = await version_rows(file_id)
        assert (version.storage_backend, version.storage_connection_id) == ("local", None)
        got = await client.get(f"/api/files/{file_id}/versions/1/download")
        assert got.content == CONTENT + bytes([i])
    assert (await client.delete("/api/storage/gdrive")).status_code == 204


async def test_move_back_never_deletes_a_copy_that_does_not_match(client, configured) -> None:
    user = await register(client)
    refresh, _ = await connect(configured, user["id"])
    file_id = (await upload(client, await workspace(client))).json()["id"]
    (item,) = configured.objects(refresh)
    item.path.write_bytes(b"x" * len(CONTENT))  # same size, other bytes: damaged in Drive
    resp = await client.post("/api/storage/gdrive/move-back")
    assert resp.json() == {"moved": 0, "remaining": 1, "stopped": "mismatch"}
    assert len(configured.objects(refresh)) == 1
    (version,) = await version_rows(file_id)
    assert version.storage_backend == "gdrive"


async def test_move_back_stops_when_the_server_has_no_room(client, configured, monkeypatch) -> None:
    user = await register(client)
    refresh, _ = await connect(configured, user["id"])
    await upload(client, await workspace(client))
    monkeypatch.setattr(get_settings(), "storage_user_quota_bytes", 100)
    resp = await client.post("/api/storage/gdrive/move-back")
    assert resp.json() == {"moved": 0, "remaining": 1, "stopped": "quota"}
    assert len(configured.objects(refresh)) == 1


async def test_move_back_needs_a_connection(client, configured) -> None:
    await register(client)
    assert (await client.post("/api/storage/gdrive/move-back")).status_code == 404


async def test_another_users_drive_is_never_touched(client, configured) -> None:
    mine = await register(client)
    refresh_a, _ = await connect(configured, mine["id"])
    from tests.conftest import new_client

    async with new_client() as other:
        theirs = await register(other)
        refresh_b, _ = await connect(configured, theirs["id"])
        await upload(other, await workspace(other))
        assert len(configured.objects(refresh_b)) == 1
    assert configured.objects(refresh_a) == []
