import re

import pytest

from app.config import get_settings
from app.services.mail import get_mailer
from tests.conftest import CSRF, PASSWORD, new_client, register, unique_email

NEW_PASSWORD = "a brand new password"


@pytest.fixture(autouse=True)
def _clean_outbox():
    get_mailer().clear()
    yield
    get_mailer().clear()


def _confirm_token() -> str:
    mails = [m for m in get_mailer().sent if "/confirm-email?token=" in m.text]
    assert mails, "no confirmation mail was sent"
    found = re.search(r"/confirm-email\?token=([A-Za-z0-9_-]+)", mails[-1].text)
    assert found
    return found.group(1)


async def _login_status(email: str, password: str) -> int:
    async with new_client() as c:
        return (
            await c.post("/api/auth/login", json={"email": email, "password": password})
        ).status_code


async def test_rename_updates_the_display_name(client) -> None:
    await register(client)
    resp = await client.patch("/api/auth/me", json={"display_name": "  New Name  "})
    assert resp.status_code == 200 and resp.json()["display_name"] == "New Name"
    assert (await client.get("/api/auth/me")).json()["display_name"] == "New Name"


async def test_rename_rejects_empty_and_long_names(client) -> None:
    await register(client)
    assert (await client.patch("/api/auth/me", json={"display_name": "   "})).status_code == 422
    assert (await client.patch("/api/auth/me", json={"display_name": "x" * 81})).status_code == 422


async def test_rename_needs_a_session() -> None:
    async with new_client() as c:
        assert (await c.patch("/api/auth/me", json={"display_name": "x"})).status_code == 401


async def test_password_change_needs_the_current_password(client) -> None:
    email = unique_email()
    await register(client, email)
    resp = await client.post(
        "/api/auth/password/change",
        json={"current_password": "not the password", "new_password": NEW_PASSWORD},
    )
    assert resp.status_code == 400 and "Current password is wrong" in resp.text
    assert await _login_status(email, PASSWORD) == 200


async def test_password_change_signs_out_other_sessions_but_not_this_one() -> None:
    email = unique_email()
    async with new_client() as here, new_client() as elsewhere, new_client() as phone:
        await register(here, email)
        await elsewhere.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        login = await phone.post(
            "/api/auth/mobile/login",
            json={"email": email, "password": PASSWORD, "device_name": "Pixel"},
            headers=CSRF,
        )
        auth = {**CSRF, "Authorization": f"Bearer {login.json()['access_token']}"}
        resp = await here.post(
            "/api/auth/password/change",
            json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert resp.status_code == 204
        assert (await here.get("/api/auth/me")).status_code == 200  # this browser stays in
        assert (await elsewhere.get("/api/auth/me")).status_code == 401
        assert (await phone.get("/api/auth/me", headers=auth)).status_code == 401
    assert await _login_status(email, PASSWORD) == 401
    assert await _login_status(email, NEW_PASSWORD) == 200


async def test_password_change_rejects_a_short_new_password(client) -> None:
    await register(client)
    resp = await client.post(
        "/api/auth/password/change",
        json={"current_password": PASSWORD, "new_password": "xq7!zk"},
    )
    assert resp.status_code == 422 and "xq7!zk" not in resp.text


async def test_email_change_does_nothing_until_confirmed(client) -> None:
    email, new = unique_email(), unique_email("new")
    await register(client, email)
    get_mailer().clear()
    resp = await client.post(
        "/api/auth/email/change", json={"new_email": new, "current_password": PASSWORD}
    )
    assert resp.status_code == 202
    assert [m.to for m in get_mailer().sent] == [new]
    assert (await client.get("/api/auth/me")).json()["email"] == email
    assert await _login_status(email, PASSWORD) == 200
    assert await _login_status(new, PASSWORD) == 401


async def test_email_change_wrong_password_is_400_and_sends_nothing(client) -> None:
    await register(client)
    get_mailer().clear()
    resp = await client.post(
        "/api/auth/email/change",
        json={"new_email": unique_email(), "current_password": "nope nope"},
    )
    assert resp.status_code == 400 and get_mailer().sent == []


async def test_email_change_to_a_taken_address_looks_the_same_and_sends_nothing(client) -> None:
    taken = unique_email("taken")
    async with new_client() as other:
        await register(other, taken)
    await register(client)
    get_mailer().clear()
    free = await client.post(
        "/api/auth/email/change", json={"new_email": unique_email(), "current_password": PASSWORD}
    )
    get_mailer().clear()
    same = await client.post(
        "/api/auth/email/change", json={"new_email": taken, "current_password": PASSWORD}
    )
    assert same.status_code == free.status_code == 202 and same.text == free.text
    assert get_mailer().sent == []


async def test_confirm_switches_email_signs_out_old_sessions_and_is_single_use(client) -> None:
    email, new = unique_email(), unique_email("new")
    await register(client, email)
    await client.post(
        "/api/auth/email/change", json={"new_email": new, "current_password": PASSWORD}
    )
    token = _confirm_token()
    async with new_client() as c:
        assert (await c.post("/api/auth/email/confirm", json={"token": token})).status_code == 204
        assert (await c.post("/api/auth/email/confirm", json={"token": token})).status_code == 400
    assert (await client.get("/api/auth/me")).status_code == 401  # session of the old address
    assert await _login_status(email, PASSWORD) == 401
    async with new_client() as c:
        await c.post("/api/auth/login", json={"email": new, "password": PASSWORD})
        me = (await c.get("/api/auth/me")).json()
        assert me["email"] == new and me["email_verified"] is True


async def test_confirm_conflict_when_the_address_was_taken_since(client) -> None:
    new = unique_email("new")
    await register(client)
    await client.post(
        "/api/auth/email/change", json={"new_email": new, "current_password": PASSWORD}
    )
    token = _confirm_token()
    async with new_client() as other:
        await register(other, new)  # someone registers the address before the link is used
    async with new_client() as c:
        resp = await c.post("/api/auth/email/confirm", json={"token": token})
        assert resp.status_code == 409


async def test_a_verify_or_reset_token_cannot_confirm_an_email_change(client) -> None:
    await register(client)
    verify = re.search(r"token=([A-Za-z0-9_-]+)", get_mailer().sent[-1].text)
    assert verify
    resp = await client.post("/api/auth/email/confirm", json={"token": verify.group(1)})
    assert resp.status_code == 400


async def test_email_change_is_rate_limited(client, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_email_max", 2)
    await register(client)
    codes = [
        (
            await client.post(
                "/api/auth/email/change",
                json={"new_email": unique_email(), "current_password": PASSWORD},
            )
        ).status_code
        for _ in range(4)
    ]
    assert codes[:2] == [202, 202] and 429 in codes
