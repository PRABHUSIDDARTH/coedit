"""Coedit must not use a NexusCloud without its free-tier guard.

A NexusCloud build without the guard silently ignores BACKEND_LIMITS_FILE, so real buckets
connected to it would have no caps at all. STORAGE_BACKEND=nexuscloud therefore starts only when
(a) a limits file is configured, and (b) NexusCloud answers the guard's operator route,
GET /api/v1/admin/backends. Coedit holds an API key, which that route refuses (it takes an
operator's login token), so the check is made without credentials: a guard build answers 401, a
build without the guard has no such route and answers 404.

Everything here is a stub: requests end in an httpx.MockTransport, names resolve through a fake
resolver, and nothing touches a network or a database.
"""

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings, get_settings
from app.services import nexuscloud, storage
from app.services.nexuscloud import NexusCloudBackend

TOKEN = "nct_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"  # fake-secret-ok
PUBLIC = "93.184.216.34"
BASE = "https://nexus.example"
GUARD_ROUTE = "/api/v1/admin/backends"
LIMITS = "/etc/nexus-limits/limits.toml"


async def public_resolver(host: str, port: int) -> list[str]:
    return [PUBLIC]


class Nexus:
    """A stub NexusCloud. `routes` maps a path to a reply (or to a callable making one); any
    other path is the 404 a build without that route gives."""

    def __init__(self, routes: dict | None = None, *, error: Exception | None = None) -> None:
        self.routes = routes or {}
        self.error = error
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if self.error:
            raise self.error
        reply = self.routes.get(request.url.path)
        if reply is None:
            return httpx.Response(404, json={"detail": "Not Found"})
        return reply(request) if callable(reply) else reply

    def backend(self) -> NexusCloudBackend:
        return NexusCloudBackend(
            BASE, TOKEN, resolver=public_resolver, inner=httpx.MockTransport(self)
        )

    @property
    def guard_calls(self) -> list[httpx.Request]:
        return [r for r in self.seen if r.url.path == GUARD_ROUTE]


# what a guard build answers a caller without an operator's login token
REFUSES_ANONYMOUS = httpx.Response(
    401, json={"error": {"code": "unauthorized", "message": "Authentication required"}}
)


def guard_build() -> Nexus:
    return Nexus({GUARD_ROUTE: REFUSES_ANONYMOUS})


@pytest.fixture
def start(monkeypatch):
    """Run the real app lifespan with STORAGE_BACKEND=nexuscloud against a stub Nexus."""
    from app import main
    from app.council import pipeline

    async def no_db() -> None:
        return None

    monkeypatch.setattr(pipeline, "fail_interrupted_runs", no_db)
    monkeypatch.delitem(storage._instances, "nexuscloud", raising=False)
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_backend", "nexuscloud")
    monkeypatch.setattr(settings, "nexuscloud_base_url", BASE)
    monkeypatch.setattr(settings, "nexuscloud_token", SecretStr(TOKEN))
    monkeypatch.setattr(settings, "nexuscloud_allow_private", False)
    monkeypatch.setattr(settings, "nexuscloud_internal_host", "")

    async def run(nexus: Nexus, limits_file: str = LIMITS) -> None:
        monkeypatch.setattr(settings, "nexuscloud_limits_file", limits_file, raising=False)
        monkeypatch.setitem(storage._instances, "nexuscloud", nexus.backend())
        async with main.lifespan(main.app):
            pass

    yield run
    storage._instances.pop("nexuscloud", None)


# --- settings ----------------------------------------------------------------------------------


def nexus_settings(**extra: object) -> Settings:
    return Settings(
        _env_file=None,
        storage_backend="nexuscloud",
        nexuscloud_base_url=BASE,
        nexuscloud_token=TOKEN,
        **extra,
    )


def test_the_nexuscloud_backend_needs_a_limits_file() -> None:
    for missing in ({}, {"nexuscloud_limits_file": ""}, {"nexuscloud_limits_file": "   "}):
        with pytest.raises(ValidationError, match="NEXUSCLOUD_LIMITS_FILE"):
            nexus_settings(**missing)
    assert nexus_settings(nexuscloud_limits_file=LIMITS).nexuscloud_limits_file == LIMITS


def test_the_local_backend_needs_neither() -> None:
    assert Settings(_env_file=None).storage_backend == "local"


# --- startup: a NexusCloud without the guard ---------------------------------------------------


async def test_startup_refuses_a_nexuscloud_that_has_no_guard_route(start) -> None:
    nexus = Nexus()  # every route, the guard's included, is a 404
    with pytest.raises(nexuscloud.GuardMissing) as refused:
        await start(nexus)
    assert len(nexus.guard_calls) == 1
    # says what to do, and repeats neither the token nor the address
    message = str(refused.value)
    assert "guard" in message and "docs/DEPLOY.md" in message
    assert TOKEN not in message and "nexus.example" not in message


async def test_startup_refuses_without_a_limits_file_and_asks_nothing(start) -> None:
    nexus = guard_build()
    for empty in ("", "   "):
        with pytest.raises(nexuscloud.GuardMissing, match="NEXUSCLOUD_LIMITS_FILE"):
            await start(nexus, limits_file=empty)
    assert nexus.seen == []  # refused before any request: no token went anywhere


async def test_startup_accepts_a_nexuscloud_whose_guard_route_answers(start) -> None:
    nexus = guard_build()
    await start(nexus)
    [probe] = nexus.guard_calls
    assert probe.method == "GET"
    # Coedit's API key has no business on an operator route, and the route answers without it
    assert "authorization" not in probe.headers
    assert TOKEN not in str(probe.url) and TOKEN.encode() not in probe.content


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(404, json={"detail": "Not Found"}),
        httpx.Response(405, json={"detail": "Method Not Allowed"}),
        httpx.Response(500, json={"detail": "boom"}),
        httpx.Response(502, text="<html>bad gateway</html>"),
        httpx.Response(401, text="Unauthorized"),  # not JSON: not NexusCloud
        httpx.Response(401, json=["not", "an", "object"]),
        httpx.Response(302, headers={"Location": "https://elsewhere.example/"}),
        httpx.Response(200, text="<html>a web page</html>"),
        httpx.Response(200, json={"guard_enabled": False, "unlisted_providers": None}),
        httpx.Response(200, json={"guard_enabled": True, "unlisted_providers": "allow"}),
        httpx.Response(200, json={}),
    ],
    ids=lambda r: f"{r.status_code}-{r.headers.get('content-type', 'none')[:16]}-{len(r.content)}",
)
async def test_startup_refuses_any_other_answer(start, reply: httpx.Response) -> None:
    nexus = Nexus({GUARD_ROUTE: reply})
    with pytest.raises(nexuscloud.GuardMissing):
        await start(nexus)
    assert [r.url.path for r in nexus.seen] == [GUARD_ROUTE]  # a redirect is not followed


@pytest.mark.parametrize("status", [401, 403])
async def test_startup_accepts_a_route_that_refuses_an_anonymous_caller(start, status: int) -> None:
    await start(Nexus({GUARD_ROUTE: httpx.Response(status, json={"detail": "refused"})}))


async def test_startup_accepts_a_guard_report_that_says_the_guard_is_on(start) -> None:
    on = {"guard_enabled": True, "unlisted_providers": "refuse", "configured": []}
    await start(Nexus({GUARD_ROUTE: httpx.Response(200, json=on)}))


async def test_startup_refuses_when_nexuscloud_cannot_be_reached(start) -> None:
    for failure in (httpx.ConnectError("refused"), httpx.ReadTimeout("slow")):
        with pytest.raises(nexuscloud.GuardMissing) as refused:
            await start(Nexus(error=failure))
        assert "refused" not in str(refused.value) and "slow" not in str(refused.value)


async def test_the_local_backend_asks_nothing(monkeypatch) -> None:
    from app import main
    from app.council import pipeline

    async def no_db() -> None:
        return None

    monkeypatch.setattr(pipeline, "fail_interrupted_runs", no_db)
    monkeypatch.setattr(get_settings(), "storage_backend", "local")
    nexus = Nexus()
    monkeypatch.setitem(storage._instances, "nexuscloud", nexus.backend())
    async with main.lifespan(main.app):
        pass
    assert nexus.seen == []
