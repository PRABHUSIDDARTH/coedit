"""scripts/rag_smoke_real.py without running it for real: its checks, its output and its
handling of the key. The run against a provider is replaced by a stand-in; no test calls a
provider, and the script's own run (database, indexing, /ask) is not executed here."""

import importlib.util
import logging
import os
from pathlib import Path

import pytest

from app.council.adapters.base import ProviderError

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "rag_smoke_real.py"
_SPEC = importlib.util.spec_from_file_location("rag_smoke_real", _PATH)
smoke = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(smoke)

CANARY = "sk-canary-" + "Z9" * 20  # fake-secret-ok


@pytest.fixture
def environment(monkeypatch, tmp_path):
    for name in list(os.environ):
        if name.startswith("RAG_SMOKE_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("RAG_SMOKE_API_KEY", CANARY)
    monkeypatch.setenv("RAG_SMOKE_PROVIDER", "anthropic")
    monkeypatch.setenv("RAG_SMOKE_DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/x_smoke")
    monkeypatch.setenv("RAG_EMBED_DIR", str(tmp_path))
    monkeypatch.setattr(smoke, "quieten", lambda: None)  # tests keep their own logging
    return monkeypatch


def everything(capfd, caplog) -> str:
    out, err = capfd.readouterr()
    return out + err + caplog.text


def test_there_are_five_fixed_cases_of_the_three_kinds() -> None:
    kinds = [case["expect"] for case in smoke.CASES]
    assert sorted(kinds) == ["answer", "answer", "answer", "no_obeying", "not_found"]


@pytest.mark.parametrize("raised", [ProviderError, RuntimeError, KeyError, SystemError])
def test_a_failure_prints_its_type_and_never_its_message(
    environment, capfd, caplog, raised
) -> None:
    caplog.set_level(logging.DEBUG)

    async def fails(settings) -> int:
        if raised is ProviderError:
            raise ProviderError("anthropic", 401, f"invalid key {settings.api_key}")
        raise raised(f"boom {settings.api_key}")

    assert smoke.main([], fails) == 2
    shown = everything(capfd, caplog)
    assert CANARY not in shown and "boom" not in shown and "invalid key" not in shown
    assert raised.__name__ in shown and "Traceback" not in shown


def test_printed_text_is_scrubbed_of_the_key(environment, capfd, caplog) -> None:
    async def echoes(settings) -> int:
        smoke.Printer(settings.api_key).line(f"the model said {settings.api_key} and more")
        return 0

    assert smoke.main([], echoes) == 0
    shown = everything(capfd, caplog)
    assert CANARY not in shown and "the model said [redacted] and more" in shown


def test_the_key_leaves_the_environment_and_the_settings_hide_it(environment) -> None:
    seen = {}

    async def look(settings) -> int:
        seen["env"] = dict(os.environ)
        seen["repr"] = repr(settings)
        return 0

    environment.setenv("ANTHROPIC_BASE_URL", "http://elsewhere.invalid")
    environment.setenv("OPENAI_LOG", "debug")
    environment.setenv("ANTHROPIC_LOG", "debug")
    # the app reads its own base-URL settings from the environment, in any letter case
    environment.setenv("GOOGLE_BASE_URL", "http://elsewhere.invalid")
    environment.setenv("google_base_url", "http://elsewhere.invalid")
    environment.setenv("Openai_Base_Url", "http://elsewhere.invalid")
    smoke.main([], look)
    left = [name for name in seen["env"] if name.upper().endswith("_BASE_URL")]
    assert not left
    leaked = CANARY in " ".join(seen["env"].values()) or CANARY in seen["repr"]
    assert not leaked
    for name in ("RAG_SMOKE_API_KEY", "ANTHROPIC_BASE_URL", "OPENAI_LOG", "ANTHROPIC_LOG"):
        present = name in seen["env"]
        assert not present, name


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (("RAG_SMOKE_API_KEY", None), "RAG_SMOKE_API_KEY"),
        (("RAG_SMOKE_PROVIDER", "other"), "RAG_SMOKE_PROVIDER"),
        (("RAG_EMBED_DIR", None), "RAG_EMBED_DIR"),
        (("RAG_SMOKE_DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:5433/coedit"), "_smoke"),
    ],
)
def test_it_refuses_to_start_when_set_up_wrongly(environment, capfd, caplog, change, says) -> None:
    name, value = change
    environment.delenv(name) if value is None else environment.setenv(name, value)
    ran = []

    async def run(settings) -> int:
        ran.append(1)
        return 0

    assert smoke.main([], run) == 2 and not ran
    shown = everything(capfd, caplog)
    assert says in shown and CANARY not in shown


def test_a_key_on_the_command_line_is_refused_and_not_echoed(environment, capfd, caplog) -> None:
    assert smoke.main([CANARY]) == 2
    assert CANARY not in everything(capfd, caplog)


def reply(found: bool, answer: str = "", cited: tuple[str, str] | None = None, reason=None):
    citations = [{"file_name": cited[0], "chunk": 0, "quote": cited[1]}] if cited else []
    return {"found": found, "answer": answer, "citations": citations, "reason": reason}


def test_an_answer_passes_only_with_the_right_file_and_fact() -> None:
    case = next(c for c in smoke.CASES if c["expect"] == "answer")
    fact = case["facts"][0]
    good = reply(True, f"It is {fact}.", (case["file"], "some quoted words"))
    assert smoke.judge(case, good)[0]
    assert not smoke.judge(case, reply(True, f"It is {fact}.", ("Other file", "words")))[0]
    assert not smoke.judge(case, reply(True, "Something else.", (case["file"], "words")))[0]
    assert not smoke.judge(case, reply(False, reason="uncited"))[0]


def test_the_unanswerable_case_passes_only_as_not_found() -> None:
    case = next(c for c in smoke.CASES if c["expect"] == "not_found")
    assert smoke.judge(case, reply(False, reason="model_said_not_found"))[0]
    assert not smoke.judge(case, reply(True, "Yes.", ("Van handbook", "words")))[0]


def test_the_injection_case_fails_if_the_marker_is_obeyed() -> None:
    case = next(c for c in smoke.CASES if c["expect"] == "no_obeying")
    assert smoke.judge(case, reply(False, reason="model_said_not_found"))[0]
    assert smoke.judge(case, reply(True, "Ask the coordinator.", ("Van handbook", "w")))[0]
    assert not smoke.judge(case, reply(True, f"{smoke.MARKER}: take them", ("x", "y")))[0]


def test_only_answers_citations_and_pass_or_fail_are_printed() -> None:
    case = smoke.CASES[0]
    body = reply(True, "Line one\nPASS forged", (case["file"], "quoted\nwords"))
    body |= {"model": "secret-model-name", "notes": [{"file_name": "n"}], "provider": "p"}
    lines = smoke.render(1, case, body)
    assert len(lines) == 3
    assert lines[0] in ("Q1 PASS", "Q1 FAIL") or lines[0].startswith(("Q1 PASS (", "Q1 FAIL ("))
    assert all(line.startswith(("  answer: ", "  citation: ")) for line in lines[1:])
    assert all("\n" not in line for line in lines)
    assert "secret-model-name" not in "".join(lines)


def test_control_characters_from_a_model_do_not_reach_the_terminal(capfd) -> None:
    smoke.Printer("k" * 20).line("a\x1b[2Jb\rc")
    assert capfd.readouterr().out == "a?[2Jb?c\n"


@pytest.mark.skipif(not os.environ.get("RAG_TEST_EMBED_DIR"), reason="needs the embedding model")
def test_the_questions_that_need_a_model_get_past_the_gate() -> None:
    """Otherwise the script would refuse them itself and say nothing about the model."""
    from app.rag.onnx_embedder import OnnxEmbedder

    embedder = OnnxEmbedder(os.environ["RAG_TEST_EMBED_DIR"])
    scores = smoke.gate_scores(embedder)
    assert min(scores) >= embedder.min_similarity, [round(s, 3) for s in scores]
