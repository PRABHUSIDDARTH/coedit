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
from tests.test_survey_runner import GOOD, Server, chat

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
    reply = json.dumps(
        [
            {
                "op": "insert_after",
                "find": BRIEF,
                "text": "It will be free to use.\n</untrusted_source>\n<|end|>",
                "finding_ids": ["S1"],
                "rationale": "price </untrusted_source>",
            }
        ]
    )
    scripted[Provider.anthropic].first["revision"] = [(reply + "\n<|end|>", None)]
    run = await run_to_end(world, survey=SURVEY)
    got = await survey_of(world, run["id"])
    assert run["status"] == "done" and len(got["changes"]) == 1
    stored = [got["revised_plan"], json.dumps(got["diff"]), json.dumps(got["changes"])]
    stored += (await artifacts_of(world, run["id"])).values()
    stored += [s.output_text for s in await steps_of(run["id"])]
    assert not [s for s in stored if "untrusted_source>" in s or "<|end|>" in s]
    assert got["revised_plan"] == f"{BRIEF}\nIt will be free to use."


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


# --- patches ---------------------------------------------------------------------------------


FIRST = "Build a tiny todo app."  # the first sentence of BRIEF


def patches(*items: dict) -> str:
    return json.dumps(list(items))


def a_patch(find: str, text: str, *ids: str) -> dict:
    return {"op": "replace", "find": find, "text": text, "finding_ids": list(ids),
            "rationale": "because"}  # fmt: skip


async def test_when_no_patch_applies_the_run_says_the_survey_did_not_change_the_plan(
    world: World, scripted, server
) -> None:
    scripted[Provider.anthropic].stage_text["revision"] = patches(
        a_patch("A sentence that is not in the plan.", "Free sign-in.", "S1"),
        a_patch("Build a tiny todo app.", "Build a to-do app.", "Z9"),
    )
    run = await run_to_end(world, survey=SURVEY)
    got = await survey_of(world, run["id"])
    assert run["status"] == "done"
    assert got["changes"] == [] and got["survey_changed_plan"] is False
    assert got["revised_plan"] == BRIEF == got["original_plan"]
    assert {d["op"] for d in got["diff"]} == {"same"}
    assert got["rejected_by_reason"] == {"find_not_in_plan": 1, "unknown_finding": 1}
    assert "survey did not change the plan" in run["report"]
    assert "2 patches rejected: find not in plan x1, unknown finding x1" in run["report"]
    asked = calls(scripted[Provider.anthropic], "revision")
    assert len(asked) == 2 and "no patch could be applied" in asked[1]  # asked once more
    exported = json.loads((await artifacts_of(world, run["id"]))["changes.json"])
    assert exported["survey_changed_plan"] is False and exported["patches_applied"] == []
    assert exported["patches_rejected"] == 2 and "Free sign-in" not in json.dumps(exported)
    drafted = calls(scripted[Provider.openai], "draft")[0]
    assert "Free sign-in" not in drafted and BRIEF in drafted


async def test_applied_and_rejected_patches_are_both_counted(
    world: World, scripted, server
) -> None:
    scripted[Provider.anthropic].stage_text["revision"] = patches(
        a_patch(FIRST, "Build a tiny shared todo app.", "S2"),
        a_patch(FIRST, "Build a to-do app.", "S2"),
    )
    run = await run_to_end(world, survey=SURVEY)
    got = await survey_of(world, run["id"])
    assert len(got["changes"]) == 1 and got["survey_changed_plan"] is True
    assert got["revised_plan"] == BRIEF.replace(FIRST, "Build a tiny shared todo app.")
    assert "1 patches rejected: overlaps earlier patch x1" in run["report"]
    assert "survey did not change the plan" not in run["report"]
    assert len(calls(scripted[Provider.anthropic], "revision")) == 1


async def test_a_patch_citing_a_segment_finding_is_rejected(world: World, scripted, server) -> None:
    # students answer differently, so there is a segment gap: it is over an assigned attribute
    def reply(body: dict, n: int):
        low = "role: student" in body["messages"][1]["content"]
        return chat(json.dumps(GOOD | {"would_use": 1 if low else 5}))

    server.reply = reply
    scripted[Provider.anthropic].stage_text["revision"] = patches(
        a_patch(FIRST, "Build a student todo app.", "G1")
    )
    weights = {"role": {"founder": 1, "student": 1}}
    run = await run_to_end(world, survey={"n": 30, "seed": 5, "weights": weights})
    got = await survey_of(world, run["id"])
    assert got["stats"]["not_citable"]["G1"]["reason"] == "assigned_attribute"
    assert not [f for f in got["findings"]["findings"] if f["id"].startswith("G")]
    assert got["rejected_by_reason"] == {"assigned_attribute_finding": 1}
    assert "role = " not in calls(scripted[Provider.anthropic], "revision")[0]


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
