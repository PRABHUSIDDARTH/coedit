"""Re-running revision, contracts and architecture on a finished survey, without personas."""

import asyncio
import copy
import hashlib
import json
from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import delete, func, select

from app.config import get_settings
from app.council import pipeline, prompts
from app.council.adapters import get_adapter_factory
from app.council.adapters.base import ProviderError
from app.council.survey import aggregate, outputs
from app.db import SessionLocal
from app.main import app
from app.models import CouncilRun, Provider, RunStatus, SurveyAnswer, SurveyRun
from app.routers.survey import get_survey_transport
from tests.conftest import World, new_client
from tests.test_council import BRIEF, finished, run_to_end
from tests.test_survey_flow import SURVEY, artifacts_of, base, calls, survey_of
from tests.test_survey_pipeline_fixes import FIRST, Scripted, a_patch, patches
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


NEW_FIRST = "Build a tiny shared todo app."
LATER = ["revision", "contracts", *["draft"] * 3, *["critique"] * 3, "synthesis", "architecture"]
FINALS = ("AGENTS.md", "PRD.md", "ARCHITECTURE.md")


def sha(plan: str) -> str:
    return hashlib.sha256(plan.strip().encode()).hexdigest()


def change_the_plan(editor) -> None:
    editor.stage_text["revision"] = patches(a_patch(FIRST, NEW_FIRST, "S2"))


async def body_of(world: World, name: str) -> str:
    """The newest workspace file of that name."""
    tree = (await world.viewer.get(f"/api/workspaces/{world.workspace_id}/tree")).json()
    newest = max((f for f in tree["files"] if f["name"] == name), key=lambda f: f["updated_at"])
    got = await world.viewer.get(f"/api/files/{newest['id']}/versions/1/download")
    return got.text


async def test_rerun_runs_the_normal_later_stages_in_order_and_asks_no_persona(
    world: World, scripted, server
) -> None:
    first = await run_to_end(world, survey=SURVEY)
    assert stages(first) == LATER  # a normal survey run does the same stages in the same order
    before = await artifacts_of(world, first["id"])
    server.urls.clear()
    for adapter in scripted.values():
        adapter.calls.clear()
    change_the_plan(scripted[Provider.anthropic])
    run = await rerun_to_end(world, first["id"])
    assert run["status"] == "done" and run["error"] is None
    assert server.urls == []  # nothing at all went to the survey server
    assert stages(run)[len(stages(first)) :] == LATER
    revised = (await survey_of(world, run["id"]))["revised_plan"]
    assert revised == BRIEF.replace(FIRST, NEW_FIRST)
    # every stage after the revision was given the revised plan
    for adapter in scripted.values():
        for system, user in adapter.calls:
            stage = prompts.stage_of(system)
            if stage != "revision":
                assert NEW_FIRST in user and FIRST not in user, stage
    after = await artifacts_of(world, run["id"])
    # (the fake's ARCHITECTURE.md text is fixed; provenance below shows it was rewritten)
    assert all(after[n] != before[n] for n in ("AGENTS.md", "PRD.md"))
    assert not [n for n, c in after.items() if outputs.is_earlier(c)]
    made_from = json.loads(after["provenance.json"])["files"]
    assert {made_from[n] for n in (*FINALS, "openapi.yaml", "revised_plan.md")} == {sha(revised)}
    assert run["tokens_used"] > first["tokens_used"]  # the run's caps carry on
    assert (await survey_of(world, run["id"]))["earlier_files"] == []


async def test_a_failed_stage_keeps_the_earlier_files_marked_and_says_which(
    world: World, scripted, server
) -> None:
    first = await run_to_end(world, survey=SURVEY)
    change_the_plan(scripted[Provider.anthropic])
    await rerun_to_end(world, first["id"])  # files now come from a revised plan
    scripted[Provider.anthropic].error = ProviderError("anthropic", 500)
    scripted[Provider.anthropic].fail_stages = {"synthesis"}
    run = await rerun_to_end(world, first["id"])
    assert run["status"] == "failed" and "synthesis" in run["error"]
    files = await artifacts_of(world, run["id"])
    for name in FINALS:
        assert outputs.is_earlier(files[name]) and "from an earlier revised plan" in files[name]
        assert outputs.EARLIER_MARK in await body_of(world, name)  # the handoff pack too
    assert not outputs.is_earlier(files["openapi.yaml"])  # that stage did succeed
    got = await survey_of(world, run["id"])
    assert set(got["earlier_files"]) == set(FINALS)
    (line,) = [x for x in run["report"] if x.startswith("not regenerated")]
    assert all(name in line for name in FINALS)


async def test_files_made_from_the_original_plan_are_marked_as_such(
    world: World, scripted, server
) -> None:
    editor = scripted[Provider.anthropic]
    editor.stage_text["revision"] = "[]"  # the first run keeps the original plan
    first = await run_to_end(world, survey=SURVEY)
    editor.stage_text["contracts"] = "=== FILE: openapi.yaml ===\na: [\n"
    run = await rerun_to_end(world, first["id"])
    files = await artifacts_of(world, run["id"])
    got = await survey_of(world, run["id"])
    assert got["contracts_ok"] is False and got["architecture_ok"] is False
    for name in ("openapi.yaml", "schemas/item.schema.json", "ARCHITECTURE.md"):
        assert outputs.is_earlier(files[name]) and "from the original plan" in files[name], name
    # the other stages still ran from this re-run's plan
    assert not outputs.is_earlier(files["AGENTS.md"]) and not outputs.is_earlier(files["PRD.md"])
    assert "ARCHITECTURE.md" in got["earlier_files"]
    # the old contract is not used to check or write a new architecture
    asked = calls(editor, "architecture")
    assert len(asked) == 1


async def test_a_run_stopped_at_its_cap_names_the_stage_and_marks_what_is_left(
    world: World, scripted, server
) -> None:
    first = await run_to_end(world, survey=SURVEY)
    async with SessionLocal() as db:
        row = await db.get_one(CouncilRun, first["id"])
        row.token_cap = row.tokens_used + 100
        await db.commit()
    run = await rerun_to_end(world, first["id"])
    assert run["status"] == "capped" and "revision stage" in run["error"]
    files = await artifacts_of(world, run["id"])
    assert all(outputs.is_earlier(files[n]) for n in (*FINALS, "openapi.yaml", "revised_plan.md"))


async def test_a_missing_prd_is_reported(world: World, scripted, server) -> None:
    scripted[Provider.anthropic].synthesis_text = "=== FILE: AGENTS.md ===\n# AGENTS.md\nx\n"
    run = await run_to_end(world, survey=SURVEY)
    assert "the synthesis stage did not produce PRD.md" in run["report"]


async def test_progress_comes_from_the_saved_totals_not_the_answer_rows(
    world: World, scripted, server
) -> None:
    first = await run_to_end(world, survey=SURVEY)
    async with SessionLocal() as db:
        await db.execute(delete(SurveyAnswer).where(SurveyAnswer.run_id == first["id"]))
        await db.commit()
    want = {"total": 12, "valid": 12, "invalid": 0, "remaining": 0}
    assert (await survey_of(world, first["id"]))["progress"] == want
    run = await rerun_to_end(world, first["id"])
    assert (await survey_of(world, run["id"]))["progress"] == want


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
        a_patch(FIRST, "Build an old todo app.", "G1")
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
