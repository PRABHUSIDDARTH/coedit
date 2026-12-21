import re
from datetime import timedelta

import pytest
from httpx import AsyncClient

from app.config import get_settings
from app.services.mail import get_mailer
from tests.conftest import CSRF, PASSWORD, new_client, register, unique_email

NEW_PASSWORD = "a brand new password"


@pytest.fixture(autouse=True)
def _clean_outbox():
    get_mailer().clear()
    yield
    get_mailer().clear()


def _reset_token() -> str:
    reset = [m for m in get_mailer().sent if "/reset-password?token=" in m.text]
    assert reset, "no reset mail was sent"
    found = re.search(r"/reset-password\?token=([A-Za-z0-9_-]+)", reset[-1].text)
    assert found
    return found.group(1)


async def _login(email: str, password: str) -> int:
    async with new_client() as c:
        return (
            await c.post("/api/auth/login", json={"email": email, "password": password})
        ).status_code


async def test_forgot_answers_identically_for_known_and_unknown() -> None:
    email = unique_email()
    async with new_client() as c:
        await register(c, email)
    get_mailer().clear()
    async with new_client() as c:
        known = await c.post("/api/auth/password/forgot", json={"email": email})
        unknown = await c.post("/api/auth/password/forgot", json={"email": unique_email()})
    assert known.status_code == unknown.status_code == 202
    assert known.text == unknown.text
    assert [m.to for m in get_mailer().sent] == [email]


async def test_reset_changes_the_password_and_logs_in_with_it() -> None:
    email = unique_email()
    async with new_client() as c:
        await register(c, email)
        await c.post("/api/auth/password/forgot", json={"email": email})
        token = _reset_token()
        resp = await c.post(
            "/api/auth/password/reset", json={"token": token, "password": NEW_PASSWORD}
        )
        assert resp.status_code == 204
    assert await _login(email, PASSWORD) == 401
    assert await _login(email, NEW_PASSWORD) == 200


async def test_reset_token_is_single_use() -> None:
    email = unique_email()
    async with new_client() as c:
        await register(c, email)
        await c.post("/api/auth/password/forgot", json={"email": email})
        token = _reset_token()
        body = {"token": token, "password": NEW_PASSWORD}
        assert (await c.post("/api/auth/password/reset", json=body)).status_code == 204
        again = await c.post("/api/auth/password/reset", json={**body, "password": "another one!"})
        assert again.status_code == 400
    assert await _login(email, NEW_PASSWORD) == 200


async def test_a_newer_reset_link_cancels_the_older_one(monkeypatch) -> None:
    monkeypatch.setattr("app.routers.auth.RESET_COOLDOWN", timedelta(0))
    email = unique_email()
    async with new_client() as c:
        await register(c, email)
        await c.post("/api/auth/password/forgot", json={"email": email})
        old = _reset_token()
        await c.post("/api/auth/password/forgot", json={"email": email})
        new = _reset_token()
        assert old != new
        body = {"password": NEW_PASSWORD}
        assert (
            await c.post("/api/auth/password/reset", json={"token": old, **body})
        ).status_code == 400
        assert (
            await c.post("/api/auth/password/reset", json={"token": new, **body})
        ).status_code == 204


async def test_verify_token_cannot_reset_a_password() -> None:
    email = unique_email()
    async with new_client() as c:
        await register(c, email)
        verify = re.search(r"token=([A-Za-z0-9_-]+)", get_mailer().sent[-1].text)
        assert verify
        resp = await c.post(
            "/api/auth/password/reset", json={"token": verify.group(1), "password": NEW_PASSWORD}
        )
        assert resp.status_code == 400
    assert await _login(email, NEW_PASSWORD) == 401


async def test_reset_signs_out_cookies_and_devices() -> None:
    email = unique_email()
    async with new_client() as web, new_client() as phone:
        await register(web, email)
        assert (await web.get("/api/auth/me")).status_code == 200
        login = await phone.post(
            "/api/auth/mobile/login",
            json={"email": email, "password": PASSWORD, "device_name": "Pixel"},
            headers=CSRF,
        )
        auth = {**CSRF, "Authorization": f"Bearer {login.json()['access_token']}"}
        assert (await phone.get("/api/auth/me", headers=auth)).status_code == 200
        async with new_client() as other:
            await other.post("/api/auth/password/forgot", json={"email": email})
            token = _reset_token()
            r = await other.post(
                "/api/auth/password/reset", json={"token": token, "password": NEW_PASSWORD}
            )
            assert r.status_code == 204
        assert (await web.get("/api/auth/me")).status_code == 401  # old cookie
        assert (await phone.get("/api/auth/me", headers=auth)).status_code == 401  # old device


async def test_reset_marks_the_address_verified() -> None:
    email = unique_email()
    async with new_client() as c:
        await register(c, email)
        await c.post("/api/auth/password/forgot", json={"email": email})
        await c.post(
            "/api/auth/password/reset", json={"token": _reset_token(), "password": NEW_PASSWORD}
        )
        await c.post("/api/auth/login", json={"email": email, "password": NEW_PASSWORD})
        assert (await c.get("/api/auth/me")).json()["email_verified"] is True


async def test_forgot_is_rate_limited_per_ip(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_ip_max", 2)
    async with new_client() as c:
        email = unique_email()
        codes = [
            (await c.post("/api/auth/password/forgot", json={"email": email})).status_code
            for _ in range(4)
        ]
    assert codes[:2] == [202, 202] and 429 in codes


async def test_reset_is_rate_limited_per_ip(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_ip_max", 2)
    async with new_client() as c:
        codes = [
            (
                await c.post(
                    "/api/auth/password/reset", json={"token": "z" * 30, "password": NEW_PASSWORD}
                )
            ).status_code
            for _ in range(4)
        ]
    assert codes[:2] == [400, 400] and 429 in codes


async def test_short_password_is_422_without_echo(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/auth/password/reset", json={"token": "t" * 30, "password": "xq7!zk"}
    )
    assert resp.status_code == 422 and "xq7!zk" not in resp.text
