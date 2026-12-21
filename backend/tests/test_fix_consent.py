"""Consent for Fix mistakes: in production no text goes to a provider without a stored record
of the user's consent to the current notice. The provider is a fake."""

# ruff: noqa: F811  (the fixtures imported from the other Fix tests are named again as arguments)

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.config import Settings, get_settings
from app.council import consent
from app.db import SessionLocal
from app.models import FixConsent
from tests.conftest import World, new_client
from tests.test_fix import (  # noqa: F401  (server and other are fixtures)
    DocLM,
    Other,
    ask,
    other,
    saved_key,
    server,
)
from tests.test_fix_provider import config, noticed, provider  # noqa: F401  (a fixture)

URL = "/api/fix/consent"


@pytest.fixture
def production(provider: Other, monkeypatch: pytest.MonkeyPatch) -> Other:
    monkeypatch.setattr(get_settings(), "app_env", "production")
    # these tests are about consent: their users are unverified, and production turns that rule on
    monkeypatch.setattr(get_settings(), "require_verified_email", False)
    return provider


async def agree(world: World, who: str = "editor", **over: object):
    body = {"provider": "openai", "notice_version": consent.NOTICE_VERSION, **over}
    return await getattr(world, who).post(URL, json=body)


async def records(world: World, who: str = "editor") -> list[FixConsent]:
    async with SessionLocal() as db:
        query = select(FixConsent).where(FixConsent.user_id == world.users[who]["id"])
        return list(await db.scalars(query.order_by(FixConsent.consented_at)))


def assert_nothing_sent(resp, other: Other) -> None:
    assert resp.status_code == 409, resp.text
    body = resp.json()
    assert body["code"] == "consent_required", body
    assert (body["data_left_system"], body["backend"]) == (False, None)
    assert "Nothing was sent" in body["detail"]
    assert other.calls == [] and other.keys_seen == []  # the key is not even read


def test_the_default_environment_is_development() -> None:
    assert Settings.model_fields["app_env"].default == "development"


def test_changing_the_notice_means_a_new_version() -> None:
    """Consent is given to a version. If this fails, you changed what the user is told: raise
    NOTICE_VERSION, then pin the new text here."""
    text = consent.notice_text("anthropic")
    pinned = {1: "9a3be4d21646d8d6"}
    assert hashlib.sha256(text.encode()).hexdigest()[:16] == pinned[consent.NOTICE_VERSION]


def test_the_notice_says_what_leaves_and_where() -> None:
    text = consent.notice_text("anthropic")
    for part in ("Anthropic", "4,000 characters", "your API key", "other people", "own terms"):
        assert part in text, part
    assert "OpenAI" in consent.notice_text("openai")


async def test_without_a_record_nothing_is_sent(world: World, production: Other) -> None:
    await saved_key(world)
    assert_nothing_sent(await noticed(world), production)


async def test_agreeing_stores_who_what_and_when_and_then_it_is_sent(
    world: World, production: Other
) -> None:
    await saved_key(world)
    before = datetime.now(UTC) - timedelta(seconds=5)
    made = await agree(world)
    assert made.status_code == 200, made.text
    (record,) = await records(world)
    assert (str(record.user_id), record.provider, record.notice_version) == (
        world.users["editor"]["id"],
        "openai",
        consent.NOTICE_VERSION,
    )
    assert before <= record.consented_at <= datetime.now(UTC) + timedelta(seconds=5)
    assert (await noticed(world)).status_code == 200 and len(production.calls) == 1


async def test_agreeing_twice_keeps_the_first_time(world: World, production: Other) -> None:
    assert (await agree(world)).status_code == 200
    (first,) = await records(world)
    assert (await agree(world)).status_code == 200
    (still,) = await records(world)
    assert still.consented_at == first.consented_at


async def test_a_new_notice_version_needs_new_consent(
    world: World, production: Other, monkeypatch: pytest.MonkeyPatch
) -> None:
    await saved_key(world)
    await agree(world)
    old = consent.NOTICE_VERSION
    monkeypatch.setattr(consent, "NOTICE_VERSION", old + 1)
    assert_nothing_sent(await noticed(world), production)
    assert (await config(world))["fix_consented"] is False
    stale = await agree(world, notice_version=old)  # a page still showing the old notice
    assert stale.status_code == 409 and "Reload" in stale.json()["detail"]
    assert (await agree(world, notice_version=old + 1)).status_code == 200
    assert (await noticed(world)).status_code == 200
    assert [r.notice_version for r in await records(world)] == [old, old + 1]  # history kept


async def test_consent_is_for_one_provider(
    world: World, production: Other, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with SessionLocal() as db:
        db.add(
            FixConsent(
                user_id=world.users["editor"]["id"],
                provider="anthropic",
                notice_version=consent.NOTICE_VERSION,
            )
        )
        await db.commit()
    await saved_key(world)
    assert_nothing_sent(await noticed(world), production)
    wrong = await agree(world, provider="google")  # not where this server sends text
    assert wrong.status_code == 409, wrong.text


async def test_consent_is_each_users_own(world: World, production: Other) -> None:
    await agree(world, who="owner")
    await saved_key(world)
    assert_nothing_sent(await noticed(world), production)
    assert await records(world) == []


async def test_a_user_cannot_agree_for_someone_else(world: World, production: Other) -> None:
    await agree(world, user_id=world.users["owner"]["id"])
    assert await records(world, "owner") == [] and len(await records(world)) == 1


async def test_agreeing_needs_a_session_and_the_csrf_header(
    world: World, production: Other
) -> None:
    body = {"provider": "openai", "notice_version": consent.NOTICE_VERSION}
    async with new_client() as anonymous:
        assert (await anonymous.post(URL, json=body)).status_code == 401
    del world.editor.headers["X-Requested-With"]
    assert (await world.editor.post(URL, json=body)).status_code == 403
    assert await records(world) == []


@pytest.mark.parametrize("bad", [{"notice_version": "1"}, {"notice_version": True}])
async def test_the_version_must_be_a_number(world: World, production: Other, bad) -> None:
    assert (await agree(world, **bad)).status_code == 422
    assert await records(world) == []


async def test_the_config_carries_the_notice_and_whether_this_user_agreed(
    world: World, production: Other
) -> None:
    got = await config(world)
    assert got["fix_notice"] == {
        "provider": "openai",
        "version": consent.NOTICE_VERSION,
        "text": consent.notice_text("openai"),
    }
    assert (got["fix_consent_required"], got["fix_consented"]) == (True, False)
    await agree(world)
    assert (await config(world))["fix_consented"] is True


async def test_outside_production_no_record_is_needed(world: World, provider: Other) -> None:
    got = await config(world)
    assert got["fix_consent_required"] is False and got["fix_notice"]["provider"] == "openai"
    await saved_key(world)
    assert (await noticed(world)).status_code == 200


async def test_with_doclm_there_is_nothing_to_agree_to(
    world: World, server: DocLM, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "app_env", "production")
    # these tests are about consent: their users are unverified, and production turns that rule on
    monkeypatch.setattr(get_settings(), "require_verified_email", False)
    got = await config(world)
    assert got["fix_notice"] is None and got["fix_consent_required"] is False
    assert (await ask(world)).status_code == 200  # stays on the operator's own server
    assert (await agree(world)).status_code == 409


async def test_the_doclm_fallback_needs_the_record_as_well(
    world: World, server: DocLM, other: Other, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The request flag alone is enough in development, never in production."""
    monkeypatch.setattr(get_settings(), "app_env", "production")
    # these tests are about consent: their users are unverified, and production turns that rule on
    monkeypatch.setattr(get_settings(), "require_verified_email", False)
    monkeypatch.setattr(get_settings(), "doclm_fallback", "openai")
    server.status = 500
    await saved_key(world)
    resp = await ask(world, allow_fallback=True)
    assert resp.json()["code"] == "consent_required", resp.text
    assert resp.json()["data_left_system"] is False
    assert other.calls == [] and other.keys_seen == []
    assert (await agree(world)).status_code == 200
    assert (await ask(world, allow_fallback=True)).status_code == 200
    assert len(other.calls) == 1


async def test_roles_are_checked_before_consent(world: World, production: Other) -> None:
    for who, code in (("viewer", 403), ("outsider", 404)):
        assert (await ask(world, who=who, noticed_provider="openai")).status_code == code
