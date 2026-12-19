import jwt
from httpx import AsyncClient

from app.config import get_settings
from tests.conftest import CSRF, PASSWORD, new_client, register, unique_email


async def test_logout_all_ends_every_browser_session(client: AsyncClient) -> None:
    email = unique_email()
    await register(client, email)
    async with new_client() as other:  # a second browser
        assert (
            await other.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        ).status_code == 200
        assert (await other.get("/api/auth/me")).status_code == 200

        assert (await client.post("/api/auth/logout-all")).status_code == 204

        assert (await other.get("/api/auth/me")).status_code == 401
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_signing_in_again_after_logout_all_works(client: AsyncClient) -> None:
    email = unique_email()
    await register(client, email)
    await client.post("/api/auth/logout-all")
    resp = await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200
    assert (await client.get("/api/auth/me")).status_code == 200


async def test_logout_all_also_signs_phones_out(client: AsyncClient) -> None:
    email = unique_email()
    await register(client, email)
    async with new_client() as phone:
        tokens = (
            await phone.post(
                "/api/auth/mobile/login",
                json={"email": email, "password": PASSWORD, "device_name": "Pixel"},
                headers=CSRF,
            )
        ).json()
        bearer = {**CSRF, "Authorization": f"Bearer {tokens['access_token']}"}
        assert (await phone.get("/api/auth/me", headers=bearer)).status_code == 200
        await client.post("/api/auth/logout-all")
        assert (await phone.get("/api/auth/me", headers=bearer)).status_code == 401
        refreshed = await phone.post(
            "/api/auth/mobile/refresh",
            json={"refresh_token": tokens["refresh_token"]},
            headers=CSRF,
        )
        assert refreshed.status_code == 401


async def test_logout_all_leaves_other_users_alone(client: AsyncClient) -> None:
    await register(client)
    async with new_client() as bystander:
        await register(bystander)
        await client.post("/api/auth/logout-all")
        assert (await bystander.get("/api/auth/me")).status_code == 200


async def test_logout_all_needs_a_session(client: AsyncClient) -> None:
    assert (await client.post("/api/auth/logout-all")).status_code == 401


async def test_a_token_from_before_versions_existed_still_works(client: AsyncClient) -> None:
    user = await register(client)
    legacy = jwt.encode(
        {"sub": user["id"], "exp": 4102444800}, get_settings().app_secret, algorithm="HS256"
    )
    async with new_client() as old:
        old.cookies.set("coedit_session", legacy)
        assert (await old.get("/api/auth/me")).status_code == 200


async def test_a_forged_version_is_refused(client: AsyncClient) -> None:
    user = await register(client)
    for bad in ("1", True, None, [0]):
        token = jwt.encode(
            {"sub": user["id"], "v": bad, "exp": 4102444800},
            get_settings().app_secret,
            algorithm="HS256",
        )
        async with new_client() as c:
            c.cookies.set("coedit_session", token)
            assert (await c.get("/api/auth/me")).status_code == 401, bad
