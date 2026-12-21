"""Consent for "Ask workspace": in production, nothing from the workspace goes to a provider
unless (a) an owner turned hosted answers on AND (b) the person asking has a stored record of
consent to the CURRENT notice. The models here are scripts that record what they were sent."""

# pytest fixtures imported from the answer tests are "redefined" as parameters:
# ruff: noqa: F811

import hashlib
import uuid

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import RagConsent, RagUsage
from app.rag import consent
from tests.conftest import World
from tests.rag_helpers import doc_state, new_file
from tests.test_rag_answers import Scripted, allow_hosted, ask, model, with_key  # noqa: F401

QUESTION = "Falcon launch date"
AGREE = "/api/rag/consent"


@pytest.fixture
async def team(world: World, model: Scripted, monkeypatch) -> World:
    """Production, hosted answers ON, both people have a key, and nobody has consented."""
    monkeypatch.setattr(get_settings(), "app_env", "production")
    # these tests are about consent: their users are unverified, and production turns that rule on
    monkeypatch.setattr(get_settings(), "require_verified_email", False)
    await with_key(world.owner)
    await with_key(world.viewer)
    await allow_hosted(world.owner, world.workspace_id)
    await new_file(
        world.owner,
        world.workspace_id,
        "Notes",
        doc_state("The Falcon launch date is 12 March."),
    )
    return world


async def agree(client, **over: object):
    body = {"provider": "anthropic", "notice_version": consent.NOTICE_VERSION, **over}
    return await client.post(AGREE, json=body)


async def records(world: World, who: str = "viewer") -> list[RagConsent]:
    async with SessionLocal() as db:
        query = select(RagConsent).where(RagConsent.user_id == world.users[who]["id"])
        return list(await db.scalars(query.order_by(RagConsent.consented_at)))


async def questions_counted(world: World) -> int:
    async with SessionLocal() as db:
        return await db.scalar(
            select(func.count())
            .select_from(RagUsage)
            .where(RagUsage.workspace_id == uuid.UUID(world.workspace_id))
        )


def assert_nothing_sent(resp, model: Scripted) -> None:
    assert resp.status_code == 409, resp.text
    assert "Nothing was sent" in resp.json()["detail"]
    assert "consent" in resp.json()["detail"]
    assert model.calls == []


# --- the notice -----------------------------------------------------------------------------


def test_changing_the_notice_means_a_new_version() -> None:
    """Consent is given to a version. If this fails you changed what the user is told: raise
    NOTICE_VERSION, then pin the new text here."""
    pinned = {1: ("126d98aaf6964d2f", "29e04824a2aac360")}
    got = tuple(
        hashlib.sha256(consent.notice_text(p).encode()).hexdigest()[:16]
        for p in ("anthropic", "custom")
    )
    assert got == pinned[consent.NOTICE_VERSION]


def test_the_notice_says_what_leaves_and_where() -> None:
    text = consent.notice_text("anthropic")
    for part in ("Anthropic", "your question", "your API key", "other members", "own terms"):
        assert part in text, part
    assert "documents" in text and "OpenAI" in consent.notice_text("openai")
    assert "Google" in consent.notice_text("google")
    custom = consent.notice_text("custom")
    assert "other members" in custom and "model server you entered" in custom
    assert "your API key" not in custom  # a custom seat has its own key


# --- the gate -------------------------------------------------------------------------------


async def test_without_a_record_nothing_is_sent(team: World, model: Scripted) -> None:
    assert_nothing_sent(await ask(team.viewer, team.workspace_id, QUESTION), model)
    assert await questions_counted(team) == 0  # and it did not use up a question


async def test_agreeing_stores_who_what_and_when_and_then_it_is_sent(
    team: World, model: Scripted
) -> None:
    resp = await agree(team.viewer)
    assert resp.status_code == 200, resp.text
    assert resp.json()["provider"] == "anthropic"
    assert resp.json()["notice_version"] == consent.NOTICE_VERSION
    (row,) = await records(team)
    assert (row.provider, row.notice_version) == ("anthropic", consent.NOTICE_VERSION)
    assert row.consented_at is not None

    sent = await ask(team.viewer, team.workspace_id, QUESTION)
    assert sent.status_code == 200 and sent.json()["found"] is True, sent.text
    assert len(model.calls) == 1


async def test_agreeing_again_keeps_the_first_record(team: World) -> None:
    await agree(team.viewer)
    (first,) = await records(team)
    assert (await agree(team.viewer)).status_code == 200
    (again,) = await records(team)
    assert again.id == first.id and again.consented_at == first.consented_at


async def test_consent_is_per_user(team: World, model: Scripted) -> None:
    await agree(team.viewer)
    assert (await ask(team.viewer, team.workspace_id, QUESTION)).status_code == 200
    model.calls.clear()
    # the owner has a key and the switch is on, but has not agreed themselves
    assert_nothing_sent(await ask(team.owner, team.workspace_id, QUESTION), model)
    assert await records(team, "owner") == []


async def test_a_changed_notice_needs_new_consent(
    team: World, model: Scripted, monkeypatch
) -> None:
    await agree(team.viewer)
    assert (await ask(team.viewer, team.workspace_id, QUESTION)).status_code == 200
    model.calls.clear()

    monkeypatch.setattr(consent, "NOTICE_VERSION", consent.NOTICE_VERSION + 1)
    assert_nothing_sent(await ask(team.viewer, team.workspace_id, QUESTION), model)
    # agreeing to the old text, as an old page would, does not count
    stale = await agree(team.viewer, notice_version=consent.NOTICE_VERSION - 1)
    assert stale.status_code == 409
    assert_nothing_sent(await ask(team.viewer, team.workspace_id, QUESTION), model)

    assert (await agree(team.viewer)).status_code == 200
    assert (await ask(team.viewer, team.workspace_id, QUESTION)).status_code == 200
    assert len(await records(team)) == 2  # the old record is kept: it says what was agreed to


async def test_consent_to_one_provider_is_not_consent_to_another(
    team: World, model: Scripted
) -> None:
    assert (await agree(team.viewer, provider="openai")).status_code == 200
    assert_nothing_sent(await ask(team.viewer, team.workspace_id, QUESTION), model)  # anthropic


async def test_both_conditions_are_needed(team: World, model: Scripted) -> None:
    await agree(team.viewer)
    off = await team.owner.patch(
        f"/api/workspaces/{team.workspace_id}/rag-settings", json={"hosted_answers": False}
    )
    assert off.status_code == 200
    resp = await ask(team.viewer, team.workspace_id, QUESTION)
    assert resp.status_code == 409 and "owner" in resp.json()["detail"]
    assert model.calls == []


async def test_an_owner_switch_alone_is_not_enough(team: World, model: Scripted) -> None:
    """The switch is on (see the fixture); that is the first condition only."""
    assert_nothing_sent(await ask(team.viewer, team.workspace_id, QUESTION), model)


async def test_a_custom_seat_needs_consent_too(team: World, model: Scripted) -> None:
    from app.routers.council import get_seat_factory

    app.dependency_overrides[get_seat_factory] = lambda: lambda seat: model
    seat = {
        "id": "mine",
        "preset": "groq",
        "model": "m",
        "price_in": 0,
        "price_out": 0,
        "token_cap": 1000,
        "api_key": "k",
    }
    try:
        assert_nothing_sent(await ask(team.owner, team.workspace_id, QUESTION, seat=seat), model)
        assert (await agree(team.owner, provider="custom")).status_code == 200
        done = await ask(team.owner, team.workspace_id, QUESTION, seat=seat)
        assert done.status_code == 200, done.text
    finally:
        app.dependency_overrides.pop(get_seat_factory)


async def test_outside_production_nothing_is_asked(
    team: World, model: Scripted, monkeypatch
) -> None:
    monkeypatch.setattr(get_settings(), "app_env", "development")
    resp = await ask(team.viewer, team.workspace_id, QUESTION)
    assert resp.status_code == 200, resp.text


async def test_the_gate_is_before_retrieval_so_a_question_without_consent_never_reaches_the_index(
    team: World, model: Scripted
) -> None:
    """The gate is before retrieval and before the call: a question with no consent never
    reaches the index either, so it cannot leak through a "not found" timing or a note."""
    resp = await ask(team.viewer, team.workspace_id, "Who won the 1998 football world cup?")
    assert_nothing_sent(resp, model)


# --- what the page asks the server -----------------------------------------------------------


async def test_the_page_can_ask_whether_it_needs_to_show_the_notice(team: World) -> None:
    url = f"/api/workspaces/{team.workspace_id}/ask-consent"
    before = (await team.viewer.get(url)).json()
    assert before["required"] is True and before["consented"] is False
    assert before["notice"] == {
        "provider": "anthropic",
        "version": consent.NOTICE_VERSION,
        "text": consent.notice_text("anthropic"),
    }
    await agree(team.viewer)
    after = (await team.viewer.get(url)).json()
    assert after["required"] is True and after["consented"] is True
    # per user
    other = (await team.owner.get(url)).json()
    assert other["consented"] is False


async def test_outside_production_the_page_is_told_nothing_is_required(
    team: World, monkeypatch
) -> None:
    monkeypatch.setattr(get_settings(), "app_env", "development")
    body = (await team.viewer.get(f"/api/workspaces/{team.workspace_id}/ask-consent")).json()
    assert body["required"] is False and body["notice"] is None


async def test_without_a_key_there_is_no_notice_to_show(world: World, model: Scripted) -> None:
    body = (await world.viewer.get(f"/api/workspaces/{world.workspace_id}/ask-consent")).json()
    assert body["notice"] is None and body["required"] is False


async def test_only_members_can_ask_what_the_notice_is(team: World) -> None:
    resp = await team.outsider.get(f"/api/workspaces/{team.workspace_id}/ask-consent")
    assert resp.status_code in (403, 404)


@pytest.mark.parametrize(
    "body",
    [
        {"provider": "nobody", "notice_version": 1},
        {"provider": "anthropic", "notice_version": "1"},
        {"provider": "anthropic"},
        {"provider": "anthropic", "notice_version": 99},
    ],
)
async def test_a_consent_must_name_the_notice_that_was_shown(team: World, body: dict) -> None:
    resp = await team.viewer.post(AGREE, json=body)
    assert resp.status_code in (409, 422), resp.text
    assert await records(team) == []


async def test_a_consent_needs_a_signed_in_user(team: World) -> None:
    from tests.conftest import new_client

    async with new_client() as anon:
        resp = await anon.post(AGREE, json={"provider": "anthropic", "notice_version": 1})
    assert resp.status_code in (401, 403)
