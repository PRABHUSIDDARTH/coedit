# ruff: noqa: F811  (fixtures are imported)
"""A survey answered by the user's own seat, through the real routes (fake seats)."""

from decimal import Decimal

from app.council.survey import LABEL
from app.models import Provider
from tests.conftest import World
from tests.test_council import BRIEF, finished, start
from tests.test_survey_flow import base, fakes, survey_of  # noqa: F401

SEAT = {"n": 3000, "seed": 7, "respondent_seat": "openai", "batch_size": 20,
        "respondent_cost_cap_usd": "5"}  # fmt: skip


async def test_three_thousand_personas_in_batches_on_the_users_own_seat(world: World, fakes):
    started = await start(world, survey=SEAT, token_cap=200_000, cost_cap_usd="5")
    run = await finished(world, started["id"])
    assert run["status"] == "done", run
    asked = [u for s, u in fakes[Provider.openai].calls if u.startswith("The people:")]
    assert len(asked) == 150  # 3000 / 20, not 3000
    got = await survey_of(world, run["id"])
    assert got["label"] == LABEL
    assert got["progress"] == {"total": 3000, "valid": 3000, "invalid": 0, "remaining": 0}
    assert got["respondent_seat"] == "openai" and got["batch_size"] == 20
    assert got["respondent_tokens"] > 0 and Decimal(got["respondent_cost_usd"]) > 0
    assert Decimal(got["respondent_cost_usd"]) < Decimal(got["respondent_cost_cap_usd"])
    assert got["stats"]["overall"]["n"] == 3000


async def test_local_server_limit_stays_1000_and_seat_needs_a_cap(world: World, fakes):
    url = f"/api/workspaces/{world.workspace_id}/council/runs"
    body = {"brief": BRIEF, "synth_provider": "anthropic", "token_cap": 100_000,
            "cost_cap_usd": "2"}  # fmt: skip
    for survey, text in [
        ({"n": 2000}, "at most 1000"),
        ({"n": 50, "respondent_seat": "openai"}, "spend cap"),
        ({"n": 50, "respondent_seat": "nope", "respondent_cost_cap_usd": "1"}, "not one of"),
    ]:
        resp = await world.owner.post(url, json=body | {"survey": survey})
        assert resp.status_code == 422 and text in resp.text, resp.text


async def test_refused_before_any_call_when_the_estimate_exceeds_the_cap(world: World, fakes):
    survey = SEAT | {"respondent_cost_cap_usd": "0.0001"}
    url = f"/api/workspaces/{world.workspace_id}/council/runs"
    body = {"brief": BRIEF, "synth_provider": "anthropic", "token_cap": 100_000,
            "cost_cap_usd": "2", "survey": survey}  # fmt: skip
    resp = await world.owner.post(url, json=body)
    assert resp.status_code == 422 and "would cost about" in resp.text
    assert fakes[Provider.openai].calls == []


async def test_the_spend_cap_stops_the_run_with_a_clear_error(world: World, fakes):
    fakes[Provider.openai].tokens = (200_000, 100_000)  # ~$0.9 a call at the fake price
    survey = SEAT | {"n": 200, "respondent_cost_cap_usd": "1.5"}
    run = await finished(world, (await start(world, survey=survey))["id"])
    assert run["status"] == "failed" and "spend cap" in run["error"]
    got = await survey_of(world, run["id"])
    assert 0 < got["progress"]["valid"] < 200
    assert Decimal(got["respondent_cost_usd"]) >= Decimal("1.5")


async def test_estimate_endpoint(world: World):
    url = f"/api/workspaces/{world.workspace_id}/council/survey/estimate"
    resp = await world.owner.post(
        url, json={"model": "claude-haiku-5-5", "n": 3000, "batch_size": 20, "brief_chars": 3000}
    )
    assert resp.status_code == 200, resp.text
    out = resp.json()
    assert out["calls"] == 165 and Decimal(out["cost_usd"]) < Decimal("0.5")
    assert "not market evidence" in out["note"]
    nope = await world.owner.post(url, json={"model": "mystery", "n": 10, "brief_chars": 10})
    assert nope.status_code == 422
    assert (
        await world.viewer.post(url, json={"model": "x", "n": 1, "brief_chars": 1})
    ).status_code == 403
