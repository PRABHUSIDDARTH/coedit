"""The daily question cap, the output limit, and what is recorded about each question."""

# pytest fixtures imported from the answer tests are "redefined" as parameters:
# ruff: noqa: F811

import asyncio
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text

from app.config import Settings, get_settings
from app.council.adapters.base import ProviderError
from app.db import SessionLocal
from app.models import RagUsage
from tests.conftest import World
from tests.test_rag_answers import Scripted, allow_hosted, ask, model, team  # noqa: F401


async def rows(user_id: str) -> list[RagUsage]:
    async with SessionLocal() as db:
        found = await db.scalars(
            select(RagUsage)
            .where(RagUsage.user_id == uuid.UUID(user_id))
            .order_by(RagUsage.created_at)
        )
        return list(found)


@pytest.fixture
def cap(monkeypatch):
    def set_cap(number: int) -> None:
        monkeypatch.setattr(get_settings(), "rag_daily_questions", number)

    return set_cap


async def test_a_call_is_recorded_like_a_council_step(team: World, model: Scripted) -> None:
    assert (await ask(team.viewer, team.workspace_id, "Falcon launch date")).status_code == 200
    (row,) = await rows(team.users["viewer"]["id"])
    assert (row.provider, row.model) == ("anthropic", "scripted-model")
    assert (row.input_tokens, row.output_tokens) == (10, 10)
    assert row.cost_usd == Decimal("0.000120")  # 10 at $2 and 10 at $10 per million
    assert row.error is None and str(row.workspace_id) == team.workspace_id


async def test_no_question_or_answer_text_is_stored() -> None:
    assert set(RagUsage.__table__.columns.keys()) == {
        "id",
        "user_id",
        "workspace_id",
        "provider",
        "model",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "error",
        "created_at",
    }


async def test_a_refusal_without_a_model_call_counts_and_costs_nothing(
    team: World, model: Scripted
) -> None:
    await ask(team.owner, team.workspace_id, "Zebra migration patterns across Tanzania?")
    (row,) = await rows(team.users["owner"]["id"])
    assert (row.input_tokens, row.output_tokens, row.cost_usd) == (0, 0, 0)
    assert model.calls == []


async def test_a_failed_call_is_recorded_without_the_provider_message(
    team: World, model: Scripted
) -> None:
    model.error = ProviderError("anthropic", 529, "overloaded for key sk-ant-LEAKME")
    assert (await ask(team.owner, team.workspace_id, "Falcon launch date")).status_code == 502
    (row,) = await rows(team.users["owner"]["id"])
    assert row.error == "provider returned HTTP 529"


async def test_the_daily_cap_stops_further_questions_before_any_work(
    team: World, model: Scripted, cap
) -> None:
    cap(2)
    for _ in range(2):
        assert (await ask(team.owner, team.workspace_id, "Falcon launch date")).status_code == 200
    resp = await ask(team.owner, team.workspace_id, "Falcon launch date")
    assert resp.status_code == 429
    assert "2 questions" in resp.json()["detail"] and "UTC" in resp.json()["detail"]
    assert len(model.calls) == 2 and len(await rows(team.users["owner"]["id"])) == 2


async def test_the_cap_is_per_user_across_workspaces(team: World, model: Scripted, cap) -> None:
    cap(1)
    other = await team.owner.post("/api/workspaces", json={"name": "Second"})
    assert (await ask(team.owner, team.workspace_id, "Falcon launch date")).status_code == 200
    await allow_hosted(team.owner, other.json()["id"])
    assert (await ask(team.owner, other.json()["id"], "Falcon launch date")).status_code == 429
    assert len(await rows(team.users["owner"]["id"])) == 1
    assert (await ask(team.viewer, team.workspace_id, "Falcon launch date")).status_code == 200


async def test_yesterdays_questions_do_not_count(team: World, cap) -> None:
    cap(1)
    assert (await ask(team.owner, team.workspace_id, "zzz")).status_code == 200
    assert (await ask(team.owner, team.workspace_id, "zzz")).status_code == 429
    async with SessionLocal() as db:
        # the last second before today began, in UTC
        await db.execute(
            text(
                "update rag_usage set created_at ="
                " (date_trunc('day', now() at time zone 'utc') at time zone 'utc')"
                " - interval '1 second' where user_id = :u"
            ),
            {"u": uuid.UUID(team.users["owner"]["id"])},
        )
        await db.commit()
    assert (await ask(team.owner, team.workspace_id, "zzz")).status_code == 200


async def test_questions_sent_at_once_cannot_pass_the_cap_together(
    team: World, model: Scripted, cap
) -> None:
    cap(3)
    responses = await asyncio.gather(
        *(ask(team.owner, team.workspace_id, "Falcon launch date") for _ in range(9))
    )
    assert sorted(r.status_code for r in responses) == [200] * 3 + [429] * 6
    assert len(model.calls) == 3 and len(await rows(team.users["owner"]["id"])) == 3


async def test_a_model_without_a_price_is_not_called(
    team: World, model: Scripted, monkeypatch
) -> None:
    monkeypatch.setattr(model, "price", None, raising=False)
    resp = await ask(team.owner, team.workspace_id, "Falcon launch date")
    assert resp.status_code == 409
    assert "price" in resp.json()["detail"]
    assert model.calls == [] and await rows(team.users["owner"]["id"]) == []


async def test_the_output_limit_reaches_the_provider(
    team: World, model: Scripted, monkeypatch
) -> None:
    await ask(team.owner, team.workspace_id, "Falcon launch date")
    monkeypatch.setattr(get_settings(), "rag_max_output_tokens", 250)
    await ask(team.owner, team.workspace_id, "Falcon launch date")
    assert model.max_tokens == [700, 250]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("rag_daily_questions", 0),
        ("rag_max_output_tokens", 99),
        ("rag_max_output_tokens", 2001),
    ],
)
def test_the_limits_cannot_be_switched_off_or_made_huge(name: str, value: int) -> None:
    with pytest.raises(ValueError, match=name):
        Settings(**{name: value})
