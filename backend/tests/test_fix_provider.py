"""POST /api/files/{id}/fix with FIX_BACKEND set to a provider. The provider is a fake."""

# ruff: noqa: F811  (the fixtures imported from test_fix are named again as arguments)

import logging

import httpx
import pytest

from app.config import Settings, get_settings
from app.council import doclm, fix
from app.council.adapters.base import ProviderError
from app.models import Provider
from app.routers.fix import PROVIDER_MAX_TOKENS
from tests.conftest import World
from tests.test_fix import (  # noqa: F401  (server and other are fixtures)
    FAKE_KEY,
    TEXT,
    DocLM,
    Other,
    ask,
    change,
    edits,
    other,
    saved_key,
    server,
)


@pytest.fixture
def provider(server: DocLM, other: Other, monkeypatch: pytest.MonkeyPatch) -> Other:
    """FIX_BACKEND=openai, with a docLM server also configured: it must never be asked."""
    monkeypatch.setattr(get_settings(), "fix_backend", "openai")
    return other


async def noticed(world: World, text: str = TEXT, **extra: object) -> httpx.Response:
    """A request from an editor that showed the user the notice for openai."""
    return await ask(world, text, noticed_provider="openai", **extra)


async def config(world: World) -> dict:
    return (await world.editor.get("/api/council/config")).json()


def test_the_code_default_is_doclm_and_empty_means_the_default() -> None:
    assert Settings.model_fields["fix_backend"].default == "doclm"
    base = {
        "app_secret": "a" * 40,
        "ws_ticket_secret": "b" * 40,
        "key_encryption_key": "c" * 44,
        "database_url": "postgresql+asyncpg://x@localhost/x",
    }
    assert Settings(**base, fix_backend="").fix_backend == "doclm"
    with pytest.raises(ValueError):
        Settings(**base, fix_backend="somewhere-else")


async def test_the_provider_answers_with_the_users_own_key_and_the_reply_says_so(
    world: World, provider: Other, server: DocLM
) -> None:
    await saved_key(world)
    resp = await noticed(world)
    assert resp.status_code == 200, resp.text
    got = resp.json()
    assert (got["backend"], got["model"], got["data_left_system"]) == (
        "openai",
        "third-party-model",
        True,
    )
    assert [c["replacement"] for c in got["changes"]] == ["receive"]
    assert provider.keys_seen == [{Provider.openai: FAKE_KEY}]
    # the same prompt and wrapping as docLM, with room for a provider's thinking tokens
    assert provider.calls == [
        (doclm.SYSTEM_PROMPT, doclm.build_messages(TEXT)[1]["content"], PROVIDER_MAX_TOKENS)
    ]
    assert server.bodies == []


async def test_only_the_part_that_is_checked_is_sent(world: World, provider: Other) -> None:
    await saved_key(world)
    text = "This is sentence number one of many. " * 200 + "Only in the secret tail."
    provider.content = edits()
    assert (await noticed(world, text)).json()["truncated"] is True
    ((_, sent, _),) = provider.calls
    assert "secret tail" not in sent and len(sent) < fix.MAX_CHARS + 100


@pytest.mark.parametrize("extra", [{}, {"noticed_provider": "anthropic"}], ids=["none", "other"])
async def test_nothing_is_sent_unless_the_editor_showed_this_providers_notice(
    world: World, provider: Other, server: DocLM, extra: dict
) -> None:
    """A page loaded before the operator changed the backend must not send text silently."""
    await saved_key(world)
    resp = await ask(world, **extra)
    assert resp.status_code == 409, resp.text
    body = resp.json()
    assert body["code"] == "notice_out_of_date" and "OpenAI" in body["detail"]
    assert "Reload the page" in body["detail"]
    assert (body["data_left_system"], body["backend"]) == (False, None)
    assert provider.calls == [] and provider.keys_seen == [] and server.bodies == []


async def test_without_a_saved_key_nothing_is_sent(world: World, provider: Other) -> None:
    resp = await noticed(world)
    assert resp.status_code == 409, resp.text
    body = resp.json()
    assert body["code"] == "provider_no_key" and "Settings" in body["detail"]
    assert body["data_left_system"] is False and provider.calls == []


async def test_a_demo_seat_is_never_used(
    world: World, provider: Other, monkeypatch: pytest.MonkeyPatch
) -> None:
    await saved_key(world)
    monkeypatch.setattr(get_settings(), "council_fake", True)
    resp = await noticed(world)
    assert resp.json()["code"] == "provider_no_key" and provider.calls == []


async def test_a_provider_error_says_the_text_left_and_repeats_nothing_from_it(
    world: World, provider: Other, server: DocLM, caplog: pytest.LogCaptureFixture
) -> None:
    await saved_key(world)
    provider.error = ProviderError("openai", 401, f"bad key {FAKE_KEY}")
    with caplog.at_level(logging.INFO):
        resp = await noticed(world)
    assert resp.status_code == 503, resp.text
    body = resp.json()
    assert body["code"] == "provider_failed" and "HTTP 401" in body["detail"]
    assert (body["data_left_system"], body["backend"]) == (True, "openai")
    assert FAKE_KEY not in resp.text and FAKE_KEY not in caplog.text
    assert "recieve" not in caplog.text and "left_system=yes" in caplog.text
    assert server.bodies == []  # no second destination


@pytest.mark.parametrize("fence", ["```json\n{}\n```", "```\n{}\n```", "\n```json\n{}\n```\n"])
async def test_a_providers_code_fence_is_removed(world: World, provider: Other, fence: str) -> None:
    await saved_key(world)
    provider.content = fence.replace("{}", edits(change("recieve", "receive")))
    resp = await noticed(world)
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["changes"]) == 1


@pytest.mark.parametrize(
    "content",
    ['Here you go:\n```json\n{"changes": []}\n```', '```json\n{"changes": []}', "no json"],
)
async def test_any_other_wrapping_is_still_refused(
    world: World, provider: Other, content: str
) -> None:
    await saved_key(world)
    provider.content = content
    resp = await noticed(world)
    assert resp.status_code == 502, resp.text
    assert (resp.json()["code"], resp.json()["data_left_system"]) == ("bad_reply", True)


async def test_a_provider_needs_no_doclm_url_and_the_config_names_it(
    world: World, provider: Other, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "doclm_url", "")
    got = await config(world)
    assert (got["fix_available"], got["fix_provider"]) == (True, "openai")
    assert got["survey_available"] is False  # the survey still needs the local server
    await saved_key(world)
    assert (await noticed(world)).status_code == 200


async def test_with_doclm_the_config_names_no_provider(world: World, server) -> None:
    got = await config(world)
    assert (got["fix_available"], got["fix_provider"]) == (True, None)


async def test_off_means_off_even_with_a_doclm_url(
    world: World, server, other: Other, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "fix_backend", "off")
    got = await config(world)
    assert (got["fix_available"], got["fix_provider"]) == (False, None)
    await saved_key(world)
    resp = await noticed(world)
    assert resp.status_code == 409 and "turned off" in resp.json()["detail"]
    assert other.calls == [] and server.bodies == []


async def test_roles_and_limits_come_before_the_key_and_the_provider(
    world: World, provider: Other
) -> None:
    for who, code in (("viewer", 403), ("outsider", 404)):
        resp = await ask(world, who=who, noticed_provider="openai")
        assert resp.status_code == code
    await saved_key(world)
    codes = [(await noticed(world)).status_code for _ in range(fix.RATE_LIMIT + 1)]
    assert codes == [200] * fix.RATE_LIMIT + [429]
    assert len(provider.calls) == fix.RATE_LIMIT
