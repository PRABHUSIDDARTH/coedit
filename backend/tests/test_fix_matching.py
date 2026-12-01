"""How a suggestion's original text is found, and the one log line per Fix request."""

import json
import logging
import re
from pathlib import Path

import httpx
import pytest

from app.config import get_settings
from app.council import fix
from app.council.adapters import get_adapter_factory
from app.main import app
from app.models import Provider
from app.routers.fix import get_doclm_transport
from tests.conftest import World
from tests.test_fix import TEXT, DocLM, Other, ask, change, edits, ok

FIXTURES = Path(__file__).parent / "fixtures"
CASES = json.loads((FIXTURES / "match_cases.json").read_text())["cases"]
SENTENCES = json.loads((FIXTURES / "fix_sentences.json").read_text())["cases"]


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(get_settings(), "doclm_url", "http://doclm.test:8009")
    monkeypatch.setattr(get_settings(), "doclm_fallback", "none")
    monkeypatch.setattr(get_settings(), "council_fake", False)
    mock = DocLM()
    app.dependency_overrides[get_doclm_transport] = lambda: httpx.MockTransport(mock.handle)
    yield mock
    app.dependency_overrides.pop(get_doclm_transport, None)


@pytest.fixture
def other():
    provider = Other()
    app.dependency_overrides[get_adapter_factory] = lambda: lambda keys: {Provider.openai: provider}
    yield provider
    app.dependency_overrides.pop(get_adapter_factory, None)


def utf16(text: str, start: int) -> int:
    return len(text[:start].encode("utf-16-le")) // 2


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_whole_word_matches_agree_with_the_shared_cases(case: dict) -> None:
    found = fix.word_matches(case["text"], case["part"])
    assert [utf16(case["text"], s) for s in found] == case["starts"]


def placed(text: str, original: str, replacement: str, location: str = "x", sent: str = "") -> dict:
    changes = [{"original": original, "replacement": replacement, "reason": "r",
                "location": location}]  # fmt: skip
    (got,) = fix.place(text, sent or text, changes)
    return got


def apply(text: str, got: dict) -> str:
    start, end = got["position"]["start"], got["position"]["end"]
    return text[:start] + got["replacement"] + text[end:]


def test_are_is_placed_on_the_word_and_not_inside_spare() -> None:
    text = "Each of the spare chairs are stacked by the door."
    got = placed(text, "are", "is")
    assert got["status"] == "ok"
    assert apply(text, got) == "Each of the spare chairs is stacked by the door."


def test_a_substring_hit_never_counts() -> None:
    got = placed("The spare key.", "are", "is")
    assert got["status"] == "ambiguous" and got["position"] is None  # cannot be placed


TWICE = "Teh gate is open. The list are long. Please close teh gate. We saw teh end."


def test_duplicate_phrases_stay_ambiguous_without_a_usable_hint() -> None:
    for hint in ("paragraph 1", "s2", "", "sentence", "sentence 9", "sentence 1"):
        assert placed(TWICE, "teh", "the", hint)["status"] == "ambiguous", hint


@pytest.mark.parametrize(("hint", "occurrence"), [("sentence 3", 0), ("Sentence 4 ", 1)])
def test_the_sentence_hint_chooses_between_duplicates(hint: str, occurrence: int) -> None:
    starts = fix.word_matches(TWICE, "teh")
    got = placed(TWICE, "teh", "the", hint)
    assert got["status"] == "ok" and got["position"]["start"] == starts[occurrence]


def test_two_in_the_hinted_sentence_stay_ambiguous() -> None:
    assert placed("We saw teh cat and teh dog. Bye.", "teh", "the", "sentence 1")["status"] != "ok"


def test_a_hint_never_overrides_the_only_match() -> None:
    got = placed("One here. We recieve it.", "recieve", "receive", "sentence 1")
    assert got["status"] == "ok" and got["position"]["start"] == 13


def test_sentences_are_numbered_as_in_the_training_data() -> None:
    # a copy of the training counter, quirk included: a break is only counted once the text
    # before the word shows the next sentence's first character, so a word that OPENS a
    # sentence gets the previous number (a quote before it makes the break visible)
    text = 'One. two stays in one? "Three" begins.\nFour! Then five'
    assert [fix.sentence_number(text, text.index(w)) for w in ("two", "Three", "Four", "five")] == [
        1, 2, 2, 4]  # fmt: skip


def test_case_matters_first() -> None:
    got = placed("Teh cat. We saw teh dog.", "teh", "the")
    assert got["status"] == "ok" and got["position"]["start"] == 16


def test_a_single_other_case_match_is_used_with_the_documents_own_spelling() -> None:
    got = placed("Teh cat sat.", "teh", "the")
    assert (got["status"], got["original"], got["replacement"]) == ("ok", "Teh", "The")
    assert apply("Teh cat sat.", got) == "The cat sat."


def test_several_other_case_matches_are_not_guessed_between() -> None:
    assert placed("Teh cat. TEH dog.", "teh", "the")["status"] == "ambiguous"


def test_a_case_only_fallback_that_changes_nothing_is_dropped() -> None:
    changes = [{"original": "the", "replacement": "The", "reason": "r", "location": "x"}]
    assert fix.place("The cat.", "The cat.", changes) == []


def test_every_fixture_sentence_can_be_placed_when_the_model_is_exactly_right() -> None:
    for case in SENTENCES:
        changes = [
            {"original": e["original"], "replacement": e["replacement"], "reason": "r",
             "location": f"sentence {fix.sentence_number(case['text'], e['start'])}"}
            for e in case["expected_changes"]
        ]  # fmt: skip
        got = fix.place(case["text"], case["text"], changes)
        assert [g["status"] for g in got] == ["ok"] * len(changes), case["id"]
        text = case["text"]
        for g in sorted(got, key=lambda g: g["position"]["start"], reverse=True):
            text = apply(text, g)
        assert text == case["expected_text"], case["id"]


async def test_an_empty_list_of_changes_places_nothing(world: World, server: DocLM) -> None:
    server.content = '{"changes": []}'
    assert (await ok(world))["changes"] == []
    assert fix.place("Any text.", "Any text.", []) == []


async def test_the_route_uses_the_models_location_but_does_not_return_it(
    world: World,
    server: DocLM,
) -> None:
    server.content = edits(change("teh", "the") | {"location": "sentence 3"})
    (got,) = (await ok(world, TWICE))["changes"]
    assert got["status"] == "ok" and "location" not in got


# --- one log line per request ----------------------------------------------------------------

LINE = re.compile(
    r"^fix_request user=[0-9a-f]{16} doc=\S+ status=(\d{3}) chars=(\d+) model=(\S+) "
    r"fallback=(yes|no) ms=(\d+) suggestions=(\d+) ambiguous=(\d+) noop_dropped=(\d+) "
    r"consent=(yes|no) left_system=(yes|no)$"
)
SECRET_TEXT = "Zyxquell the aardwolf recieve teh notes with teh pens."


def lines(caplog: pytest.LogCaptureFixture) -> list[re.Match]:
    found = [LINE.match(r.getMessage()) for r in caplog.records if r.name == "coedit.fix"]
    assert all(found), [r.getMessage() for r in caplog.records if r.name == "coedit.fix"]
    return found


async def test_one_line_per_request_with_counts_and_no_text(
    world: World,
    server: DocLM,
    caplog: pytest.LogCaptureFixture,
) -> None:
    server.content = edits(
        change("recieve", "receive"), change("teh", "the"), change("pens", "pens")
    )
    with caplog.at_level(logging.DEBUG):
        await ok(world, SECRET_TEXT)
    (line,) = lines(caplog)
    assert line.group(1, 2, 3, 4) == ("200", str(len(SECRET_TEXT)), "docLM-v2", "no")
    assert line.group(6, 7, 8) == ("2", "1", "1")  # two suggestions, one ambiguous, one no-op
    assert f"doc={world.file_id}" in line.string
    assert world.users["editor"]["id"] not in line.string
    assert world.users["editor"]["email"] not in caplog.text
    for word in ("Zyxquell", "aardwolf", "recieve"):
        assert word not in caplog.text


async def test_refused_and_failed_requests_are_logged_too(
    world: World,
    server: DocLM,
    caplog: pytest.LogCaptureFixture,
) -> None:
    server.error = httpx.ConnectError("refused")
    with caplog.at_level(logging.INFO, logger="coedit.fix"):
        assert (await ask(world, SECRET_TEXT)).status_code == 503
        assert (await ask(world, SECRET_TEXT, who="viewer")).status_code == 403
    down, refused = lines(caplog)
    assert down.group(1, 4) == ("503", "yes")  # the fallback step was reached and refused
    assert down.group(9, 10) == ("no", "no")
    assert refused.group(1, 3, 4, 6) == ("403", "-", "no", "0")
    assert "aardwolf" not in caplog.text


async def test_the_line_says_when_a_fallback_provider_answered(
    world: World, server: DocLM, other: Other, caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    monkeypatch.setattr(get_settings(), "doclm_fallback", "openai")
    await world.editor.put(
        "/api/settings/keys/openai",
        json={"api_key": "sk-not-real-0123456789abcdefghij"},  # fake-secret-ok
    )
    server.error = httpx.ConnectError("refused")
    with caplog.at_level(logging.INFO, logger="coedit.fix"):
        await ok(world, TEXT, allow_fallback=True)
    (line,) = lines(caplog)
    assert line.group(3, 4) == ("third-party-model", "yes")
    assert line.group(9, 10) == ("yes", "yes")  # consent was given and the text left
    assert "sk-not-real" not in caplog.text
