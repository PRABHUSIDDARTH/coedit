"""Pipeline behaviour added after the first real run: cleaning, loop retries, per-seat sampling,
verified changes, and the architecture stage that follows the contracts."""

import json
import re
from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.council import pipeline, prompts
from app.council.adapters import get_adapter_factory
from app.council.adapters.base import Completion
from app.council.adapters.fake import FakeAdapter
from app.council.adapters.openai_compat import OpenAICompatAdapter
from app.council.seats import SeatConfig
from app.db import SessionLocal
from app.main import app
from app.models import CouncilStep, Provider
from app.routers.council import get_seat_factory
from app.routers.survey import get_survey_transport
from tests.conftest import World
from tests.test_council import BRIEF, output_files, run_to_end
from tests.test_survey_flow import SURVEY, artifacts_of, calls, survey_of
from tests.test_survey_runner import Server

LOOP = "Plot Pal will be free or donation-based to address affordability concerns. " * 12


class Scripted(FakeAdapter):
    """A fake whose reply to a stage can be changed for the first call(s) only."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.first: dict[str, list[tuple[str, int | None]]] = {}  # stage -> [(text, out tokens)]

    async def complete(self, system, user, max_tokens, sampling=None) -> Completion:
        got = await super().complete(system, user, max_tokens, sampling)
        queue = self.first.get(prompts.stage_of(system))
        if queue:
            text, tokens = queue.pop(0)
            return Completion(text, got.input_tokens, tokens or got.output_tokens, got.model)
        return got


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


async def steps_of(run_id: str) -> list[CouncilStep]:
    async with SessionLocal() as db:
        return list(
            await db.scalars(
                select(CouncilStep)
                .where(CouncilStep.run_id == run_id)
                .order_by(CouncilStep.created_at)
            )
        )


# --- cleaning --------------------------------------------------------------------------------


async def test_the_leaked_tag_is_gone_before_anything_is_stored_or_compared(
    world: World, scripted, server
) -> None:
    reply = (
        "=== FILE: revised_plan.md ===\n"
        f"{BRIEF}\nIt will be free to use for every member.\n</untrusted_source>\n<|end|>\n"
        "=== FILE: changes.json ===\n"
        + json.dumps(
            [
                {
                    "change": "Make it free </untrusted_source>",
                    "why": "price",
                    "finding_ids": ["S1"],
                    "plan_before_quote": None,
                    "plan_after_quote": "It will be free to use for every member.",
                }
            ]
        )
    )
    scripted[Provider.anthropic].first["revision"] = [(reply, None)]
    run = await run_to_end(world, survey=SURVEY)
    got = await survey_of(world, run["id"])
    assert run["status"] == "done" and len(got["changes"]) == 1
    stored = [got["revised_plan"], json.dumps(got["diff"]), json.dumps(got["changes"])]
    stored += (await artifacts_of(world, run["id"])).values()
    stored += [s.output_text for s in await steps_of(run["id"])]
    assert not [s for s in stored if "untrusted_source>" in s or "<|end|>" in s]


async def test_a_run_without_a_survey_saves_the_same_bytes_and_makes_the_same_calls(
    world: World, scripted
) -> None:
    run = await run_to_end(world)
    files = await output_files(world)
    synthesis = next(s for s in await steps_of(run["id"]) if s.stage == "synthesis").output_text
    expected = prompts.parse_files(synthesis)
    for name in prompts.ALLOWED_FILES:
        body = await world.viewer.get(f"/api/files/{files[name]['id']}/versions/1/download")
        assert body.text == expected[name]
    assert sum(len(a.calls) for a in scripted.values()) == 7


# --- loops -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "note"),
    [((LOOP, None), "repetition loop"), (("cut off", 4000), "token limit")],
)
async def test_a_looping_or_cut_off_stage_is_retried_once_with_a_penalty(
    world: World, scripted, server, first, note: str
) -> None:
    editor = scripted[Provider.anthropic]
    editor.first["revision"] = [first]
    run = await run_to_end(world, survey=SURVEY)
    assert run["status"] == "done", run
    revision = [s for s in await steps_of(run["id"]) if s.stage == "revision"]
    assert [s.error is None for s in revision] == [False, True]
    assert note in revision[0].error and "retried" in revision[0].error
    assert any(note in line for line in run["report"])
    sent = [s for (system, _), s in zip(editor.calls, editor.samplings, strict=True)
            if prompts.stage_of(system) == "revision"]  # fmt: skip
    assert sent[0] is None and sent[1]["repetition_penalty"] > 1
    assert run["tokens_used"] == sum(s["input_tokens"] + s["output_tokens"] for s in run["steps"])


async def test_a_stage_that_still_loops_is_discarded(world: World, scripted, server) -> None:
    scripted[Provider.anthropic].first["contracts"] = [(LOOP, None)] * 4
    run = await run_to_end(world, survey=SURVEY)
    got = await survey_of(world, run["id"])
    assert run["status"] == "done"
    assert got["contracts_ok"] is False and got["architecture_ok"] is False
    assert "openapi.yaml" not in await artifacts_of(world, run["id"])
    assert any("still repeating" in line for line in run["report"])


async def test_without_a_survey_a_long_reply_is_not_retried(world: World, scripted) -> None:
    scripted[Provider.openai].first["draft"] = [(LOOP, 4000)]
    run = await run_to_end(world)
    assert len([s for s in run["steps"] if s["stage"] == "draft"]) == 3
    assert run["status"] == "done"


# --- seats -----------------------------------------------------------------------------------


async def test_one_underlying_model_gets_a_different_seeded_sampling_per_seat(
    world: World, scripted, server
) -> None:
    run = await run_to_end(world, survey=SURVEY)
    assert run["single_model"] is True  # every fake is the same "model"
    drafts = [
        a.samplings[i]
        for a in scripted.values()
        for i, (system, _) in enumerate(a.calls)
        if prompts.stage_of(system) == "draft"
    ]
    assert len(drafts) == 3 and all(drafts)
    assert len({d["temperature"] for d in drafts}) == 3 and len({d["seed"] for d in drafts}) == 3
    editor = scripted[Provider.anthropic]
    greedy = [
        s for (system, _), s in zip(editor.calls, editor.samplings, strict=True)
        if prompts.stage_of(system) in ("revision", "contracts", "synthesis", "architecture")
    ]  # fmt: skip
    assert greedy == [None] * 4
    again = await run_to_end(world, survey=SURVEY)  # same survey seed, same sampling seeds
    repeat = [s["seed"] for a in scripted.values() for s in a.samplings if s is not None]
    assert again["status"] == "done" and len(set(repeat)) * 2 == len(repeat)


async def test_different_models_keep_their_own_defaults(world: World, scripted) -> None:
    for adapter in scripted.values():
        adapter.model_key = adapter.name
    run = await run_to_end(world)
    assert run["single_model"] is False
    assert all(s is None for a in scripted.values() for s in a.samplings)


def compat(url: str, model: str, local: bool = False) -> OpenAICompatAdapter:
    seat = SeatConfig("a", url, model, 0, 0, 1000)
    return OpenAICompatAdapter(seat, allow_local=True, local_server=local)


def test_which_seats_count_as_one_model() -> None:
    server_a = compat("http://host:8009/v1", "x", local=True)
    server_b = compat("http://host:8009/v1", "y", local=True)
    assert pipeline.single_model({"a": server_a, "b": server_b})  # the server ignores the name
    same = compat("https://api.example.com/v1", "m1")
    other = compat("https://api.example.com/v1", "m2")
    assert pipeline.single_model({"a": same, "b": compat("https://api.example.com/v1", "m1")})
    assert not pipeline.single_model({"a": same, "b": other})
    assert not pipeline.single_model({"a": same, "b": server_a})


@pytest.mark.parametrize(
    ("url", "setting", "same"),
    [
        ("http://127.0.0.1:8009/v1", "http://127.0.0.1:8009", True),
        ("http://host.docker.internal:8009/v1", "http://host.docker.internal:8009/v1/", True),
        ("http://127.0.0.1:8010/v1", "http://127.0.0.1:8009", False),
        ("https://api.example.com/v1", "http://127.0.0.1:8009", False),
        ("http://127.0.0.1:8009/v1", "", False),
    ],
)
def test_a_seat_is_the_local_server_when_host_and_port_match_doclm_url(
    monkeypatch: pytest.MonkeyPatch, url: str, setting: str, same: bool
) -> None:
    monkeypatch.setattr(get_settings(), "doclm_url", setting)
    adapter = get_seat_factory()(SeatConfig("a", url, "m", 0, 0, 1000))
    assert adapter.local_server is same


@pytest.mark.parametrize("local", [True, False])
async def test_the_penalty_is_sent_only_to_the_local_server(local: bool) -> None:
    seen: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "m",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    adapter = compat("http://127.0.0.1:8009/v1", "m", local)
    adapter._client = adapter._client.with_options(
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle))
    )
    await adapter.complete("s", "u", 5, {"temperature": 0.8, "seed": 3, "repetition_penalty": 1.15})
    await adapter.complete("s", "u", 5)
    assert (seen[0]["temperature"], seen[0]["seed"]) == (0.8, 3)
    assert seen[0].get("repetition_penalty") == (1.15 if local else None)
    assert not {"temperature", "seed", "repetition_penalty"} & set(seen[1])


# --- verified changes ------------------------------------------------------------------------


def unverifiable(adapter: FakeAdapter) -> None:
    adapter.stage_text["revision"] = (
        "=== FILE: revised_plan.md ===\nA completely different plan with nothing checkable.\n"
        "=== FILE: changes.json ===\n"
        '[{"change": "Added free sign-in", "finding_ids": ["S1"], "plan_before_quote": null,'
        ' "plan_after_quote": "free sign-in by email"}]'
    )


async def test_with_nothing_verified_the_council_keeps_the_original_plan(
    world: World, scripted, server
) -> None:
    unverifiable(scripted[Provider.anthropic])
    run = await run_to_end(world, survey=SURVEY)
    got = await survey_of(world, run["id"])
    assert run["status"] == "done"
    assert got["changes"] == [] and got["unverified_changes"] == 1
    assert got["rejected_changes"][0]["unverified_reason"] == "after_not_in_revised_plan"
    assert got["plan_source"] == "original"
    drafted = calls(scripted[Provider.openai], "draft")[0]
    assert "completely different plan" not in drafted and BRIEF.split(".")[0] in drafted
    assert len(calls(scripted[Provider.anthropic], "revision")) == 2  # asked once more
    exported = json.loads((await artifacts_of(world, run["id"]))["changes.json"])
    assert exported["changes"] == [] and exported["unverified_claims"] == 1
    assert "Added free sign-in" not in json.dumps(exported)


async def test_the_cite_threshold_is_a_setting(
    world: World, scripted, server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "survey_min_cite_share", 1.0)
    run = await run_to_end(world, survey=SURVEY)
    findings = (await survey_of(world, run["id"]))["findings"]
    assert findings["min_share_to_cite"] == 1.0
    assert all("12 of 12" in f["summary"] for f in findings["findings"] if f["id"][0] in "CMD")


# --- architecture ----------------------------------------------------------------------------


async def test_architecture_comes_after_the_contracts_and_is_given_their_paths(
    world: World, scripted, server
) -> None:
    run = await run_to_end(world, survey=SURVEY)
    got = await survey_of(world, run["id"])
    stages = [s["stage"] for s in run["steps"]]
    assert stages.index("contracts") < stages.index("synthesis") < stages.index("architecture")
    (asked,) = calls(scripted[Provider.anthropic], "architecture")
    allowed = re.search(r'id="allowed-endpoints">\n(.*?)\n</untrusted_source>', asked, re.DOTALL)[1]
    assert allowed.splitlines() == ["GET /items"]
    assert got["architecture_ok"] is True and got["architecture_problems"] == {}
    files = await artifacts_of(world, run["id"])
    assert "## API" in files["ARCHITECTURE.md"]  # the architecture stage's, not synthesis's


async def test_a_failing_architecture_is_retried_reported_and_not_saved(
    world: World, scripted, server
) -> None:
    scripted[Provider.anthropic].stage_text["architecture"] = (
        "Components:\n- web\nAPI:\n- POST /auth/login\n"
    )
    run = await run_to_end(world, survey=SURVEY)
    got = await survey_of(world, run["id"])
    assert run["status"] == "done" and got["architecture_ok"] is False
    problems = got["architecture_problems"]["ARCHITECTURE.md"]
    assert any("headings" in p for p in problems) and any("POST /auth/login" in p for p in problems)
    asked = calls(scripted[Provider.anthropic], "architecture")
    assert len(asked) == 2 and "POST /auth/login" in asked[1].split("could not be used")[1]
    assert "ARCHITECTURE.md" not in await artifacts_of(world, run["id"])
    assert set(await output_files(world)) == {"AGENTS.md", "PRD.md"}
    assert any(line.startswith("ARCHITECTURE.md not saved") for line in run["report"])


async def test_without_a_valid_contract_no_architecture_is_written(
    world: World, scripted, server
) -> None:
    scripted[Provider.anthropic].stage_text["contracts"] = "=== FILE: openapi.yaml ===\na: [\n"
    run = await run_to_end(world, survey=SURVEY)
    got = await survey_of(world, run["id"])
    assert run["status"] == "done"
    assert "no valid OpenAPI" in got["architecture_problems"]["ARCHITECTURE.md"][0]
    assert calls(scripted[Provider.anthropic], "architecture") == []
    assert "ARCHITECTURE.md" not in await output_files(world)
    assert any("openapi.yaml" in line for line in run["report"])
