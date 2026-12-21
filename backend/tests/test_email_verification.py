import re
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import func, update

from app.config import get_settings
from app.db import SessionLocal
from app.models import User
from app.services.mail import MailError, get_mailer
from tests.conftest import CSRF, PASSWORD, make_world, new_client, register, unique_email

BLOCKED = "Verify your email first"
_UPLOAD = {"file": ("a.txt", b"a", "text/plain")}


@pytest.fixture(autouse=True)
def _clean_outbox():
    get_mailer().clear()
    yield
    get_mailer().clear()


def _link_token() -> str:
    mails = get_mailer().sent
    assert mails, "no mail was sent"
    found = re.search(r"/verify\?token=([A-Za-z0-9_-]+)", mails[-1].text)
    assert found, mails[-1].text
    return found.group(1)


async def _mark_verified(user_id: str) -> None:
    async with SessionLocal() as db:
        await db.execute(
            update(User).where(User.id == uuid.UUID(user_id)).values(email_verified_at=func.now())
        )
        await db.commit()


async def test_register_sends_one_verify_mail_with_a_link(client: AsyncClient) -> None:
    email = unique_email()
    resp = await client.post(
        "/api/auth/register", json={"email": email, "password": PASSWORD, "display_name": "T"}
    )
    assert resp.status_code == 201 and resp.json()["email_verified"] is False
    sent = get_mailer().sent
    assert len(sent) == 1 and sent[0].to == email
    assert sent[0].text.count(get_settings().web_origin.rstrip("/") + "/verify?token=") == 1
    assert "\n" not in sent[0].subject


async def test_verify_marks_user_and_token_is_single_use(client: AsyncClient) -> None:
    await register(client)
    token = _link_token()
    ok = await client.post("/api/auth/verify", json={"token": token})
    assert ok.status_code == 204
    assert (await client.get("/api/auth/me")).json()["email_verified"] is True
    again = await client.post("/api/auth/verify", json={"token": token})
    assert again.status_code == 400 and "invalid or has expired" in again.text


async def test_a_garbage_token_is_400(client: AsyncClient) -> None:
    resp = await client.post("/api/auth/verify", json={"token": "x" * 30})
    assert resp.status_code == 400


async def test_resend_cancels_the_old_link(client: AsyncClient) -> None:
    await register(client)
    old = _link_token()
    assert (await client.post("/api/auth/verify/resend")).status_code == 204
    assert len(get_mailer().sent) == 2
    new = _link_token()
    assert new != old
    assert (await client.post("/api/auth/verify", json={"token": old})).status_code == 400
    assert (await client.post("/api/auth/verify", json={"token": new})).status_code == 204


async def test_resend_for_a_verified_user_sends_nothing(client: AsyncClient) -> None:
    user = await register(client)
    await _mark_verified(user["id"])
    get_mailer().clear()
    assert (await client.post("/api/auth/verify/resend")).status_code == 204
    assert get_mailer().sent == []


async def test_resend_is_rate_limited(client: AsyncClient, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_email_max", 2)
    await register(client)
    codes = [(await client.post("/api/auth/verify/resend")).status_code for _ in range(4)]
    assert 429 in codes and codes[0] == 204


async def test_verify_is_rate_limited_per_address(client: AsyncClient, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_ip_max", 3)
    codes = [
        (await client.post("/api/auth/verify", json={"token": "y" * 30})).status_code
        for _ in range(5)
    ]
    assert codes[:3] == [400, 400, 400] and 429 in codes


async def test_register_survives_a_mail_failure(client: AsyncClient, monkeypatch) -> None:
    class Broken:
        async def send(self, mail) -> None:
            raise MailError("down")

    monkeypatch.setattr("app.routers.auth.get_mailer", lambda: Broken())
    resp = await client.post(
        "/api/auth/register",
        json={"email": unique_email(), "password": PASSWORD, "display_name": "T"},
    )
    assert resp.status_code == 201


# (method, path template, json body or None, multipart files or None, form data or None)
GUARDED = [
    ("POST", "/api/workspaces", {"name": "New"}, None, None),
    ("POST", "/api/workspaces/{workspace_id}/files", {"name": "n", "kind": "doc"}, None, None),
    ("POST", "/api/workspaces/{workspace_id}/folders", {"name": "f"}, None, None),
    ("POST", "/api/files/upload", None, _UPLOAD, {"workspace_id": "{workspace_id}"}),
    ("POST", "/api/files/{file_id}/versions", None, _UPLOAD, None),
    (
        "POST",
        "/api/workspaces/{workspace_id}/members",
        {"email": "x@example.com", "role": "viewer"},
        None,
        None,
    ),
    ("POST", "/api/workspaces/{workspace_id}/council/runs", {}, None, None),
    ("POST", "/api/workspaces/{workspace_id}/ask", {"question": "q"}, None, None),
    ("POST", "/api/files/{file_id}/fix", {"text": "x"}, None, None),
    ("POST", "/api/storage/gdrive/connect", None, None, None),
    ("POST", "/api/workspaces/{workspace_id}/council/runs/{run_id}/survey/rerun", {}, None, None),
    ("POST", "/api/workspaces/{workspace_id}/council/runs/{run_id}/survey/resume", {}, None, None),
]
_IDS = [f"{m} {p}" for m, p, *_ in GUARDED]


def _call(client: AsyncClient, ids: dict, method, path, body, files, form):
    kw: dict = {}
    if body is not None:
        kw["json"] = body
    if files is not None:
        kw["files"] = files
        kw["data"] = {k: v.format(**ids) for k, v in (form or {}).items()}
    return client.request(method, path.format(**ids), **kw)


@pytest.mark.parametrize(("method", "path", "body", "files", "form"), GUARDED, ids=_IDS)
async def test_unverified_is_blocked_from_every_creating_route(
    method, path, body, files, form, monkeypatch
) -> None:
    w = await make_world()  # built with the rule off; the owner is unverified
    monkeypatch.setattr(get_settings(), "require_verified_email", True)
    resp = await _call(w.owner, w.ids(), method, path, body, files, form)
    assert resp.status_code == 403 and BLOCKED in resp.text, resp.text
    await _mark_verified(w.users["owner"]["id"])
    after = await _call(w.owner, w.ids(), method, path, body, files, form)
    assert BLOCKED not in after.text, after.text


async def test_the_rule_is_off_by_default_in_development() -> None:
    w = await make_world()
    resp = await w.owner.post("/api/workspaces", json={"name": "Fine"})
    assert resp.status_code == 201


async def test_unverified_can_still_read_logout_and_verify(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "require_verified_email", True)
    async with new_client() as c:
        await register(c)
        token = _link_token()
        assert (await c.get("/api/auth/me")).status_code == 200
        assert (await c.get("/api/workspaces")).status_code == 200
        assert (await c.post("/api/auth/verify", json={"token": token})).status_code == 204
        assert (await c.post("/api/workspaces", json={"name": "Now ok"})).status_code == 201
        assert (await c.post("/api/auth/logout")).status_code == 204


async def test_bearer_session_is_guarded_like_a_cookie_session(monkeypatch) -> None:
    email = unique_email()
    async with new_client() as c:
        user = await register(c, email)
    monkeypatch.setattr(get_settings(), "require_verified_email", True)
    async with new_client() as phone:
        login = await phone.post(
            "/api/auth/mobile/login",
            json={"email": email, "password": PASSWORD, "device_name": "Pixel"},
            headers=CSRF,
        )
        auth = {**CSRF, "Authorization": f"Bearer {login.json()['access_token']}"}
        blocked = await phone.post("/api/workspaces", json={"name": "x"}, headers=auth)
        assert blocked.status_code == 403 and BLOCKED in blocked.text
        await _mark_verified(user["id"])
        ok = await phone.post("/api/workspaces", json={"name": "x"}, headers=auth)
        assert ok.status_code == 201
