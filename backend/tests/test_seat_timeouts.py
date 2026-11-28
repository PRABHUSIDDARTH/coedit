"""Per-seat call timeouts, and the record of timeouts and retries. Nothing leaves the test."""

import asyncio
import json
from collections.abc import Iterator
from decimal import Decimal

import httpx
import openai
import pytest

from app.council import netguard, pipeline, prompts
from app.council.adapters import get_adapter_factory
from app.council.adapters.base import Completion, ProviderTimeout
from app.council.adapters.fake import FakeAdapter
from app.council.adapters.openai import OpenAIAdapter
from app.council.adapters.openai_compat import OpenAICompatAdapter
from app.council.prices import Price
from app.council.seats import SeatConfig
from app.main import app
from app.models import Provider, Stage
from app.routers.council import get_seat_factory
from tests.conftest import World
from tests.test_council import BRIEF, finished

LOCAL = "http://127.0.0.1:11434/v1"


def config(url: str = "https://api.example.com/v1", timeout: int | None = None) -> SeatConfig:
    return SeatConfig("s", url, "m", Decimal(0), Decimal(0), 100_000, None, timeout)


def adapter(seat: SeatConfig, local_server: bool = False) -> OpenAICompatAdapter:
    return OpenAICompatAdapter(seat, allow_local=True, local_server=local_server)


@pytest.mark.parametrize(
    ("url", "local_server", "expected"),
    [
        ("https://api.groq.com/openai/v1", False, 110),
        ("https://8.8.8.8/v1", False, 110),
        ("http://127.0.0.1:11434/v1", False, 300),
        ("http://localhost:11434/v1", False, 300),
        ("http://host.docker.internal:8009/v1", False, 300),
        ("http://192.168.1.20:8000/v1", False, 300),
        ("http://[::1]:8000/v1", False, 300),
        ("http://gpu-box:8000/v1", True, 300),  # the DOCLM_URL server, whatever its name
        ("http://gpu-box:8000/v1", False, 110),  # another name is not recognised as local
    ],
)
def test_the_default_depends_on_whether_the_seat_is_local(
    url: str, local_server: bool, expected: int
) -> None:
    made = adapter(config(url), local_server)
    assert made.timeout_seconds == expected
    assert made._client.timeout == expected


def test_a_seat_may_set_its_own_timeout() -> None:
    for url in (LOCAL, "https://api.example.com/v1"):
        made = adapter(config(url, 45))
        assert made.timeout_seconds == 45 and made._client.timeout == 45


def test_native_providers_keep_110_seconds() -> None:
    made = OpenAIAdapter("sk-not-a-key", "gpt-x")  # fake-secret-ok
    assert pipeline.seat_timeout(made) == 110 and made._client.timeout == 110


def test_the_library_still_retries_once() -> None:
    assert adapter(config())._client.max_retries == 1


async def test_a_library_timeout_is_reported_as_a_timeout(monkeypatch) -> None:
    made = adapter(config(timeout=45))

    async def slow(**_: object) -> None:
        raise openai.APITimeoutError(request=httpx.Request("POST", "https://x"))

    monkeypatch.setattr(made._client.chat.completions, "create", slow)
    with pytest.raises(ProviderTimeout):
        await made.complete("s", "u", 10)


class Slow(FakeAdapter):
    """Sleeps on the stages named in `slow`."""

    def __init__(self, name: str, timeout: float = 0.2) -> None:
        super().__init__(name)
        self.timeout_seconds = timeout
        self.slow: set[str] = set()

    async def complete(self, system, user, max_tokens, sampling=None) -> Completion:
        if prompts.stage_of(system) in self.slow:
            await asyncio.sleep(5)
        return await super().complete(system, user, max_tokens, sampling)


async def test_the_deadline_is_the_seats_timeout_plus_the_old_margin(monkeypatch) -> None:
    assert pipeline.TIMEOUT_MARGIN_SECONDS == 10  # 110 -> 120, as before
    assert pipeline.DEFAULT_SEAT_TIMEOUT_SECONDS == 110
    seen: list[float] = []
    real = asyncio.wait_for

    async def spy(awaitable, timeout):
        seen.append(timeout)
        return await real(awaitable, timeout)

    monkeypatch.setattr(pipeline.asyncio, "wait_for", spy)
    for timeout in (300, 45):
        call = pipeline.Call("a", Slow("a", timeout), Stage.draft, prompts.DRAFT_SYSTEM, "u")
        await pipeline._invoke(call)
    assert seen == [310, 55]


@pytest.fixture
def slow() -> Iterator[dict[Provider, Slow]]:
    made = {p: Slow(p.value) for p in Provider}
    app.dependency_overrides[get_adapter_factory] = lambda: lambda keys: dict(made)
    yield made
    app.dependency_overrides.pop(get_adapter_factory, None)


async def start(world: World, **body: object) -> httpx.Response:
    request = {
        "brief": BRIEF,
        "output_folder_id": world.folder_id,
        "synth_provider": "anthropic",
        "token_cap": 200_000,
        "cost_cap_usd": "5",
        **body,
    }
    return await world.owner.post(
        f"/api/workspaces/{world.workspace_id}/council/runs", json=request
    )


async def test_a_timeout_is_recorded_on_the_run(world: World, slow, monkeypatch) -> None:
    monkeypatch.setattr(pipeline, "TIMEOUT_MARGIN_SECONDS", 0.1)
    slow[Provider.openai].slow = {"draft"}
    run = await finished(world, (await start(world)).json()["id"])
    assert run["status"] == "done"
    assert (run["timeouts"], run["retries"]) == (1, 0)
    (late,) = [s for s in run["steps"] if s["error"]]
    assert late["error"] == "timed out after 0.2 s" and late["timeout_seconds"] == 0
    assert "draft by openai: timed out after 0.2 s" in run["report"]
    assert {s["retry_of"] for s in run["steps"]} == {None}


async def test_each_step_records_the_timeout_its_seat_had(world: World, slow) -> None:
    slow[Provider.openai].timeout_seconds = 300
    slow[Provider.google].timeout_seconds = 45
    slow[Provider.anthropic].timeout_seconds = 110
    run = await finished(world, (await start(world)).json()["id"])
    used = {s["provider"]: s["timeout_seconds"] for s in run["steps"]}
    assert used == {"openai": 300, "google": 45, "anthropic": 110}
    assert (run["timeouts"], run["retries"]) == (0, 0)


@pytest.fixture
def custom(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[SeatConfig]]:
    configs: list[SeatConfig] = []

    def make(seat: SeatConfig) -> FakeAdapter:
        configs.append(seat)
        made = FakeAdapter(seat.seat_id, seat.model)
        made.price = Price(seat.price_in, seat.price_out)  # type: ignore[attr-defined]
        made.token_cap = seat.token_cap  # type: ignore[attr-defined]
        return made

    async def public(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    monkeypatch.setattr(netguard, "system_resolver", public)
    app.dependency_overrides[get_adapter_factory] = lambda: lambda keys: {}
    app.dependency_overrides[get_seat_factory] = lambda: make
    yield configs
    app.dependency_overrides.pop(get_adapter_factory, None)
    app.dependency_overrides.pop(get_seat_factory, None)


def seat(seat_id: str, **more: object) -> dict:
    return {"id": seat_id, "preset": "groq", "model": "m", "price_in": "0", "price_out": "0",
            "token_cap": 100_000, "api_key": "k-" + seat_id, **more}  # fmt: skip


async def test_the_seat_timeout_reaches_the_seat(world: World, custom) -> None:
    seats = [seat("one", timeout_seconds=240), seat("two")]
    resp = await start(world, seats=seats, synth_provider="one")
    assert resp.status_code == 202, resp.text
    await finished(world, resp.json()["id"])
    assert {c.seat_id: c.timeout_seconds for c in custom} == {"one": 240, "two": None}


@pytest.mark.parametrize("bad", [0, 9, 901, "soon"])
async def test_a_timeout_out_of_range_is_refused(world: World, custom, bad: object) -> None:
    resp = await start(
        world, seats=[seat("one", timeout_seconds=bad), seat("two")], synth_provider="one"
    )
    assert resp.status_code == 422 and "k-one" not in resp.text


class Flaky(httpx.AsyncBaseTransport):
    """The first request fails with a server error, which the library retries by itself."""

    def __init__(self) -> None:
        self.requests = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        if self.requests == 1:
            return httpx.Response(500, headers={"retry-after-ms": "1"}, json={})
        return httpx.Response(
            200,
            json={
                "id": "1", "object": "chat.completion", "created": 0, "model": "m",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )  # fmt: skip


async def test_the_librarys_own_retry_is_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    async def public(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    made = OpenAICompatAdapter(
        config("https://api.example.com/v1"), allow_local=True, resolver=public
    )
    flaky = Flaky()
    made._client._client._transport._inner = flaky
    call = pipeline.Call("s", made, Stage.draft, "sys", "user")
    result = await pipeline._invoke(call)
    assert isinstance(result, Completion), result
    assert flaky.requests == 2 and call.record["sdk_retries"] == 1
    assert json.dumps(call.record)  # plain values only
