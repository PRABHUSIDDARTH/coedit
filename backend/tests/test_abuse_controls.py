"""Registration gate, storage caps, request-body limits and the register rate limit."""

import asyncio
import json
from uuid import uuid4

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.db import SessionLocal
from app.ratelimit import limiter
from app.services import quota, storage
from tests.conftest import PASSWORD, World, new_client, register, unique_email

CODE = "invite-code-for-tests-0001"
OTHER_CODE = "invite-code-for-tests-0002"
MIB = 1024 * 1024


@pytest.fixture
def setting(monkeypatch: pytest.MonkeyPatch):
    """Change settings for one test (they are cached, so patch the instance)."""

    def apply(**values: object) -> None:
        for name, value in values.items():
            current = getattr(get_settings(), name)
            if hasattr(current, "get_secret_value"):
                value = type(current)(value)
            monkeypatch.setattr(get_settings(), name, value)

    return apply


async def signup(c: AsyncClient, email: str | None = None, **extra: object):
    body = {"email": email or unique_email(), "password": PASSWORD, "display_name": "T", **extra}
    return await c.post("/api/auth/register", json=body)


def _settings(**values: object) -> Settings:
    return Settings(
        app_secret="a" * 40,
        ws_ticket_secret="b" * 40,
        key_encryption_key="c" * 44,
        database_url="postgresql+asyncpg://x@localhost/x",
        **values,
    )


# --- registration -----------------------------------------------------------------------


def test_the_code_default_is_open_and_a_weak_invite_code_stops_startup() -> None:
    assert Settings.model_fields["registration"].default == "open"
    assert _settings(registration="").registration == "open"
    assert _settings(registration_invite_codes=f" {CODE} , {OTHER_CODE}").invite_codes == [
        CODE,
        OTHER_CODE,
    ]
    with pytest.raises(ValidationError) as error:
        _settings(registration_invite_codes="short-code")
    assert "short-code" not in str(error.value)
    with pytest.raises(ValidationError):
        _settings(registration="maybe")


@pytest.mark.parametrize("entry", ["@example.com", "example.com", "*@example.com", "a@b"])
def test_the_allowlist_takes_exact_addresses_only(entry: str) -> None:
    """E-mail addresses are not verified, so a domain entry would let anyone in."""
    with pytest.raises(ValidationError):
        _settings(registration_allowlist=entry)


async def test_closed_registration_refuses_and_creates_nothing(client, setting) -> None:
    setting(registration="closed")
    email = unique_email()
    resp = await signup(client, email)
    assert resp.status_code == 403, resp.text
    assert "invite" in resp.json()["detail"].lower()
    assert "set-cookie" not in resp.headers
    setting(registration="open")
    assert (await signup(client, email)).status_code == 201  # it had not been created


@pytest.mark.parametrize("code", [None, "", "wrong-code-wrong-code-000", CODE[:-1], CODE + "x"])
async def test_closed_registration_refuses_a_wrong_code(client, setting, code) -> None:
    setting(registration="closed", registration_invite_codes=CODE)
    assert (await signup(client, invite_code=code)).status_code == 403


async def test_a_valid_invite_code_registers(client, setting) -> None:
    setting(registration="closed", registration_invite_codes=f"{CODE},{OTHER_CODE}")
    assert (await signup(client, invite_code=OTHER_CODE)).status_code == 201


async def test_a_non_ascii_code_is_refused_not_a_server_error(client, setting) -> None:
    setting(registration="closed", registration_invite_codes=CODE)
    assert (await signup(client, invite_code="ü" * 30)).status_code == 403


async def test_an_allowlisted_address_registers_without_a_code(client, setting) -> None:
    email = unique_email("allowed")
    setting(registration="closed", registration_allowlist=f"someone@example.com, {email.upper()}")
    assert (await signup(client, unique_email())).status_code == 403
    assert (await signup(client, email)).status_code == 201


async def test_closed_registration_does_not_say_which_addresses_exist(client, setting) -> None:
    email = unique_email()
    await register(client, email)
    setting(registration="closed", registration_invite_codes=CODE)
    taken, free = await signup(client, email), await signup(client, unique_email())
    assert (taken.status_code, taken.json()) == (free.status_code, free.json())


async def test_signing_in_is_not_affected(client, setting) -> None:
    email = unique_email()
    await register(client, email)
    setting(registration="closed")
    resp = await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"registration": "open"}, {"registration": "open"}),
        ({"registration": "closed"}, {"registration": "closed"}),
        ({"registration": "closed", "registration_invite_codes": CODE}, {"registration": "invite"}),
        (
            {"registration": "closed", "registration_allowlist": "a@example.com"},
            {"registration": "closed"},
        ),
    ],
)
async def test_the_signup_page_can_ask_without_signing_in(setting, values, expected) -> None:
    setting(**values)
    async with new_client() as anonymous:
        assert (await anonymous.get("/api/auth/config")).json() == {
            **expected,
            "mail_enabled": False,
        }


# --- register and login rate limits ------------------------------------------------------


async def test_register_can_have_a_tighter_limit_than_login(client, setting) -> None:
    setting(rate_limit_ip_max=100, rate_limit_register_ip_max=2)
    assert [(await signup(client)).status_code for _ in range(3)] == [201, 201, 429]
    for _ in range(5):
        r = await client.post(
            "/api/auth/login", json={"email": unique_email(), "password": "x" * 12}
        )
        assert r.status_code == 401


async def test_refused_signups_count_against_the_limit(client, setting) -> None:
    """Otherwise invite codes could be guessed without limit."""
    setting(registration="closed", registration_invite_codes=CODE, rate_limit_register_ip_max=3)
    codes = [(await signup(client, invite_code=f"guess-{i:020}")).status_code for i in range(4)]
    assert codes == [403, 403, 403, 429]
    assert (await signup(client, invite_code=CODE)).status_code == 429


async def test_an_address_over_its_limit_creates_no_more_email_buckets(client, setting) -> None:
    """Without this one client could grow the limiter's memory, or use up another's attempts."""
    setting(rate_limit_ip_max=2, rate_limit_email_max=3)
    for _ in range(20):
        await client.post("/api/auth/login", json={"email": unique_email(), "password": "x" * 12})
    assert len([k for k in limiter._hits if k.startswith("login:email:")]) == 2


# --- request bodies ------------------------------------------------------------------------


def test_default_body_and_storage_limits() -> None:
    assert Settings.model_fields["max_json_body_bytes"].default == 2 * MIB
    assert Settings.model_fields["storage_user_quota_bytes"].default == 500 * MIB
    assert Settings.model_fields["storage_total_quota_bytes"].default == 4096 * MIB


async def test_an_ordinary_request_body_is_limited(client, setting) -> None:
    setting(max_json_body_bytes=2000)
    resp = await signup(client, display_name="x" * 5000)
    assert resp.status_code == 413, resp.text
    assert "too large" in resp.json()["detail"]
    assert (await signup(client)).status_code == 201


async def test_a_body_without_a_length_is_counted(client, setting) -> None:
    setting(max_json_body_bytes=2000)

    async def chunks():
        for _ in range(10):
            yield b"x" * 500

    resp = await client.post(
        "/api/auth/login", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert resp.status_code == 413, resp.text


async def test_uploads_and_canvas_keep_their_own_larger_limits(world: World, setting) -> None:
    setting(max_json_body_bytes=2000)
    up = await upload(world.owner, world, b"y" * 50_000)
    assert up.status_code == 201, up.text
    version = await world.owner.post(
        f"/api/files/{up.json()['id']}/versions", files={"file": ("a", b"z" * 50_000)}
    )
    assert version.status_code == 201, version.text
    canvas = await new_canvas(world)
    assert (await save_scene(world, canvas, 0, 50_000)).status_code == 200


async def test_a_look_alike_path_does_not_get_the_upload_limit(client, setting) -> None:
    setting(max_json_body_bytes=2000)
    for path in ("/api/files/upload/", "/api/files/upload/extra", "/api/files/a/b/versions"):
        resp = await client.post(path, content=b"x" * 5000)
        assert resp.status_code == 413, path


# --- storage caps ---------------------------------------------------------------------------


async def upload(c: AsyncClient, world: World, data: bytes, name: str = "a.bin"):
    return await c.post(
        "/api/files/upload",
        files={"file": (name, data)},
        data={"workspace_id": world.workspace_id},
    )


async def new_canvas(world: World) -> str:
    made = await world.owner.post(
        f"/api/workspaces/{world.workspace_id}/files", json={"name": "C", "kind": "canvas"}
    )
    return made.json()["id"]


async def save_scene(world: World, file_id: str, revision: int, text_bytes: int):
    element = {"id": "e1", "type": "text", "x": 0, "y": 0, "text": "t" * min(text_bytes, 19_000)}
    elements = [{**element, "id": f"e{i}"} for i in range(max(1, text_bytes // 19_000))]
    return await world.owner.put(
        f"/api/files/{file_id}/scene",
        content=json.dumps({"base_revision": revision, "scene": {"elements": elements}}),
    )


async def used(user_id: str | None = None) -> int:
    async with SessionLocal() as db:
        return await quota.usage(db, user_id)


def unique(size: int) -> bytes:
    """Content no other test stored, so that a blob on disk can only be this test's."""
    return (uuid4().bytes * (size // 16 + 1))[:size]


def blobs_on_disk() -> int:
    return sum(1 for p in storage._root().rglob("*") if p.is_file())


async def test_a_user_cannot_pass_their_cap_and_nothing_is_written(world: World, setting) -> None:
    setting(storage_user_quota_bytes=1000, storage_total_quota_bytes=0)
    assert (await upload(world.owner, world, unique(600))).status_code == 201
    before = blobs_on_disk()
    resp = await upload(world.owner, world, unique(401))
    assert resp.status_code == 413, resp.text
    assert "storage" in resp.json()["detail"].lower()
    assert blobs_on_disk() == before  # a refused upload must not fill the disk
    tree = (await world.owner.get(f"/api/workspaces/{world.workspace_id}/tree")).json()
    assert [f["kind"] for f in tree["files"]].count("blob") == 1
    assert (await upload(world.owner, world, unique(400))).status_code == 201  # exactly full
    assert (await upload(world.editor, world, unique(600))).status_code == 201  # their own cap


async def test_new_versions_and_deleted_files_count(world: World, setting) -> None:
    setting(storage_user_quota_bytes=1000, storage_total_quota_bytes=0)
    first = (await upload(world.owner, world, unique(600))).json()
    resp = await world.owner.post(
        f"/api/files/{first['id']}/versions", files={"file": ("a", unique(600))}
    )
    assert resp.status_code == 413, resp.text
    assert (await world.owner.delete(f"/api/files/{first['id']}")).status_code == 204
    # a deleted file is still on disk, so it still counts
    assert (await upload(world.owner, world, unique(600))).status_code == 413


async def test_the_total_cap_covers_all_users(world: World, setting) -> None:
    setting(storage_user_quota_bytes=0, storage_total_quota_bytes=await used() + 1000)
    assert (await upload(world.owner, world, unique(700))).status_code == 201
    resp = await upload(world.editor, world, unique(700))
    assert resp.status_code == 413 and "server" in resp.json()["detail"].lower()


async def test_zero_means_no_cap(world: World, setting) -> None:
    setting(storage_user_quota_bytes=0, storage_total_quota_bytes=0)
    assert (await upload(world.owner, world, unique(5000))).status_code == 201


async def test_two_uploads_at_once_cannot_both_slip_under_the_cap(world: World, setting) -> None:
    setting(storage_user_quota_bytes=1000, storage_total_quota_bytes=0)
    got = await asyncio.gather(*(upload(world.owner, world, unique(600)) for _ in range(5)))
    assert sorted(r.status_code for r in got) == [201, 413, 413, 413, 413]
    assert await used(world.users["owner"]["id"]) == 600


async def test_canvas_saves_count_and_shrinking_is_always_allowed(world: World, setting) -> None:
    setting(storage_user_quota_bytes=0, storage_total_quota_bytes=0)
    canvas = await new_canvas(world)
    assert (await save_scene(world, canvas, 0, 38_000)).status_code == 200
    mine = await used(world.users["owner"]["id"])
    assert mine > 38_000
    setting(storage_user_quota_bytes=mine - 1000)  # already over
    grown = await save_scene(world, canvas, 1, 57_000)
    assert grown.status_code == 413, grown.text
    assert (await save_scene(world, canvas, 1, 100)).status_code == 200
    assert await used(world.users["owner"]["id"]) < 2000


async def test_a_council_run_cannot_start_with_no_room_for_its_files(
    world: World, setting, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "council_fake", True)
    setting(storage_user_quota_bytes=100, storage_total_quota_bytes=0)
    assert (await upload(world.owner, world, unique(100))).status_code == 201
    resp = await world.owner.post(
        f"/api/workspaces/{world.workspace_id}/council/runs",
        json={"brief": "x", "synth_provider": "anthropic", "token_cap": 1000, "cost_cap_usd": "1"},
    )
    assert resp.status_code == 413, resp.text


async def test_text_saved_by_the_sync_server_counts(world: World, setting) -> None:
    from app.models import DocState

    setting(storage_user_quota_bytes=0, storage_total_quota_bytes=0)
    before = await used(world.users["owner"]["id"])
    async with SessionLocal() as db:
        db.add(DocState(file_id=world.file_id, state=b"s" * 3000))
        await db.commit()
    assert await used(world.users["owner"]["id"]) == before + 3000
