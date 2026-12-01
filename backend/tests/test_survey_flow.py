"""The survey stage through the real routes: mocked local model server, fake council seats."""

import asyncio
import json
from collections.abc import Iterator
from decimal import Decimal

import httpx
import pytest
import yaml
from sqlalchemy import func, select

from app.config import get_settings
from app.council import pipeline, prompts
from app.council.adapters import get_adapter_factory
from app.council.adapters.fake import FakeAdapter
from app.council.survey import LABEL
from app.db import SessionLocal
from app.main import app
from app.models import CouncilRun, Provider, RunStatus, SurveyAnswer
from app.routers.survey import get_survey_transport
from tests.conftest import World, new_client
from tests.test_council import BRIEF, finished, output_files, run_to_end, start
from tests.test_survey_runner import GOOD, Server, chat, index_of

SURVEY = {"n": 12, "seed": 42, "concurrency": 2}


@pytest.fixture
def fakes() -> Iterator[dict[Provider, FakeAdapter]]:
    adapters = {p: FakeAdapter(p.value) for p in Provider}
    app.dependency_overrides[get_adapter_factory] = lambda: lambda keys: dict(adapters)
    yield adapters
    app.dependency_overrides.pop(get_adapter_factory, None)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setattr(get_settings(), "doclm_url", "http://survey.test:8009")
    mock = Server()
    app.dependency_overrides[get_survey_transport] = lambda: httpx.MockTransport(mock.handle)
    yield mock
    app.dependency_overrides.pop(get_survey_transport, None)


def base(world: World, run_id: str) -> str:
    return f"/api/workspaces/{world.workspace_id}/council/runs/{run_id}/survey"


async def survey_of(world: World, run_id: str) -> dict:
    resp = await world.owner.get(base(world, run_id))
    assert resp.status_code == 200, resp.text
    return resp.json()


async def artifacts_of(world: World, run_id: str) -> dict[str, str]:
    resp = await world.owner.get(base(world, run_id) + "/artifacts")
    assert resp.status_code == 200, resp.text
    assert resp.json()["label"] == LABEL
    return {a["name"]: a["content"] for a in resp.json()["artifacts"]}


def calls(adapter: FakeAdapter, stage: str) -> list[str]:
    return [user for system, user in adapter.calls if prompts.stage_of(system) == stage]


async def test_with_the_survey_off_nothing_changes(world: World, fakes, server: Server) -> None:
    run = await run_to_end(world)
    assert run["status"] == "done" and run["has_survey"] is False
    assert server.urls == []
    assert {s["stage"] for s in run["steps"]} == {"draft", "critique", "synthesis"}
    assert BRIEF in calls(fakes[Provider.openai], "draft")[0]
    files = await output_files(world)
    body = await world.owner.get(f"/api/files/{files['AGENTS.md']['id']}/versions/1/download")
    assert body.text.startswith("# AGENTS.md") and LABEL not in body.text
    assert (await world.owner.get(base(world, run["id"]))).status_code == 404


async def test_a_survey_run_from_start_to_artifacts(world: World, fakes, server: Server) -> None:
    started = await start(world, survey=SURVEY)
    assert started["has_survey"] is True
    run = await finished(world, started["id"])
    assert run["status"] == "done", run
    assert len(server.bodies) == 12

    stages = [s["stage"] for s in run["steps"]]
    assert stages[:2] == ["revision", "contracts"] and stages[-1] == "architecture"
    synth = fakes[Provider.anthropic]
    # revision gets the plan and the findings, never the raw answers
    (revision_input,) = calls(synth, "revision")
    assert BRIEF.split()[0] in revision_input and '"findings"' in revision_input
    assert "volunteers may not open it" in revision_input  # an example inside a finding
    assert '"problem_severity"' not in revision_input
    # the council's own stages work from the REVISED plan
    drafted = calls(fakes[Provider.openai], "draft")[0]
    added = "Demo output from the fake provider"
    assert added in drafted and BRIEF in drafted  # the original plus what the patch added
    assert added in calls(synth, "contracts")[0]

    got = await survey_of(world, run["id"])
    assert got["label"] == LABEL and got["status"] == "done"
    assert got["progress"] == {"total": 12, "valid": 12, "invalid": 0, "remaining": 0}
    assert (got["n"], got["seed"], got["concurrency"]) == (12, 42, 2)
    assert got["weights"]["role"] and got["stats"]["overall"]["n"] == 12
    assert got["original_plan"] == BRIEF and got["revised_plan"].startswith(BRIEF + "\n")
    known = {f["id"] for f in got["findings"]["findings"]}
    assert got["changes"] and all(set(c["finding_ids"]) <= known for c in got["changes"])
    assert got["survey_changed_plan"] is True and got["rejected_changes"] == []
    assert got["changes"][0]["op"] == "insert_after" and got["rejected_by_reason"] == {}
    assert {d["op"] for d in got["diff"]} >= {"add", "same"}
    assert got["contracts_ok"] is True and got["contract_problems"] == {}

    files = await artifacts_of(world, run["id"])
    assert set(files) == {
        "original_plan.md", "findings.json", "changes.json", "revised_plan.md", "openapi.yaml",
        "schemas/item.schema.json", "AGENTS.md", "ARCHITECTURE.md", "PRD.md", "provenance.json",
        "contracts_report.json",
    }  # fmt: skip
    assert all(LABEL in content for content in files.values())
    assert yaml.safe_load(files["openapi.yaml"])["openapi"].startswith("3.")
    assert json.loads(files["schemas/item.schema.json"])["$comment"] == LABEL
    saved = await output_files(world)
    body = await world.viewer.get(
        f"/api/files/{saved['ARCHITECTURE.md']['id']}/versions/1/download"
    )
    assert body.text.startswith(f"> {LABEL}\n")
    async with SessionLocal() as db:
        assert await db.scalar(select(func.count()).where(SurveyAnswer.run_id == run["id"])) == 12


async def test_invalid_answers_are_dropped_and_counted(world: World, fakes, server: Server) -> None:
    server.reply = lambda body, n: chat("no" if index_of(body) in (1, 5) else json.dumps(GOOD))
    run = await run_to_end(world, survey=SURVEY)
    got = await survey_of(world, run["id"])
    assert run["status"] == "done"
    assert got["progress"] == {"total": 12, "valid": 10, "invalid": 2, "remaining": 0}
    assert got["stats"]["respondents"]["invalid_reasons"] == {"not_parsed": 2}


async def test_no_valid_answer_fails_before_any_council_call(world: World, fakes, server) -> None:
    server.reply = lambda body, n: chat("no")
    run = await run_to_end(world, survey=SURVEY)
    assert run["status"] == "failed" and "valid answer" in run["error"]
    assert all(f.calls == [] for f in fakes.values())


async def test_a_server_that_is_down_fails_clearly_with_no_cloud_fallback(
    world: World, fakes, server: Server
) -> None:
    server.health = httpx.ConnectError("refused")
    run = await run_to_end(world, survey=SURVEY)
    assert run["status"] == "failed" and "local model server" in run["error"].lower()
    assert all(f.calls == [] for f in fakes.values()) and server.bodies == []
    assert await output_files(world) == {}


async def test_resume_after_the_server_dies_keeps_stored_answers(
    world: World, fakes, server: Server
) -> None:
    def dies_after_five(body: dict, n: int) -> httpx.Response:
        if n > 5:
            raise httpx.ConnectError("gone")
        return chat(json.dumps(GOOD))

    server.reply = dies_after_five
    run = await run_to_end(world, survey=SURVEY | {"concurrency": 1})
    assert run["status"] == "failed"
    assert (await survey_of(world, run["id"]))["progress"] == {
        "total": 12, "valid": 5, "invalid": 0, "remaining": 7,
    }  # fmt: skip

    server.reply = lambda body, n: chat(json.dumps(GOOD))
    server.bodies.clear()
    resp = await world.owner.post(base(world, run["id"]) + "/resume", json={})
    assert resp.status_code == 202, resp.text
    run = await finished(world, run["id"])
    assert run["status"] == "done" and run["error"] is None
    assert sorted(index_of(b) for b in server.bodies) == list(range(5, 12))
    assert (await survey_of(world, run["id"]))["progress"]["valid"] == 12
    # a finished run cannot be resumed again
    again = await world.owner.post(base(world, run["id"]) + "/resume", json={})
    assert again.status_code == 409


async def test_an_interrupted_survey_is_failed_at_startup_and_can_resume(
    world: World, fakes, server: Server
) -> None:
    run = await run_to_end(world, survey=SURVEY)
    async with SessionLocal() as db:
        row = await db.get_one(CouncilRun, run["id"])
        row.status = RunStatus.surveying
        await db.commit()
    assert await pipeline.fail_interrupted_runs() >= 1
    assert (await survey_of(world, run["id"]))["status"] == "failed"
    resp = await world.owner.post(base(world, run["id"]) + "/resume", json={})
    assert resp.status_code == 202
    assert (await finished(world, run["id"]))["status"] == "done"


async def test_cancel_stops_the_calls_and_resume_continues(
    world: World, fakes, server: Server
) -> None:
    run = await start(world, survey=SURVEY | {"n": 800})
    for _ in range(400):
        if len(server.bodies) >= 10:
            break
        await asyncio.sleep(0.01)
    busy = await world.owner.post(base(world, run["id"]) + "/resume", json={})
    assert busy.status_code == 409
    resp = await world.owner.post(base(world, run["id"]) + "/cancel")
    assert resp.status_code == 200 and resp.json()["status"] == "cancelled", resp.text
    count = len(server.bodies)
    await asyncio.sleep(0.1)
    got = await survey_of(world, run["id"])
    assert len(server.bodies) == count and got["status"] == "cancelled"
    assert 0 < got["progress"]["valid"] < 800
    assert all(f.calls == [] for f in fakes.values())
    twice = await world.owner.post(base(world, run["id"]) + "/cancel")
    assert twice.status_code == 409


async def test_an_unusable_revision_is_retried_once_then_fails(
    world: World, fakes, server: Server
) -> None:
    fakes[Provider.anthropic].stage_text = {"revision": "I would rather not."}
    run = await run_to_end(world, survey=SURVEY)
    assert run["status"] == "failed" and "revision" in run["error"]
    inputs = calls(fakes[Provider.anthropic], "revision")
    assert len(inputs) == 2 and "could not be used" in inputs[1]
    assert calls(fakes[Provider.openai], "draft") == []


async def test_bad_contracts_are_not_saved_and_the_run_says_so(
    world: World, fakes, server: Server
) -> None:
    fakes[Provider.anthropic].stage_text = {"contracts": "not json"}
    run = await run_to_end(world, survey=SURVEY)
    got = await survey_of(world, run["id"])
    assert run["status"] == "done"
    assert got["contracts_ok"] is False and set(got["contract_problems"]) == {
        "openapi.yaml",
        "schemas/",
    }
    assert len(calls(fakes[Provider.anthropic], "contracts")) == 2
    files = await artifacts_of(world, run["id"])
    # without a valid contract there is no endpoint list, so no ARCHITECTURE.md either
    assert "openapi.yaml" not in files and "ARCHITECTURE.md" not in files
    assert "AGENTS.md" in files and got["architecture_ok"] is False


async def test_council_caps_still_apply(world: World, fakes, server: Server) -> None:
    run = await run_to_end(world, survey=SURVEY, token_cap=50)
    assert run["status"] == "capped" and run["tokens_used"] == 0
    assert (await survey_of(world, run["id"]))["progress"]["valid"] == 12
    assert Decimal(run["cost_usd"]) == 0


async def test_without_doclm_url_the_survey_is_unavailable(
    world: World, fakes, server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "doclm_url", "")
    config = (await world.owner.get("/api/council/config")).json()
    assert config["survey_available"] is False
    resp = await world.owner.post(
        f"/api/workspaces/{world.workspace_id}/council/runs",
        json={"brief": BRIEF, "synth_provider": "anthropic", "token_cap": 1000,
              "cost_cap_usd": "1", "survey": SURVEY},
    )  # fmt: skip
    assert resp.status_code == 409 and "DOCLM_URL" in resp.json()["detail"]
    assert (await run_to_end(world))["status"] == "done"


async def test_config_never_shows_the_url(world: World, server: Server) -> None:
    resp = await world.owner.get("/api/council/config")
    assert resp.json()["survey_available"] is True
    assert (resp.json()["survey_default_n"], resp.json()["survey_max_n"]) == (200, 1000)
    assert "survey.test" not in resp.text


@pytest.mark.parametrize(
    "bad",
    [{"n": 0}, {"n": 1001}, {"concurrency": 9}, {"seed": -1}, {"weights": {"mood": {"a": 1}}}],
)
async def test_start_limits(world: World, fakes, server: Server, bad: dict) -> None:
    resp = await world.owner.post(
        f"/api/workspaces/{world.workspace_id}/council/runs",
        json={"brief": BRIEF, "synth_provider": "anthropic", "token_cap": 1000,
              "cost_cap_usd": "1", "survey": SURVEY | bad},
    )  # fmt: skip
    assert resp.status_code == 422, resp.text


async def test_custom_weights_and_a_random_seed_are_stored(
    world: World, fakes, server: Server
) -> None:
    run = await run_to_end(world, survey={"n": 3, "weights": {"role": {"nurse": 1}}})
    got = await survey_of(world, run["id"])
    assert got["weights"]["role"] == {"nurse": 1} and isinstance(got["seed"], int)
    assert all("nurse" in b["messages"][1]["content"] for b in server.bodies)


async def test_results_are_owner_only_and_tied_to_the_workspace(
    world: World, fakes, server: Server
) -> None:
    run = await run_to_end(world, survey=SURVEY)
    for path in (base(world, run["id"]), base(world, run["id"]) + "/artifacts"):
        assert (await world.viewer.get(path)).status_code == 403
        assert (await world.editor.get(path)).status_code == 403
        assert (await world.outsider.get(path)).status_code == 404
        async with new_client() as anon:
            assert (await anon.get(path)).status_code == 401
    # the outsider's own workspace cannot be used to reach this run
    other = (await world.outsider.post("/api/workspaces", json={"name": "Mine"})).json()
    sneaky = f"/api/workspaces/{other['id']}/council/runs/{run['id']}/survey"
    assert (await world.outsider.get(sneaky)).status_code == 404
    for action in ("/cancel", "/resume"):
        assert (await world.outsider.post(sneaky + action, json={})).status_code == 404
