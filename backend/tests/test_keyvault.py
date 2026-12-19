import base64
import uuid

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Provider, ProviderKey
from app.services import crypto, keyvault
from tests.conftest import World

KEY = "sk-ant-api03-ZZZZ-secret-1234"
OTHER = base64.b64encode(b"o" * 32).decode()


async def _row(world: World) -> ProviderKey:
    async with SessionLocal() as db:
        return await db.scalar(
            select(ProviderKey).where(ProviderKey.user_id == uuid.UUID(world.users["owner"]["id"]))
        )


async def test_saved_key_is_an_envelope_and_never_leaves_the_server(world: World) -> None:
    put = await world.owner.put("/api/settings/keys/anthropic", json={"api_key": KEY})
    assert put.status_code == 200
    body = put.text + (await world.owner.get("/api/settings/keys")).text
    assert KEY not in body and "wrapped_dek" not in body and "ciphertext" not in body
    row = await _row(world)
    assert row.enc_version == 2 and row.kek_id and len(row.wrapped_dek) > 32
    assert KEY.encode() not in row.ciphertext + row.wrapped_dek
    async with SessionLocal() as db:
        assert await keyvault.get_key(db, row.user_id, Provider.anthropic) == KEY


async def test_each_key_gets_its_own_data_key() -> None:
    uid = uuid.uuid4()
    a = keyvault.seal(KEY, uid, Provider.openai)
    b = keyvault.seal(KEY, uid, Provider.openai)
    assert a["wrapped_dek"] != b["wrapped_dek"] and a["ciphertext"] != b["ciphertext"]


async def test_row_moved_to_another_user_or_provider_does_not_open(world: World) -> None:
    await world.owner.put("/api/settings/keys/anthropic", json={"api_key": KEY})
    row = await _row(world)
    wrapper = keyvault.get_wrapper()
    for user_id, provider in ((uuid.uuid4(), row.provider), (row.user_id, Provider.openai)):
        clone = ProviderKey(
            user_id=user_id,
            provider=provider,
            last4="x",
            ciphertext=row.ciphertext,
            nonce=row.nonce,
            wrapped_dek=row.wrapped_dek,
            kek_id=row.kek_id,
            enc_version=2,
        )
        with pytest.raises(keyvault.VaultError):
            keyvault._open(clone, wrapper)


async def test_legacy_rows_still_open_and_are_upgraded_on_read(world: World) -> None:
    uid = uuid.UUID(world.users["owner"]["id"])
    ct, nonce = crypto.encrypt(KEY, uid, Provider.openai)
    async with SessionLocal() as db:
        db.add(
            ProviderKey(
                user_id=uid, provider=Provider.openai, ciphertext=ct, nonce=nonce, last4=KEY[-4:]
            )
        )
        await db.commit()
    async with SessionLocal() as db:
        assert await keyvault.get_key(db, uid, Provider.openai) == KEY
        await db.commit()
    async with SessionLocal() as db:
        row = await db.scalar(select(ProviderKey).where(ProviderKey.user_id == uid))
        assert row.enc_version == 2
        assert await keyvault.get_key(db, uid, Provider.openai) == KEY


async def test_master_key_rotation_with_rewrap(world: World, monkeypatch) -> None:
    await world.owner.put("/api/settings/keys/anthropic", json={"api_key": KEY})
    old = (await _row(world)).kek_id
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "key_encryption_key_previous", settings.key_encryption_key)
    monkeypatch.setattr(settings, "key_encryption_key", OTHER)
    async with SessionLocal() as db:  # old master key still unwraps
        assert await keyvault.get_key(db, (await _row(world)).user_id, Provider.anthropic) == KEY
    async with SessionLocal() as db:
        done, _ = await keyvault.rewrap_all(db)  # the shared test DB holds other tests' rows too
        assert done >= 1
    assert (await _row(world)).kek_id != old
    monkeypatch.setattr(settings, "key_encryption_key_previous", "")
    async with SessionLocal() as db:  # old key dropped: still readable
        assert await keyvault.get_key(db, (await _row(world)).user_id, Provider.anthropic) == KEY


async def test_key_under_a_missing_master_key_counts_as_not_saved(
    world: World, monkeypatch
) -> None:
    await world.owner.put("/api/settings/keys/anthropic", json={"api_key": KEY})
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "key_encryption_key", OTHER)
    async with SessionLocal() as db:
        assert await keyvault.get_keys(db, (await _row(world)).user_id) == {}


async def test_rotate_revoke_events_and_usage(world: World) -> None:
    await world.owner.put("/api/settings/keys/anthropic", json={"api_key": KEY})
    uid = uuid.UUID(world.users["owner"]["id"])
    async with SessionLocal() as db:
        await keyvault.mark_used(db, uid, [Provider.anthropic])
        await db.commit()
    listed = (await world.owner.get("/api/settings/keys")).json()[0]
    assert listed["use_count"] == 1 and listed["last_used_at"] and listed["rotated_at"] is None
    rotated = (
        await world.owner.put("/api/settings/keys/anthropic", json={"api_key": "sk-ant-NEW-9999"})
    ).json()
    assert rotated["use_count"] == 0 and rotated["rotated_at"] and rotated["last4"] == "9999"
    assert (await world.owner.delete("/api/settings/keys/anthropic")).status_code == 204
    events = (await world.owner.get("/api/settings/keys/events")).json()
    assert [e["event"] for e in events] == ["revoked", "rotated", "saved"]
    assert KEY not in str(events)
    assert (await world.editor.get("/api/settings/keys/events")).json() == []
    assert await _row(world) is None


async def test_bad_shapes_rejected_and_writes_throttled(world: World, monkeypatch) -> None:
    for bad in ("has space in it 12345", "tab\tkey-1234567", "ctrl\x07key-1234567"):
        r = await world.owner.put("/api/settings/keys/openai", json={"api_key": bad})
        assert r.status_code == 422 and bad not in r.text
    from app.ratelimit import limiter
    from app.routers import settings

    limiter.clear()  # the rejected attempts above counted too

    monkeypatch.setattr(settings, "WRITE_LIMIT", 2)
    codes = [
        (await world.owner.put("/api/settings/keys/openai", json={"api_key": KEY})).status_code
        for _ in range(3)
    ]
    assert codes == [200, 200, 429]


def _stub(status: int, text: str = "{}"):
    import httpx

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, text=text)

    return httpx.MockTransport(handler), seen


@pytest.mark.parametrize(
    ("provider", "status", "text", "expected"),
    [
        (Provider.anthropic, 200, "{}", "valid"),
        (Provider.openai, 401, "", "invalid"),
        (Provider.google, 400, "API key not valid. Please pass a valid API key.", "invalid"),
        (Provider.google, 400, "bad request", "unverified"),
        (Provider.openai, 429, "", "unverified"),
        (Provider.anthropic, 503, "", "unverified"),
    ],
)
async def test_key_check_outcomes(monkeypatch, provider, status, text, expected) -> None:
    from app.config import get_settings
    from app.services import keycheck

    monkeypatch.setattr(get_settings(), "key_check_enabled", True)
    transport, seen = _stub(status, text)
    assert await keycheck.check_key(provider, KEY, transport) == expected
    assert KEY not in str(seen[0].url) and KEY in "".join(seen[0].headers.values())


async def test_invalid_key_is_refused_and_not_stored(world: World, monkeypatch) -> None:
    from app.services import keycheck

    async def fake(provider, key, transport=None):
        return "invalid" if key.endswith("0000") else "valid"

    monkeypatch.setattr(keycheck, "check_key", fake)
    bad = await world.owner.put("/api/settings/keys/openai", json={"api_key": "sk-bad-key-0000"})
    assert bad.status_code == 422 and "sk-bad" not in bad.text
    assert (await world.owner.get("/api/settings/keys")).json() == []
    good = await world.owner.put("/api/settings/keys/openai", json={"api_key": "sk-good-key-1111"})
    assert good.status_code == 200 and good.json()["check"] == "valid"
