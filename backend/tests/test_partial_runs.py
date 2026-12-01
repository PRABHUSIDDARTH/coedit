"""A survey run that fails after the revision keeps what it made, says which stage failed, and
the re-run button resumes from there. Seats and the persona server are mocks."""

import json

import httpx
import pytest

from app.config import get_settings
from app.council import pipeline, prompts
from app.council.adapters import get_adapter_factory
from app.council.adapters.base import ProviderError
from app.council.survey import outputs
from app.main import app
from app.models import Provider, Stage
from app.routers.survey import get_survey_transport
from tests.conftest import World
from tests.test_council import output_files, run_to_end
from tests.test_survey_flow import SURVEY, artifacts_of, survey_of
from tests.test_survey_pipeline_fixes import Scripted
from tests.test_survey_rerun import rerun_to_end
from tests.test_survey_runner import Server

FINALS = ("AGENTS.md", "PRD.md", "ARCHITECTURE.md")


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(get_settings(), "doclm_url", "http://survey.test:8009")
    mock = Server()
    app.dependency_overrides[get_survey_transport] = lambda: httpx.MockTransport(mock.handle)
    yield mock
    app.dependency_overrides.pop(get_survey_transport, None)


@pytest.fixture
def scripted():
    adapters = {p: Scripted(p.value) for p in Provider}
    app.dependency_overrides[get_adapter_factory] = lambda: lambda keys: dict(adapters)
    yield adapters
    app.dependency_overrides.pop(get_adapter_factory, None)


def stages_after(run: dict, before: dict) -> list[str]:
    return [s["stage"] for s in run["steps"][len(before["steps"]) :]]


def fail_at(editor, stage: str) -> None:
    editor.error = ProviderError("anthropic", 500)
    editor.fail_stages = {stage}


def healthy(editor) -> None:
    editor.error = None
    editor.fail_stages = None


async def test_a_failed_synthesis_leaves_a_partial_run_that_resumes_there(
    world: World, scripted, server
) -> None:
    editor = scripted[Provider.anthropic]
    fail_at(editor, "synthesis")
    first = await run_to_end(world, survey=SURVEY)
    assert first["status"] == "failed" and "synthesis" in first["error"]
    assert first["partial"] is True and first["failed_stage"] == "synthesis"
    assert first["resume_stages"] == ["synthesis", "architecture"]
    assert "partial: failed at synthesis" in first["report"]
    kept = await artifacts_of(world, first["id"])
    assert {"revised_plan.md", "changes.json", "openapi.yaml"} <= set(kept)
    got = await survey_of(world, first["id"])
    assert got["failed_stage"] == "synthesis" and got["can_rerun"] is True
    healthy(editor)
    server.urls.clear()
    run = await rerun_to_end(world, first["id"])
    assert run["status"] == "done" and run["partial"] is False and run["failed_stage"] is None
    # only what was missing ran: the stored drafts and critiques were used
    assert stages_after(run, first) == ["synthesis", "architecture"]
    assert server.urls == []
    after = await artifacts_of(world, run["id"])
    assert all(after[n] == kept[n] for n in kept if n != "provenance.json")
    assert set(FINALS) <= set(after)
    assert not [n for n, c in after.items() if outputs.is_earlier(c)]
    made_from = json.loads(after["provenance.json"])["files"]
    assert len({made_from[n] for n in (*FINALS, "openapi.yaml", "revised_plan.md")}) == 1
    # the stored drafts really reached the synthesis
    asked = [user for system, user in editor.calls if prompts.stage_of(system) == "synthesis"]
    assert 'id="draft-openai"' in asked[-1] and 'id="critique-google"' in asked[-1]


async def test_a_run_without_a_prd_is_partial_and_resumes_at_synthesis(
    world: World, scripted, server
) -> None:
    editor = scripted[Provider.anthropic]
    complete = editor.synthesis_text
    editor.synthesis_text = "=== FILE: AGENTS.md ===\n# AGENTS.md\nx\n"
    first = await run_to_end(world, survey=SURVEY)
    assert first["status"] == "done"
    assert set(await output_files(world)) == {"AGENTS.md", "ARCHITECTURE.md"}
    assert first["partial"] is True and first["failed_stage"] == "synthesis"
    assert first["resume_stages"] == ["synthesis", "architecture"]
    assert "partial: failed at synthesis" in first["report"]
    assert "the synthesis stage did not produce PRD.md" in first["report"]
    assert (await survey_of(world, first["id"]))["failed_stage"] == "synthesis"
    editor.synthesis_text = complete
    run = await rerun_to_end(world, first["id"])
    assert run["status"] == "done" and run["partial"] is False
    assert stages_after(run, first) == ["synthesis", "architecture"]
    assert set(await output_files(world)) == set(FINALS)


async def test_a_failed_architecture_keeps_the_synthesis_files(
    world: World, scripted, server
) -> None:
    editor = scripted[Provider.anthropic]
    fail_at(editor, "architecture")
    first = await run_to_end(world, survey=SURVEY)
    assert first["partial"] is True and first["failed_stage"] == "architecture"
    assert first["resume_stages"] == ["architecture"]
    assert set(await output_files(world)) == {"AGENTS.md", "PRD.md"}
    healthy(editor)
    run = await rerun_to_end(world, first["id"])
    assert run["status"] == "done" and run["partial"] is False
    assert stages_after(run, first) == ["architecture"]
    assert set(await output_files(world)) == set(FINALS)


async def test_a_run_stopped_at_the_cap_before_architecture_keeps_the_files(
    world: World, scripted, server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(pipeline.MAX_TOKENS, Stage.architecture, 10_000_000)  # cannot fit
    run = await run_to_end(world, survey=SURVEY)
    assert run["status"] == "capped" and "architecture stage" in run["error"]
    assert run["partial"] is True and run["failed_stage"] == "architecture"
    assert {"AGENTS.md", "PRD.md", "openapi.yaml"} <= set(await artifacts_of(world, run["id"]))
    assert set(await output_files(world)) == {"AGENTS.md", "PRD.md"}


async def test_bad_contracts_make_the_run_partial_and_only_they_and_architecture_resume(
    world: World, scripted, server
) -> None:
    editor = scripted[Provider.anthropic]
    editor.stage_text["contracts"] = "not json"
    first = await run_to_end(world, survey=SURVEY)
    assert first["status"] == "done"
    assert first["partial"] is True and first["failed_stage"] == "contracts"
    assert first["resume_stages"] == ["contracts", "architecture"]
    before = await artifacts_of(world, first["id"])
    del editor.stage_text["contracts"]
    run = await rerun_to_end(world, first["id"])
    assert run["status"] == "done" and run["partial"] is False
    assert stages_after(run, first) == ["contracts", "architecture"]
    after = await artifacts_of(world, run["id"])
    assert after["AGENTS.md"] == before["AGENTS.md"] and "openapi.yaml" in after
    assert not [n for n, c in after.items() if outputs.is_earlier(c)]


async def test_too_few_drafts_resume_from_the_drafts(world: World, scripted, server) -> None:
    for provider in (Provider.openai, Provider.google):
        fail_at(scripted[provider], "draft")
    first = await run_to_end(world, survey=SURVEY)
    assert first["failed_stage"] == "drafts"
    assert first["resume_stages"] == ["drafts", "critiques", "synthesis", "architecture"]
    for adapter in scripted.values():
        healthy(adapter)
    run = await rerun_to_end(world, first["id"])
    assert run["status"] == "done"
    assert stages_after(run, first) == [
        *["draft"] * 3,
        *["critique"] * 3,
        "synthesis",
        "architecture",
    ]


async def test_stored_drafts_of_a_seat_that_is_gone_are_not_reused(
    world: World, scripted, server
) -> None:
    fail_at(scripted[Provider.anthropic], "synthesis")
    first = await run_to_end(world, survey=SURVEY)
    healthy(scripted[Provider.anthropic])
    del scripted[Provider.google]
    run = await rerun_to_end(world, first["id"])
    assert run["status"] == "done"
    assert stages_after(run, first) == [
        *["draft"] * 2,
        *["critique"] * 2,
        "synthesis",
        "architecture",
    ]


async def test_a_failed_revision_has_nothing_to_resume(world: World, scripted, server) -> None:
    fail_at(scripted[Provider.anthropic], "revision")
    run = await run_to_end(world, survey=SURVEY)
    assert run["status"] == "failed" and run["partial"] is False and run["resume_stages"] == []


async def test_a_complete_run_is_not_partial_and_reruns_everything(
    world: World, scripted, server
) -> None:
    first = await run_to_end(world, survey=SURVEY)
    assert first["partial"] is False and first["failed_stage"] is None
    run = await rerun_to_end(world, first["id"])
    assert stages_after(run, first)[:2] == ["revision", "contracts"]


async def test_a_run_without_a_survey_is_never_partial(world: World, scripted, server) -> None:
    fail_at(scripted[Provider.anthropic], "synthesis")
    run = await run_to_end(world)
    assert run["status"] == "failed" and run["partial"] is False


async def test_a_contract_over_the_cap_saves_no_contract_file_and_leaves_the_run_partial(
    world: World, scripted, server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "survey_contract_max_components", 1)
    schema = {"type": "object", "properties": {}}
    scripted[Provider.anthropic].stage_text["contracts"] = json.dumps(
        {
            "endpoints": [{"method": "GET", "path": "/a", "request": None, "response": "A"}],
            "components": [{"name": "A", "schema": schema}, {"name": "B", "schema": schema}],
        }
    )
    run = await run_to_end(world, survey=SURVEY)
    assert run["partial"] is True and run["failed_stage"] == "contracts"
    saved = await artifacts_of(world, run["id"])
    assert not [n for n in saved if n == "openapi.yaml" or n.startswith("schemas/")]
    got = await survey_of(world, run["id"])
    assert got["contracts_ok"] is False
    assert "2 components; the limit is 1" in got["contract_problems"]["openapi.yaml"][0]
    assert any("schemas/ not saved" in line for line in run["report"])


async def listed(world: World, run_id: str) -> dict:
    resp = await world.owner.get(f"/api/workspaces/{world.workspace_id}/council/runs")
    assert resp.status_code == 200, resp.text
    return next(r for r in resp.json() if r["id"] == run_id)


async def test_the_runs_list_says_partial_and_keeps_the_stored_status(
    world: World, scripted, server
) -> None:
    editor = scripted[Provider.anthropic]
    complete = editor.synthesis_text
    editor.synthesis_text = "=== FILE: AGENTS.md ===\n# AGENTS.md\nx\n"
    first = await run_to_end(world, survey=SURVEY)
    row = await listed(world, first["id"])
    assert (row["status"], row["partial"], row["failed_stage"]) == ("done", True, "synthesis")
    assert row["resume_stages"] == ["synthesis", "architecture"]
    editor.synthesis_text = complete
    await rerun_to_end(world, first["id"])
    row = await listed(world, first["id"])
    assert (row["status"], row["partial"], row["failed_stage"]) == ("done", False, None)


async def test_the_runs_list_never_calls_a_run_without_a_survey_partial(
    world: World, scripted, server
) -> None:
    fail_at(scripted[Provider.anthropic], "synthesis")
    run = await run_to_end(world)
    row = await listed(world, run["id"])
    assert (row["status"], row["partial"], row["resume_stages"]) == ("failed", False, [])
