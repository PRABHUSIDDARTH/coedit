"""Re-running revision, contracts and architecture on a finished survey, without personas."""

import asyncio
import copy
import json
from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import delete, func, select

from app.config import get_settings
from app.council import pipeline, prompts
from app.council.adapters import get_adapter_factory
from app.council.survey import aggregate
from app.db import SessionLocal
from app.main import app
from app.models import CouncilRun, Provider, RunStatus, SurveyAnswer, SurveyRun
from app.routers.survey import get_survey_transport
from tests.conftest import World, new_client
from tests.test_council import BRIEF, finished, output_files, run_to_end
from tests.test_survey_flow import SURVEY, artifacts_of, base, survey_of
from tests.test_survey_pipeline_fixes import Scripted, a_patch, patches
from tests.test_survey_runner import Server


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setattr(get_settings(), "doclm_url", "http://survey.test:8009")
    mock = Server()
    app.dependency_overrides[get_survey_transport] = lambda: httpx.MockTransport(mock.handle)
    yield mock
    app.dependency_overrides.pop(get_survey_transport, None)


@pytest.fixture
def scripted() -> Iterator[dict[Provider, Scripted]]:
    adapters = {p: Scripted(p.value) for p in Provider}
    app.dependency_overrides[get_adapter_factory] = lambda: lambda keys: dict(adapters)
    yield adapters
    app.dependency_overrides.pop(get_adapter_factory, None)


async def rerun(world: World, run_id: str, **body) -> httpx.Response:
    return await world.owner.post(base(world, run_id) + "/rerun", json=body)


async def rerun_to_end(world: World, run_id: str) -> dict:
    resp = await rerun(world, run_id)
    assert resp.status_code == 202, resp.text
    return await finished(world, run_id)


def stages(run: dict) -> list[str]:
    return [s["stage"] for s in run["steps"]]


async def test_rerun_does_only_the_three_later_stages_and_asks_no_persona(
    world: World, scripted, server
) -> None:
    first = await run_to_end(world, survey=SURVEY)
    before = await artifacts_of(world, first["id"])
    server.urls.clear()
    for adapter in scripted.values():
        adapter.calls.clear()
    scripted[Provider.anthropic].stage_text["revision"] = patches(
        a_patch("todo app", "shared todo app", "S2")
    )
    run = await rerun_to_end(world, first["id"])
    assert run["status"] == "done" and run["error"] is None
    assert server.urls == []  # nothing at all went to the survey server
    assert stages(run)[len(stages(first)) :] == ["revision", "contracts", "architecture"]
    assert {prompts.stage_of(s) for a in scripted.values() for s, _ in a.calls} == {
        "revision",
        "contracts",
        "architecture",
    }
    got = await survey_of(world, run["id"])
    assert got["revised_plan"] == BRIEF.replace("todo app", "shared todo app")
    after = await artifacts_of(world, run["id"])
    assert after["revised_plan.md"] != before["revised_plan.md"]
    assert after["AGENTS.md"] == before["AGENTS.md"]  # not regenerated
    assert run["tokens_used"] > first["tokens_used"]  # the run's caps carry on
    assert "ARCHITECTURE.md" in await output_files(world)


async def test_rerun_needs_only_the_stored_statistics_and_applies_the_current_rules(
    world: World, scripted, server, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await run_to_end(world, survey=SURVEY)
    async with SessionLocal() as db:
        survey = await db.get_one(SurveyRun, first["id"])
        stats = copy.deepcopy(survey.stats)
        del stats["not_citable"], stats["assigned_attributes"]  # as the earlier version stored
        survey.stats = stats
        survey.findings = {"findings": [{"id": "G1", "kind": "segment", "summary": "old"}]}
        await db.execute(delete(SurveyAnswer).where(SurveyAnswer.run_id == first["id"]))
        await db.commit()
    monkeypatch.setattr(get_settings(), "doclm_url", "")  # no model server is needed
    scripted[Provider.anthropic].stage_text["revision"] = patches(
        a_patch("todo app", "old todo app", "G1")
    )
    run = await rerun_to_end(world, first["id"])
    got = await survey_of(world, run["id"])
    assert run["status"] == "done"
    assert got["findings"] == aggregate.findings_from_stats(got["stats"], 0.10)[0]
    assert "old" not in json.dumps(got["findings"])
    assert got["changes"] == [] and got["survey_changed_plan"] is False
    async with SessionLocal() as db:
        assert (
            await db.scalar(select(func.count()).where(SurveyAnswer.run_id == first["id"])) == 0
        )  # none were invented


async def test_a_file_that_fails_on_rerun_does_not_keep_the_old_artifact(
    world: World, scripted, server
) -> None:
    first = await run_to_end(world, survey=SURVEY)
    scripted[Provider.anthropic].stage_text["contracts"] = "=== FILE: openapi.yaml ===\na: [\n"
    run = await rerun_to_end(world, first["id"])
    files = await artifacts_of(world, run["id"])
    got = await survey_of(world, run["id"])
    assert got["contracts_ok"] is False and got["architecture_ok"] is False
    assert not {"openapi.yaml", "schemas/item.schema.json", "ARCHITECTURE.md"} & set(files)
    assert {"original_plan.md", "findings.json", "revised_plan.md", "AGENTS.md"} <= set(files)


async def test_rerun_is_refused_without_a_finished_survey_or_while_working(
    world: World, scripted, server
) -> None:
    server.health = httpx.ConnectError("refused")
    broken = await run_to_end(world, survey=SURVEY)
    resp = await rerun(world, broken["id"])
    assert resp.status_code == 409 and "has not finished" in resp.json()["detail"]
    plain = await run_to_end(world)
    assert (await rerun(world, plain["id"])).status_code == 404

    server.health = httpx.Response(200, json={"status": "ok", "base_model": "phi4-mini-base"})
    done = await run_to_end(world, survey=SURVEY)
    async with SessionLocal() as db:
        row = await db.get_one(CouncilRun, done["id"])
        row.status = RunStatus.contracting
        await db.commit()
    resp = await rerun(world, done["id"])
    assert resp.status_code == 409 and "still working" in resp.json()["detail"]


async def test_two_reruns_at_once_start_only_one(world: World, scripted, server) -> None:
    first = await run_to_end(world, survey=SURVEY)
    got = await asyncio.gather(rerun(world, first["id"]), rerun(world, first["id"]))
    assert sorted(r.status_code for r in got) == [202, 409]
    run = await finished(world, first["id"])
    assert stages(run).count("revision") == stages(first).count("revision") + 1
    assert not pipeline.is_running(first["id"]) or run["status"] == "done"


async def test_the_survey_view_says_when_a_rerun_is_possible(
    world: World, scripted, server
) -> None:
    done = await run_to_end(world, survey=SURVEY)
    assert (await survey_of(world, done["id"]))["can_rerun"] is True
    server.health = httpx.ConnectError("refused")
    broken = await run_to_end(world, survey=SURVEY)
    assert (await survey_of(world, broken["id"]))["can_rerun"] is False


async def test_only_the_owner_may_rerun(world: World, scripted, server) -> None:
    done = await run_to_end(world, survey=SURVEY)
    url = base(world, done["id"]) + "/rerun"
    assert (await world.viewer.post(url, json={})).status_code == 403
    assert (await world.editor.post(url, json={})).status_code == 403
    assert (await world.outsider.post(url, json={})).status_code == 404
    async with new_client() as anon:
        assert (await anon.post(url, json={})).status_code == 401
