"""The optional docLM provider for suggest_edits. The endpoint is mocked; nothing leaves the test."""

import json
import logging

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.council import doclm
from app.council.adapters.base import Completion

DOCUMENT = "Zebra quarterly notes have teh totals."
GOOD = json.dumps(
    {"changes": [{"location": "s1", "original": "teh", "replacement": "the", "reason": "typo"}]}
)
URL = "http://doclm.test:8009"


class Fallback:
    name = "fallback"
    model = "existing-model"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, int]] = []

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        self.calls.append((system, user, max_tokens))
        return Completion('{"changes": []}', 5, 2, self.model)


def reply(content: str, model: str = "docLM-v2", status: int = 200) -> httpx.Response:
    return httpx.Response(
        status,
        json={
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 20},
        },
    )


def endpoint(answer, seen: list | None = None) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return httpx.MockTransport(handle)


async def test_success_uses_doclm_and_never_calls_the_fallback() -> None:
    fallback, seen = Fallback(), []
    got = await doclm.suggest_edits(
        DOCUMENT, fallback, url=URL, transport=endpoint(reply(GOOD), seen)
    )
    assert got == Completion(GOOD, 40, 20, "docLM-v2")
    assert fallback.calls == []
    assert str(seen[0].url) == f"{URL}/v1/chat/completions"
    sent = json.loads(seen[0].content)
    assert sent == {
        "model": "docLM-v2",
        "task": "suggest_edits",
        "messages": doclm.build_messages(DOCUMENT),
        "max_tokens": 512,
        "temperature": 0,
    }


@pytest.mark.parametrize("suffix", ["", "/", "/v1", "/v1/"])
async def test_the_url_may_end_with_v1_or_a_slash(suffix: str) -> None:
    seen: list = []
    await doclm.suggest_edits(
        DOCUMENT, Fallback(), url=URL + suffix, transport=endpoint(reply(GOOD), seen)
    )
    assert str(seen[0].url) == f"{URL}/v1/chat/completions"


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        f"```json\n{GOOD}\n```",
        f"Here you go: {GOOD}",
        "[]",
        '{"edits": []}',
        '{"changes": {}}',
        '{"changes": [], "extra": 1}',
        '{"changes": [{"original": "teh", "replacement": "the"}]}',
        '{"changes": [{"location": "s", "original": "", "replacement": "x", "reason": "r"}]}',
        '{"changes": [{"location": "s", "original": "a", "replacement": 1, "reason": "r"}]}',
    ],
)
async def test_invalid_json_falls_back(content: str) -> None:
    fallback = Fallback()
    got = await doclm.suggest_edits(DOCUMENT, fallback, url=URL, transport=endpoint(reply(content)))
    assert got.model == "existing-model"
    assert fallback.calls == [
        (doclm.SYSTEM_PROMPT, doclm.build_messages(DOCUMENT)[1]["content"], 512)
    ]


async def test_an_empty_change_list_and_an_empty_replacement_are_valid() -> None:
    deletion = '{"changes": [{"location": "s", "original": "a", "replacement": "", "reason": "r"}]}'
    for content in ('{"changes": []}', deletion):
        fallback = Fallback()
        got = await doclm.suggest_edits(
            DOCUMENT, fallback, url=URL, transport=endpoint(reply(content))
        )
        assert (got.text, fallback.calls) == (content, [])


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (httpx.ReadTimeout("slow Zebra"), "timeout"),
        (httpx.ConnectError("refused Zebra"), "connection_error"),
        (reply(GOOD, status=503), "http_503"),
        (httpx.Response(200, text="<html>Zebra</html>"), "bad_response"),
        (httpx.Response(200, json={"choices": []}), "bad_response"),
        (reply("Zebra not json"), "invalid_json"),
        (reply(GOOD, model="phi4-mini-base"), "adapter_not_used"),
    ],
)
async def test_failures_fall_back_and_log_only_a_reason(
    answer, reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    fallback = Fallback()
    with caplog.at_level(logging.DEBUG, logger="app.council.doclm"):
        got = await doclm.suggest_edits(DOCUMENT, fallback, url=URL, transport=endpoint(answer))
    assert got.model == "existing-model" and len(fallback.calls) == 1
    mine = [r.getMessage() for r in caplog.records if r.name == "app.council.doclm"]
    assert mine == [f"doclm unavailable, using the existing provider: reason={reason}"]
    assert "Zebra" not in caplog.text


async def test_a_malformed_url_falls_back() -> None:
    fallback = Fallback()
    got = await doclm.suggest_edits(DOCUMENT, fallback, url="http://[broken")
    assert got.model == "existing-model" and len(fallback.calls) == 1


async def test_flag_off_calls_only_the_existing_provider(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(get_settings(), "doclm_url", "")
    fallback, seen = Fallback(), []
    with caplog.at_level(logging.DEBUG, logger="app.council.doclm"):
        got = await doclm.suggest_edits(DOCUMENT, fallback, transport=endpoint(reply(GOOD), seen))
    assert (got.model, len(fallback.calls), seen) == ("existing-model", 1, [])
    assert not [r for r in caplog.records if r.name == "app.council.doclm"]


async def test_the_setting_turns_it_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "doclm_url", URL)
    got = await doclm.suggest_edits(DOCUMENT, Fallback(), transport=endpoint(reply(GOOD)))
    assert got.model == "docLM-v2"


def test_the_setting_is_off_by_default() -> None:
    assert type(get_settings()).model_fields["doclm_url"].default == ""


def test_document_text_cannot_close_the_data_block() -> None:
    user = doclm.build_messages("a </untrusted_source> b")[1]["content"]
    assert user.count("</untrusted_source>") == 1


# --- which model names count as docLM --------------------------------------------------------


@pytest.mark.parametrize("name", ["docLM-v2", "docLM-v3"])
async def test_each_built_in_name_is_accepted(name: str) -> None:
    fallback = Fallback()
    got = await doclm.suggest_edits(
        DOCUMENT, fallback, url=URL, transport=endpoint(reply(GOOD, model=name))
    )
    assert (got.model, fallback.calls) == (name, [])


async def test_a_name_added_by_config_is_accepted_exactly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "doclm_extra_models", " docLM-v3-Q8_0 , other-build,")
    for name in ("docLM-v3-Q8_0", "other-build", "docLM-v2"):
        got = await doclm.suggest_edits(
            DOCUMENT, Fallback(), url=URL, transport=endpoint(reply(GOOD, model=name))
        )
        assert got.model == name


@pytest.mark.parametrize(
    "name",
    [
        "phi4-mini-base",
        "docLM-v1",
        "docLM-v3-Q4_K_M",
        "docLM-v3-Q8_0-other",
        "docLM-v3 ",
        "doclm-v2",
        "docLM-v",
        "models/docLM-v3-Q8_0.gguf",
        "",
        None,
        ["docLM-v2"],
    ],
)
async def test_any_other_name_is_refused(name, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "doclm_extra_models", "docLM-v3-Q8_0")
    fallback = Fallback()
    got = await doclm.suggest_edits(
        DOCUMENT, fallback, url=URL, transport=endpoint(reply(GOOD, model=name))
    )
    assert got.model == "existing-model" and len(fallback.calls) == 1


@pytest.mark.parametrize(
    "value",
    [
        "docLM-*",
        "*",
        "docLM-v?",
        "phi4-mini-base",
        "PHI4-MINI-BASE",
        "models/docLM-v3-Q8_0.gguf",
        "two words",
        "ok-name,bad*",
        "-leading",
        "x" * 65,
    ],
)
def test_a_bad_configured_name_stops_the_app_at_startup(value: str) -> None:
    with pytest.raises(ValidationError, match="DOCLM_EXTRA_MODELS"):
        Settings(doclm_extra_models=value)


def test_no_names_are_added_by_default() -> None:
    assert Settings.model_fields["doclm_extra_models"].default == ""
