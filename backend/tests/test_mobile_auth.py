import pytest
from httpx import AsyncClient

from app.config import get_settings
from tests.conftest import CSRF, PASSWORD, new_client, register, unique_email


async def _login(client: AsyncClient, email: str, device: str = "Pixel") -> dict:
    resp = await client.post(
        "/api/auth/mobile/login",
        json={"email": email, "password": PASSWORD, "device_name": device},
        headers=CSRF,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _bearer(tokens: dict) -> dict[str, str]:
    return {**CSRF, "Authorization": f"Bearer {tokens['access_token']}"}


async def test_login_gives_tokens_that_work_without_a_cookie(client: AsyncClient) -> None:
    email = unique_email()
    user = await register(client, email)
    async with new_client() as phone:
        tokens = await _login(phone, email)
        assert tokens["user"]["id"] == user["id"]
        assert "set-cookie" not in (await phone.get("/api/auth/me")).headers
        me = await phone.get("/api/auth/me", headers=_bearer(tokens))
        assert me.status_code == 200 and me.json()["id"] == user["id"]


async def test_bad_password_and_garbage_token_are_401(client: AsyncClient) -> None:
    email = unique_email()
    await register(client, email)
    async with new_client() as phone:
        bad = await phone.post(
            "/api/auth/mobile/login",
            json={"email": email, "password": PASSWORD + "-wrong"},
            headers=CSRF,
        )
        assert bad.status_code == 401
        junk = await phone.get("/api/auth/me", headers={"Authorization": "Bearer nope"})
        assert junk.status_code == 401


async def test_refresh_rotates_and_a_replayed_token_revokes_the_session(
    client: AsyncClient,
) -> None:
    email = unique_email()
    await register(client, email)
    async with new_client() as phone:
        first = await _login(phone, email)
        second = (
            await phone.post(
                "/api/auth/mobile/refresh",
                json={"refresh_token": first["refresh_token"]},
                headers=CSRF,
            )
        ).json()
        assert second["refresh_token"] != first["refresh_token"]
        assert (await phone.get("/api/auth/me", headers=_bearer(second))).status_code == 200

        replay = await phone.post(
            "/api/auth/mobile/refresh",
            json={"refresh_token": first["refresh_token"]},
            headers=CSRF,
        )
        assert replay.status_code == 401
        # the copy of the token was used, so the whole session is gone, including the new token
        assert (await phone.get("/api/auth/me", headers=_bearer(second))).status_code == 401
        again = await phone.post(
            "/api/auth/mobile/refresh",
            json={"refresh_token": second["refresh_token"]},
            headers=CSRF,
        )
        assert again.status_code == 401


async def test_logout_revokes_only_that_device(client: AsyncClient) -> None:
    email = unique_email()
    await register(client, email)
    async with new_client() as phone:
        a = await _login(phone, email, "Phone A")
        b = await _login(phone, email, "Phone B")
        out = await phone.post("/api/auth/mobile/logout", headers=_bearer(a))
        assert out.status_code == 204
        assert (await phone.get("/api/auth/me", headers=_bearer(a))).status_code == 401
        assert (await phone.get("/api/auth/me", headers=_bearer(b))).status_code == 200
        refresh = await phone.post(
            "/api/auth/mobile/refresh", json={"refresh_token": a["refresh_token"]}, headers=CSRF
        )
        assert refresh.status_code == 401


async def test_devices_list_and_revoke(client: AsyncClient) -> None:
    email = unique_email()
    await register(client, email)
    async with new_client() as phone:
        a = await _login(phone, email, "Phone A")
        b = await _login(phone, email, "Phone B")
        devices = (await phone.get("/api/auth/mobile/devices", headers=_bearer(a))).json()
        assert {d["device_name"] for d in devices} == {"Phone A", "Phone B"}
        assert [d["device_name"] for d in devices if d["current"]] == ["Phone A"]
        other = next(d for d in devices if d["device_name"] == "Phone B")
        gone = await phone.delete(f"/api/auth/mobile/devices/{other['id']}", headers=_bearer(a))
        assert gone.status_code == 204
        assert (await phone.get("/api/auth/me", headers=_bearer(b))).status_code == 401


async def test_another_users_device_cannot_be_revoked(client: AsyncClient) -> None:
    mine, theirs = unique_email(), unique_email()
    await register(client, mine)
    async with new_client() as other:
        await register(other, theirs)
    async with new_client() as phone_a, new_client() as phone_b:
        a = await _login(phone_a, mine)
        b = await _login(phone_b, theirs)
        victim = (await phone_b.get("/api/auth/mobile/devices", headers=_bearer(b))).json()[0]
        resp = await phone_a.delete(f"/api/auth/mobile/devices/{victim['id']}", headers=_bearer(a))
        assert resp.status_code == 404
        assert (await phone_b.get("/api/auth/me", headers=_bearer(b))).status_code == 200


async def test_a_cookie_token_is_not_an_access_token_and_back(client: AsyncClient) -> None:
    email = unique_email()
    await register(client, email)
    cookie = client.cookies.get("coedit_session")
    assert cookie
    async with new_client() as phone:
        assert (
            await phone.get("/api/auth/me", headers={"Authorization": f"Bearer {cookie}"})
        ).status_code == 401
        tokens = await _login(phone, email)
        phone.cookies.set("coedit_session", tokens["access_token"])
        assert (await phone.get("/api/auth/me")).status_code == 401


async def test_web_session_turns_an_access_token_into_a_cookie(client: AsyncClient) -> None:
    email = unique_email()
    user = await register(client, email)
    async with new_client() as phone:
        tokens = await _login(phone, email)
        assert (await phone.get("/api/auth/me")).status_code == 401  # no cookie yet
        resp = await phone.post("/api/auth/mobile/web-session", headers=_bearer(tokens))
        assert resp.status_code == 200 and resp.json()["id"] == user["id"]
        assert "httponly" in resp.headers["set-cookie"].lower()
        assert (await phone.get("/api/auth/me")).json()["id"] == user["id"]


async def test_web_session_needs_a_bearer_token_not_just_a_cookie(client: AsyncClient) -> None:
    await register(client)  # the client now holds a valid cookie
    resp = await client.post("/api/auth/mobile/web-session", headers=CSRF)
    assert resp.status_code == 401


async def test_web_session_refused_after_the_device_is_revoked(client: AsyncClient) -> None:
    email = unique_email()
    await register(client, email)
    async with new_client() as phone:
        tokens = await _login(phone, email)
        await phone.post("/api/auth/mobile/logout", headers=_bearer(tokens))
        resp = await phone.post("/api/auth/mobile/web-session", headers=_bearer(tokens))
        assert resp.status_code == 401


async def test_mobile_login_and_refresh_are_rate_limited(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both calls were missing an `await` once, which silently disabled their limits."""
    monkeypatch.setattr(get_settings(), "rate_limit_ip_max", 3)
    bad = {"email": unique_email(), "password": "x" * 12, "device_name": "Pixel"}
    codes = [
        (await client.post("/api/auth/mobile/login", json=bad, headers=CSRF)).status_code
        for _ in range(4)
    ]
    assert codes == [401, 401, 401, 429]
    refresh = [
        (
            await client.post(
                "/api/auth/mobile/refresh", json={"refresh_token": "r" * 40}, headers=CSRF
            )
        ).status_code
        for _ in range(4)
    ]
    assert refresh[-1] == 429
