"""Findings from the whole-branch review of the account-email work, each pinned by a test."""

import re
import smtplib
import ssl

import pytest
from httpx import AsyncClient

from app.config import Settings, get_settings
from app.services import mail
from app.services.mail import Mail, OutboxMailer, SmtpMailer, get_mailer
from tests.conftest import CSRF, PASSWORD, make_world, new_client, register, unique_email
from tests.test_email_verification import _mark_verified

NEW_PASSWORD = "a brand new password"


@pytest.fixture(autouse=True)
def _clean_outbox():
    get_mailer().clear()
    yield
    get_mailer().clear()


def _token(path: str, to: str | None = None) -> str:
    mails = [
        m for m in get_mailer().sent if f"{path}?token=" in m.text and (to is None or m.to == to)
    ]
    assert mails, f"no mail with a {path} link"
    found = re.search(rf"{path}\?token=([A-Za-z0-9_-]+)", mails[-1].text)
    assert found
    return found.group(1)


async def _ask_email_change(client: AsyncClient, new: str) -> str:
    resp = await client.post(
        "/api/auth/email/change", json={"new_email": new, "current_password": PASSWORD}
    )
    assert resp.status_code == 202
    return _token("/confirm-email", new)


# C1: a pending credential must not outlive the recovery of the account
async def test_a_pending_email_change_dies_when_the_password_is_reset() -> None:
    email, evil = unique_email(), unique_email("evil")
    async with new_client() as attacker, new_client() as owner:
        await register(attacker, email)
        change = await _ask_email_change(attacker, evil)
        await owner.post("/api/auth/password/forgot", json={"email": email})
        reset = await owner.post(
            "/api/auth/password/reset",
            json={"token": _token("/reset-password", email), "password": NEW_PASSWORD},
        )
        assert reset.status_code == 204
        late = await owner.post("/api/auth/email/confirm", json={"token": change})
        assert late.status_code == 400


async def test_a_pending_email_change_dies_when_the_password_is_changed(
    client: AsyncClient,
) -> None:
    await register(client)
    change = await _ask_email_change(client, unique_email("evil"))
    resp = await client.post(
        "/api/auth/password/change",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert resp.status_code == 204
    async with new_client() as other:
        assert (
            await other.post("/api/auth/email/confirm", json={"token": change})
        ).status_code == 400


async def test_an_open_reset_link_dies_when_the_email_changes(client: AsyncClient) -> None:
    email, new = unique_email(), unique_email("new")
    await register(client, email)
    await client.post("/api/auth/password/forgot", json={"email": email})
    stale = _token("/reset-password", email)
    change = await _ask_email_change(client, new)
    async with new_client() as c:
        assert (await c.post("/api/auth/email/confirm", json={"token": change})).status_code == 204
        reset = await c.post(
            "/api/auth/password/reset", json={"token": stale, "password": NEW_PASSWORD}
        )
        assert reset.status_code == 400


async def test_the_old_address_is_told_when_the_email_changes(client: AsyncClient) -> None:
    email, new = unique_email(), unique_email("new")
    await register(client, email)
    change = await _ask_email_change(client, new)
    get_mailer().clear()
    async with new_client() as c:
        await c.post("/api/auth/email/confirm", json={"token": change})
    notices = [m for m in get_mailer().sent if m.to == email]
    assert len(notices) == 1 and "changed" in notices[0].subject.lower()
    assert "token=" not in notices[0].text and new not in notices[0].subject


# C2: an address nobody has proved cannot be handed a workspace
async def test_an_unverified_account_cannot_be_added_to_a_workspace(monkeypatch) -> None:
    w = await make_world()
    await _mark_verified(w.users["owner"]["id"])
    stranger = new_client()
    squatter = await register(stranger, unique_email("squat"))
    monkeypatch.setattr(get_settings(), "require_verified_email", True)
    url = f"/api/workspaces/{w.workspace_id}/members"
    body = {"email": squatter["email"], "role": "viewer"}
    refused = await w.owner.post(url, json=body)
    missing = await w.owner.post(url, json={"email": unique_email("nobody"), "role": "viewer"})
    assert refused.status_code == 404 and refused.text == missing.text
    await _mark_verified(squatter["id"])
    assert (await w.owner.post(url, json=body)).status_code == 201
    await stranger.aclose()


# I2: the mail server's certificate is checked
async def test_starttls_verifies_the_servers_certificate(monkeypatch) -> None:
    seen: dict[str, object] = {}

    class FakeSMTP:
        def __init__(self, *a, **k) -> None: ...
        def __enter__(self):
            return self

        def __exit__(self, *a) -> None: ...
        def starttls(self, *, context=None) -> None:
            seen["context"] = context

        def login(self, *a) -> None: ...
        def send_message(self, msg) -> None: ...

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    s = Settings(mail_backend="smtp", smtp_host="smtp.example.com", mail_from="a@b.test")
    await SmtpMailer(s).send(Mail(to="x@example.com", subject="s", text="t"))
    ctx = seen["context"]
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


# I3: someone else's requests cannot lock a person out of resetting
async def test_forgot_for_someone_else_cannot_exhaust_their_own_attempts(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_email_max", 2)
    email = unique_email()
    async with new_client() as victim:
        await register(victim, email)
    async with new_client() as attacker:
        codes = [
            (await attacker.post("/api/auth/password/forgot", json={"email": email})).status_code
            for _ in range(6)
        ]
    assert codes == [202] * 6


async def test_repeated_forgot_does_not_cancel_the_link_already_sent(monkeypatch) -> None:
    email = unique_email()
    async with new_client() as c:
        await register(c, email)
        await c.post("/api/auth/password/forgot", json={"email": email})
        first = _token("/reset-password", email)
        for _ in range(3):
            await c.post("/api/auth/password/forgot", json={"email": email})
        assert len([m for m in get_mailer().sent if "/reset-password" in m.text]) == 1
        ok = await c.post(
            "/api/auth/password/reset", json={"token": first, "password": NEW_PASSWORD}
        )
        assert ok.status_code == 204


# I5: the app can tell whether mail is really on, and the outbox cannot grow without limit
async def test_config_says_whether_mail_is_enabled(client: AsyncClient, monkeypatch) -> None:
    assert (await client.get("/api/auth/config")).json()["mail_enabled"] is False
    monkeypatch.setattr(get_settings(), "mail_backend", "smtp")
    assert (await client.get("/api/auth/config")).json()["mail_enabled"] is True


async def test_the_outbox_keeps_only_the_latest_messages() -> None:
    box = OutboxMailer()
    for i in range(mail.OUTBOX_LIMIT + 50):
        await box.send(Mail(to="a@example.com", subject="s", text=str(i)))
    assert len(box.sent) == mail.OUTBOX_LIMIT
    assert box.sent[-1].text == str(mail.OUTBOX_LIMIT + 49)


_ = CSRF
