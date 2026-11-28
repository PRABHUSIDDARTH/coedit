"""An optional seat for revision, contracts and architecture only, under a $1 cap. Fake seats
with prices; the persona server is a mock. No key is real and nothing leaves the test."""

import json
import logging
from collections.abc import Iterator
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.council import netguard, prompts
from app.council.adapters import get_adapter_factory
from app.council.adapters.fake import FakeAdapter
from app.council.prices import Price
from app.db import SessionLocal
from app.main import app
from app.models import CouncilRun, CouncilStep, SurveyArtifact
from app.routers.council import get_seat_factory
from app.routers.survey import get_survey_transport
from tests.conftest import World
from tests.test_council import BRIEF, finished
from tests.test_survey_flow import SURVEY, base
from tests.test_survey_runner import Server

KEY = "gsk_" + "ONERUNKEYONERUNKEYONERUN12345678"  # fake-secret-ok
STAGE_STAGES = {"revision", "contracts", "architecture"}


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setattr(get_settings(), "doclm_url", "http://survey.test:8009")
    mock = Server()
    app.dependency_overrides[get_survey_transport] = lambda: httpx.MockTransport(mock.handle)
    yield mock
    app.dependency_overrides.pop(get_survey_transport, None)


@pytest.fixture
def made(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, FakeAdapter]]:
    adapters: dict[str, FakeAdapter] = {}

    def make(seat) -> FakeAdapter:
        adapter = FakeAdapter(seat.seat_id, seat.model)
        adapter.model_key = seat.seat_id
        adapter.price = Price(seat.price_in, seat.price_out)  # type: ignore[attr-defined]
        adapter.token_cap = seat.token_cap  # type: ignore[attr-defined]
        adapters[seat.seat_id] = adapter
        return adapter

    async def public(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    monkeypatch.setattr(netguard, "system_resolver", public)
    app.dependency_overrides[get_adapter_factory] = lambda: lambda keys: {}
    app.dependency_overrides[get_seat_factory] = lambda: make
    yield adapters
    app.dependency_overrides.pop(get_adapter_factory, None)
    app.dependency_overrides.pop(get_seat_factory, None)


def seat(seat_id: str, price: str = "0", key: str | None = None) -> dict:
    return {
        "id": seat_id,
        "preset": "groq",
        "model": f"model-{seat_id}",
        "price_in": price,
        "price_out": price,
        "token_cap": 200_000,
        "api_key": key or "k-" + seat_id,
    }


SEATS = [seat("free-a"), seat("free-b"), seat("paid", "10", KEY)]


async def post(world: World, **body) -> httpx.Response:
    request = {
        "brief": BRIEF,
        "output_folder_id": world.folder_id,
        "synth_provider": "free-a",
        "seats": SEATS,
        "token_cap": 200_000,
        "cost_cap_usd": "5",
        "survey": SURVEY,
        "stage_seat": "paid",
        **body,
    }
    return await world.owner.post(
        f"/api/workspaces/{world.workspace_id}/council/runs", json=request
    )


async def done(world: World, **body) -> dict:
    resp = await post(world, **body)
    assert resp.status_code == 202, resp.text
    return await finished(world, resp.json()["id"])


def by_stage(run: dict) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for step in run["steps"]:
        out.setdefault(step["stage"], set()).add(step["provider"])
    return out


async def test_the_stage_seat_does_only_revision_contracts_and_architecture(
    world: World, made, server, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        run = await done(world)
    assert run["status"] == "done", run
    used = by_stage(run)
    assert all(used[stage] == {"paid"} for stage in STAGE_STAGES)
    assert used["draft"] == used["critique"] == {"free-a", "free-b"}
    assert used["synthesis"] == {"free-a"}
    assert {prompts.stage_of(system) for system, _ in made["paid"].calls} == STAGE_STAGES
    # persona calls went to the survey server alone, and it saw nothing else
    assert len(server.bodies) == 12 and all(b["task"] == "survey" for b in server.bodies)
    assert KEY not in json.dumps(server.bodies)
    # the $1 cap applies although $5 was asked for, and the cost is shown
    assert Decimal(run["cost_cap_usd"]) == 1
    paid = sum(Decimal(s["cost_usd"]) for s in run["steps"] if s["provider"] == "paid")
    assert 0 < paid == Decimal(run["cost_usd"]) <= 1
    # the key is used for this run only: it is not stored or logged
    async with SessionLocal() as db:
        rows = [await db.get_one(CouncilRun, run["id"])]
        rows += list(await db.scalars(select(CouncilStep).where(CouncilStep.run_id == run["id"])))
        rows += list(
            await db.scalars(select(SurveyArtifact).where(SurveyArtifact.run_id == run["id"]))
        )
    stored = json.dumps([[str(v) for v in vars(r).values()] for r in rows])
    assert KEY not in stored and KEY not in caplog.text and KEY not in json.dumps(run)


async def test_the_cap_stops_the_paid_seat_before_it_can_pass_one_dollar(
    world: World, made, server
) -> None:
    dear = [seat("free-a"), seat("free-b"), seat("paid", "5000", KEY)]
    run = await done(world, seats=dear)
    assert run["status"] == "capped" and "revision stage" in run["error"]
    assert made["paid"].calls == [] and Decimal(run["cost_usd"]) == 0


async def test_without_a_stage_seat_nothing_changes(world: World, made, server) -> None:
    run = await done(world, stage_seat=None)
    used = by_stage(run)
    assert all(used[stage] == {"free-a"} for stage in STAGE_STAGES)
    assert used["draft"] == {"free-a", "free-b", "paid"}
    assert Decimal(run["cost_cap_usd"]) == 5


async def test_a_rerun_with_a_stage_seat_is_capped_at_one_dollar_too(
    world: World, made, server
) -> None:
    run = await done(world, stage_seat=None, seats=SEATS[:2])
    resp = await world.owner.post(
        base(world, run["id"]) + "/rerun", json={"seats": SEATS, "stage_seat": "paid"}
    )
    assert resp.status_code == 202, resp.text
    again = await finished(world, run["id"])
    assert again["status"] == "done" and Decimal(again["cost_cap_usd"]) == 1
    assert [s["provider"] for s in again["steps"] if s["stage"] == "revision"][-1] == "paid"
    assert len(server.bodies) == 12  # none of them from the re-run


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        ({"survey": None}, 422, "only for a run with a founder survey"),
        ({"stage_seat": "nobody"}, 409, "not one of the seats"),
        ({"synth_provider": "paid"}, 409, "cannot also write the final files"),
        ({"seats": [SEATS[0], SEATS[2]]}, 409, "at least two other seats"),
    ],
)
async def test_refused_stage_seats(
    world: World, made, server, body: dict, status: int, message: str
) -> None:
    resp = await post(world, **body)
    assert resp.status_code == status, resp.text
    assert message in str(resp.json()["detail"]) and KEY not in resp.text
