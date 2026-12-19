"""Google Drive connect flow against a fake Google (httpx.MockTransport). Never calls Google."""

import base64
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.models import OAuthState, StorageConnection
from app.services import crypto, gdrive_oauth
from tests.conftest import new_client, register

SECRET = "client-secret-xyz"
REFRESH = "1//refresh-token-abc"
DRIVE = gdrive_oauth.DRIVE_FILE_SCOPE


def id_token(email: str) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode().rstrip("=")
    return f"h.{payload}.s"


class FakeGoogle:
    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.token_status = 200
        self.scope = f"openid email {DRIVE}"
        self.email = "me@gmail.example"
        self.refresh: str | None = REFRESH
        self.revoked = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if request.url.path == "/token":
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": "invalid_grant"})
            body = {"scope": self.scope, "id_token": id_token(self.email)}
            if self.refresh:
                body["refresh_token"] = self.refresh
            return httpx.Response(200, json=body)
        if request.url.path == "/revoke":
            self.revoked = True
            return httpx.Response(200)
        return httpx.Response(404)


@pytest.fixture
def google(monkeypatch) -> FakeGoogle:
    fake = FakeGoogle()
    settings = get_settings()
    monkeypatch.setattr(settings, "google_oauth_client_id", "client-id")
    monkeypatch.setattr(settings, "google_oauth_client_secret", SecretStr(SECRET))
    monkeypatch.setattr(
        settings, "google_oauth_redirect_uri", "http://test/api/storage/gdrive/callback"
    )
    monkeypatch.setattr(
        gdrive_oauth,
        "new_client",
        lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(fake.handler), base_url="https://oauth2.googleapis.com"
        ),
    )
    monkeypatch.setattr(gdrive_oauth, "TOKEN_URL", "https://oauth2.googleapis.com/token")
    return fake


async def start(c) -> str:
    resp = await c.post("/api/storage/gdrive/connect")
    assert resp.status_code == 200, resp.text
    return parse_qs(urlsplit(resp.json()["url"]).query)["state"][0]


async def finish(c, state: str, code: str = "the-code", **extra):
    return await c.get(
        "/api/storage/gdrive/callback",
        params={"state": state, "code": code, **extra},
        follow_redirects=False,
    )


def result(resp) -> str:
    return parse_qs(urlsplit(resp.headers["location"]).query)["gdrive"][0]


async def test_not_configured_is_reported_and_connect_is_refused(client) -> None:
    await register(client)
    status_ = (await client.get("/api/storage/gdrive")).json()
    assert status_ == {
        "available": False,
        "connected": False,
        "account_email": None,
        "status": None,
        "use_for_new_files": False,
        "versions_in_drive": 0,
    }
    assert (await client.post("/api/storage/gdrive/connect")).status_code == 404


async def test_connect_url_asks_for_least_privilege_and_pkce(client, google) -> None:
    await register(client)
    url = (await client.post("/api/storage/gdrive/connect")).json()["url"]
    parts = urlsplit(url)
    q = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == gdrive_oauth.AUTH_URL
    assert q["scope"].split() == ["openid", "email", DRIVE]
    assert q["code_challenge_method"] == "S256" and q["code_challenge"]
    assert q["access_type"] == "offline" and q["prompt"] == "consent"
    assert q["include_granted_scopes"] == "false"
    assert SECRET not in url and "code_verifier" not in url


async def test_full_flow_stores_an_encrypted_token_and_never_returns_it(client, google) -> None:
    user = await register(client)
    resp = await finish(client, await start(client))
    assert resp.status_code == 303 and result(resp) == "connected"
    token_call = next(r for r in google.calls if r.url.path == "/token")
    form = parse_qs(token_call.content.decode())
    assert form["code"] == ["the-code"] and form["code_verifier"][0]
    status_ = (await client.get("/api/storage/gdrive")).json()
    assert status_["connected"] and status_["account_email"] == "me@gmail.example"
    assert REFRESH not in json.dumps(status_)
    async with SessionLocal() as db:
        row = await db.scalar(
            select(StorageConnection).where(StorageConnection.user_id == user["id"])
        )
        assert REFRESH.encode() not in row.ciphertext
        assert (
            crypto.decrypt_storage_token(row.ciphertext, row.nonce, row.user_id, "gdrive")
            == REFRESH
        )
        assert str(row.user_id) == user["id"]


async def test_state_is_single_use_and_unknown_state_is_refused(client, google) -> None:
    await register(client)
    state = await start(client)
    assert result(await finish(client, state)) == "connected"
    assert result(await finish(client, state)) == "bad_state"
    assert result(await finish(client, "made-up")) == "bad_state"


async def test_state_started_by_one_user_cannot_be_finished_by_another(client, google) -> None:
    await register(client)
    state = await start(client)
    async with new_client() as other:
        await register(other)
        assert result(await finish(other, state)) == "bad_state"
        assert not (await other.get("/api/storage/gdrive")).json()["connected"]
    # the attempt burned the state: the real owner cannot reuse it either
    assert result(await finish(client, state)) == "bad_state"


async def test_expired_state_is_refused(client, google) -> None:
    from datetime import UTC, datetime, timedelta

    await register(client)
    state = await start(client)
    async with SessionLocal() as db:
        row = await db.get(OAuthState, gdrive_oauth.hash_state(state))
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await db.commit()
    assert result(await finish(client, state)) == "bad_state"


async def test_user_who_unticks_the_drive_scope_is_refused(client, google) -> None:
    await register(client)
    google.scope = "openid email"
    assert result(await finish(client, await start(client))) == "drive_scope_not_granted"
    assert not (await client.get("/api/storage/gdrive")).json()["connected"]


@pytest.mark.parametrize(
    ("attr", "value", "reason"),
    [("token_status", 400, "code_rejected"), ("refresh", None, "no_refresh_token")],
)
async def test_google_failures_reduce_to_a_reason(client, google, attr, value, reason) -> None:
    await register(client)
    setattr(google, attr, value)
    resp = await finish(client, await start(client))
    assert result(resp) == reason
    assert "invalid_grant" not in resp.headers["location"]


async def test_user_denying_consent_is_not_an_error_page(client, google) -> None:
    await register(client)
    state = await start(client)
    resp = await client.get(
        "/api/storage/gdrive/callback",
        params={"state": state, "error": "access_denied"},
        follow_redirects=False,
    )
    assert result(resp) == "denied"
    assert not any(r.url.path == "/token" for r in google.calls)


async def test_disconnect_revokes_and_deletes(client, google) -> None:
    await register(client)
    await finish(client, await start(client))
    assert (await client.delete("/api/storage/gdrive")).status_code == 204
    assert google.revoked
    assert not (await client.get("/api/storage/gdrive")).json()["connected"]
    assert (await client.delete("/api/storage/gdrive")).status_code == 404


async def test_disconnect_is_refused_while_versions_live_in_the_drive(client, google) -> None:
    from app.models import FileVersion

    user = await register(client)
    await finish(client, await start(client))
    async with SessionLocal() as db:
        conn = await db.scalar(
            select(StorageConnection).where(StorageConnection.user_id == user["id"])
        )
        ws = (await client.post("/api/workspaces", json={"name": "w"})).json()["id"]
        resp = await client.post(
            "/api/files/upload",
            data={"workspace_id": ws},
            files={"file": ("a.txt", b"hello", "text/plain")},
        )
        assert resp.status_code == 201, resp.text
        file = resp.json()
        version = await db.scalar(select(FileVersion).where(FileVersion.file_id == file["id"]))
        version.storage_connection_id = conn.id
        await db.commit()
    resp = await client.delete("/api/storage/gdrive")
    assert resp.status_code == 409 and "1 file version" in resp.json()["detail"]
    assert not google.revoked


async def test_secret_and_token_stay_out_of_logs(client, google, caplog) -> None:
    caplog.set_level("DEBUG")
    await register(client)
    await finish(client, await start(client))
    assert SECRET not in caplog.text and REFRESH not in caplog.text
