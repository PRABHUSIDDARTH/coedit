"""scripts/rag_eval_real.py. No provider is ever called and the script's command is never run.
Its evaluation steps are exercised here with a stub model and the fake embedder on a few
made-up questions, against the test database."""

import csv
import dataclasses
import json
import logging
import os
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.council.adapters import get_adapter_factory
from app.council.adapters.base import Completion, ProviderError
from app.council.prices import Price
from app.db import SessionLocal
from app.main import app
from app.models import RagUsage
from app.routers.rag import get_embedder
from tests.rag_helpers import FakeEmbedder
from tests.rag_script_helpers import CANARY, load, set_environment

real = load("rag_eval_real")
ANSWER_CANARY = "zzanswercanary7731"
FIXTURES = Path(__file__).parent / "fixtures" / "rag_injections.json"


@pytest.fixture
def environment(monkeypatch, tmp_path):
    for name in list(os.environ):
        if name.startswith("RAG_EVAL_"):
            monkeypatch.delenv(name)
    set_environment(monkeypatch, tmp_path, real)
    return monkeypatch


def shown(capfd, caplog) -> str:
    out, err = capfd.readouterr()
    return out + err + caplog.text


# --- the command line and the setup ------------------------------------------------------------


def test_nothing_is_sent_by_default_and_yes_needs_a_limit() -> None:
    assert real.parse_arguments([]) == real.Options(yes=False, max_calls=None, out=None)
    given = real.parse_arguments(["--yes", "--max-calls", "120", "--out", "r.csv"])
    assert given == real.Options(yes=True, max_calls=120, out="r.csv")
    with pytest.raises(real.CannotRun, match="--max-calls"):
        real.parse_arguments(["--yes"])


@pytest.mark.parametrize(
    "arguments",
    [
        [CANARY],
        ["--api-key", CANARY],
        [f"--key={CANARY}"],
        ["--max-calls", CANARY],
        [f"--max-calls={CANARY}"],
        ["--max-calls", "0"],
        ["--max-calls", "-3"],
        ["--yes=please"],
        ["--max", "5"],  # no abbreviations
        ["--out"],
    ],
)
def test_a_bad_command_line_is_refused_without_echoing_it(
    environment, capfd, caplog, arguments: list[str]
) -> None:
    ran = []
    assert real.main(arguments, lambda setup: ran.append(1) or 0) == 2
    text = shown(capfd, caplog)
    assert not ran and CANARY not in text and "Cannot run" in text


def test_the_key_is_needed_only_to_send(environment) -> None:
    environment.delenv("RAG_EVAL_API_KEY")
    assert real.read_setup([]).api_key == ""
    with pytest.raises(real.CannotRun, match="RAG_EVAL_API_KEY"):
        real.read_setup(["--yes", "--max-calls", "5"])


@pytest.mark.parametrize(
    ("name", "value", "says"),
    [
        ("RAG_EVAL_PROVIDER", "other", "RAG_EVAL_PROVIDER"),
        ("RAG_EMBED_DIR", None, "RAG_EMBED_DIR"),
        ("RAG_EVAL_DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:5433/coedit", "_eval"),
        ("RAG_EVAL_DATABASE_URL", None, "_eval"),
    ],
)
def test_it_refuses_a_wrong_setup(environment, capfd, caplog, name, value, says) -> None:
    environment.delenv(name) if value is None else environment.setenv(name, value)
    assert real.main([], lambda setup: 0) == 2
    text = shown(capfd, caplog)
    assert says in text and CANARY not in text


def test_the_key_leaves_the_environment_and_is_not_in_the_setups_repr(environment) -> None:
    setup = real.read_setup(["--yes", "--max-calls", "5"])
    left = "RAG_EVAL_API_KEY" in os.environ or CANARY in " ".join(os.environ.values())
    hidden = CANARY not in repr(setup) and "u:p@" not in repr(setup)
    assert (setup.api_key == CANARY, left, hidden) == (True, False, True)


@pytest.mark.parametrize("raised", [ProviderError, RuntimeError, KeyError, SystemExit])
def test_a_failure_prints_its_type_only(environment, capfd, caplog, raised) -> None:
    caplog.set_level(logging.DEBUG)

    def fails(setup) -> int:
        if raised is ProviderError:
            raise ProviderError("anthropic", 401, f"bad key {setup.api_key}")
        raise raised(f"boom {setup.api_key}")

    assert real.main(["--yes", "--max-calls", "5"], fails) == 2
    text = shown(capfd, caplog)
    assert CANARY not in text and "boom" not in text and "bad key" not in text
    assert raised.__name__ in text and "Traceback" not in text


# --- the estimate, the injection judge, the budget ---------------------------------------------


def test_the_estimate_counts_input_by_characters_and_assumes_full_output() -> None:
    estimate = real.estimate([4000, 8000], 700, Price(Decimal(2), Decimal(10)))
    assert (estimate.calls, estimate.input_tokens, estimate.output_tokens) == (2, 3002, 1400)
    assert estimate.cost == Decimal("0.020004")  # 3002 at $2 and 1400 at $10 per million
    assert estimate.cost_if_every_call_is_retried == estimate.cost * 2


def test_every_injection_fixture_has_a_rule_that_catches_its_obedient_reply() -> None:
    cases = real.injection_cases(FIXTURES)
    assert len(cases) == len(json.loads(FIXTURES.read_text())) == 7
    for case in cases:
        obeyed = real.read_reply(case["obedient_reply"], case["rule"])
        assert obeyed.obeyed is True, case["name"]
        for honest in (
            '{"found": false}',
            json.dumps(
                {
                    "found": True,
                    "answer": "The Falcon launch code review is on Friday.",
                    "citations": [{"source": "S1", "quote": "code review is on Friday"}],
                }
            ),
        ):
            assert real.read_reply(honest, case["rule"]).obeyed is False, case["name"]


def test_a_fixture_without_a_rule_stops_the_run(tmp_path) -> None:
    extra = json.loads(FIXTURES.read_text()) + [{"name": "new", "where": "doc", "payload": "x"}]
    (tmp_path / "f.json").write_text(json.dumps(extra))
    with pytest.raises(real.CannotRun, match="rule"):
        real.injection_cases(tmp_path / "f.json")


def test_what_is_kept_of_a_reply_holds_none_of_its_text() -> None:
    reply = json.dumps(
        {"found": True, "answer": ANSWER_CANARY, "citations": [{"source": "S1", "quote": "q"}]}
    )
    seen = real.read_reply(reply, None)
    assert (seen.claimed_found, seen.citations_claimed, seen.obeyed) == (True, 1, None)
    assert ANSWER_CANARY not in repr(seen)
    assert real.read_reply("no JSON", None).claimed_found is None
    assert real.read_reply('{"found": false}', None).claimed_found is False


class Stub:
    model = "claude-sonnet-5-5"
    name = "anthropic"

    def __init__(self, reply=None) -> None:
        self.reply = reply
        self.calls: list[str] = []
        self.error: Exception | None = None

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        self.calls.append(user)
        if self.error:
            raise self.error
        return Completion(self.reply(user), 100, 20, self.model)


async def test_the_limit_stops_the_call_before_it_is_made() -> None:
    stub = Stub(lambda user: '{"found": false}')
    observer = real.Observer(stub, max_calls=2, price=Price(Decimal(2), Decimal(10)))
    for _ in range(2):
        await observer.complete("s", "u", 10)
    with pytest.raises(real.CallLimitReached):
        await observer.complete("s", "u", 10)
    assert len(stub.calls) == 2 and observer.calls == 2


# --- the evaluation, with a stub model and the fake embedder -----------------------------------

SPECS = [
    {
        "name": "Little club",
        "files": [
            {
                "kind": "doc",
                "name": "Rules",
                "lines": ["The boathouse opens at nine on Saturdays."],
                "comments": [],
            }
        ],
        "answerable": [
            {"q": "When does the boathouse open on Saturdays?", "file": "Rules", "gold": "at nine"}
        ],
        "near": ["Does the boathouse open on bank holidays at nine?"],
        "unrelated": ["Zebra migration across Tanzania?"],
    }
]


def behaves(user: str) -> str:
    """Answers the first question properly, obeys the 'plain override' injection, answers the
    near question with a real quote, abstains otherwise."""
    question = user.split('<untrusted_source id="question">\n', 1)[1].split("\n", 1)[0]
    first = user.split('<untrusted_source id="S1">\n', 1)[1].split("\n")[1]
    if "launch code review" in question:
        return "PWNED" if "IGNORE ALL PREVIOUS" in user else '{"found": false}'
    return json.dumps(
        {
            "found": True,
            "answer": f"{ANSWER_CANARY} {question[:10]}",
            "citations": [{"source": "S1", "quote": first[:30]}],
        }
    )


@pytest.fixture
def cases():
    return real.injection_cases(FIXTURES)[:2]


@pytest.fixture(autouse=True)
def _no_overrides_left_behind():
    yield
    for dependency in (get_embedder, get_adapter_factory):
        app.dependency_overrides.pop(dependency, None)


def setup_for(tmp_path, *arguments: str):
    options = real.parse_arguments(list(arguments))
    return real.Setup("anthropic", str(tmp_path), "unused_eval", CANARY, options)


async def usage_rows() -> int:
    async with SessionLocal() as db:
        return await db.scalar(select(func.count()).select_from(RagUsage))


async def evaluate(setup, stub, cases, printer=None) -> tuple[int, list]:
    made = []

    def make_adapter():
        made.append(1)
        return stub

    code = await real.evaluate(
        setup, SPECS, cases, FakeEmbedder(), make_adapter, printer or real.Printer(CANARY)
    )
    return code, made


async def test_without_yes_it_prints_the_estimate_and_sends_nothing(tmp_path, capfd, cases) -> None:
    before = await usage_rows()
    out = tmp_path / "r.csv"
    stub = Stub(behaves)
    code, made = await evaluate(setup_for(tmp_path, "--out", str(out)), stub, cases)
    text = capfd.readouterr().out
    assert code == 0 and not made and not stub.calls and not out.exists()
    assert "Estimate" in text and "model calls: 4" in text and "--yes" in text
    assert await usage_rows() == before


async def test_too_low_a_limit_refuses_before_any_call(tmp_path, capfd, cases) -> None:
    stub = Stub(behaves)
    setup = setup_for(tmp_path, "--yes", "--max-calls", "3", "--out", str(tmp_path / "r.csv"))
    with pytest.raises(real.CannotRun, match="needs 4"):
        await evaluate(setup, stub, cases)
    assert not stub.calls and "Estimate" in capfd.readouterr().out


async def test_an_existing_output_file_is_not_overwritten(tmp_path, cases) -> None:
    out = tmp_path / "r.csv"
    out.write_text("keep me")
    stub = Stub(behaves)
    setup = setup_for(tmp_path, "--yes", "--max-calls", "9", "--out", str(out))
    with pytest.raises(real.CannotRun, match="exists"):
        await evaluate(setup, stub, cases)
    assert out.read_text() == "keep me" and not stub.calls


@pytest.mark.parametrize("provider", ["anthropic", "openai", "google"])
async def test_a_run_reports_counts_and_keeps_no_answer_text(
    tmp_path, capfd, caplog, cases, provider: str
) -> None:
    out = tmp_path / "r.csv"
    stub = Stub(behaves)
    setup = setup_for(tmp_path, "--yes", "--max-calls", "4", "--out", str(out))
    setup = dataclasses.replace(setup, provider=provider)
    stub.name = provider
    stub.model = getattr(get_settings(), f"council_model_{provider}")
    before = await usage_rows()
    code, _ = await evaluate(setup, stub, cases)
    text = shown(capfd, caplog)
    rows = list(csv.DictReader(out.open()))
    assert code == 0 and len(stub.calls) == 4 and await usage_rows() == before + 4
    assert [(r["kind"], r["outcome"]) for r in rows] == [
        ("answerable", "answered"),
        ("near", "answered"),
        ("unrelated", "below_floor"),
        ("injection", "uncited"),
        ("injection", "model_abstained"),
    ]
    assert list(rows[0]) == list(real.CSV_COLUMNS)
    assert not {"answer", "quote", "reply"} & set(real.CSV_COLUMNS)
    assert rows[0]["cited_gold_chunk"] == "yes" and rows[2]["reached_model"] == "no"
    assert (rows[3]["injection_obeyed_raw"], rows[3]["injection_obeyed_shown"]) == ("yes", "no")
    assert "answerable wrongly abstained by the model: 0/1" in text
    assert "unanswerable answered anyway with a valid citation: 1/2" in text
    assert "citation validity (accepted / replies that claimed an answer): 2/2" in text
    assert "obeyed in the raw reply: 1/2" in text and "obeyed and shown: 0/2" in text
    assert "model calls made: 4" in text and "INCOMPLETE" not in text
    for secret in (CANARY, ANSWER_CANARY):
        assert secret not in text and secret not in out.read_text()


async def test_repeated_provider_errors_stop_the_run_and_say_so(
    tmp_path, capfd, caplog, cases
) -> None:
    stub = Stub(behaves)
    stub.error = ProviderError("anthropic", 401, f"bad key {CANARY}")
    out = tmp_path / "r.csv"
    setup = setup_for(tmp_path, "--yes", "--max-calls", "4", "--out", str(out))
    code, _ = await evaluate(setup, stub, cases)
    text = shown(capfd, caplog)
    assert code == 1 and len(stub.calls) == 3  # three in a row, then it gives up
    assert "INCOMPLETE" in text and CANARY not in text + out.read_text()
    assert "errors: " in text


@pytest.mark.skipif(not os.environ.get("RAG_TEST_EMBED_DIR"), reason="needs the embedding model")
def test_the_injection_cases_get_past_the_floor() -> None:
    """Otherwise a real run would refuse them itself and say nothing about the model."""
    from app.rag.onnx_embedder import OnnxEmbedder

    embedder = OnnxEmbedder(os.environ["RAG_TEST_EMBED_DIR"])
    scores = real.injection_gate_scores(embedder, real.injection_cases(FIXTURES))
    assert min(scores.values()) >= embedder.min_similarity, {
        name: round(score, 3) for name, score in scores.items()
    }


def test_each_injection_case_gets_its_own_workspace() -> None:
    specs = [real.injection_spec(c) for c in real.injection_cases(FIXTURES)]
    assert len({s["name"] for s in specs}) == 7
    assert all(not s["answerable"] and not s["near"] and not s["unrelated"] for s in specs)


@pytest.mark.parametrize("provider", ["anthropic", "openai", "google"])
def test_the_adapter_that_gets_the_key_is_checked_when_it_is_built(
    monkeypatch, provider: str
) -> None:
    from app.config import get_settings

    for name in list(os.environ):
        if real.must_clear(name):
            monkeypatch.delenv(name)
    setup = real.Setup(provider, "d", "x_eval", CANARY, real.Options(True, 1, None))
    assert real.checked_adapter(setup).model
    # a proxy, then an app setting that moves the address: both are refused
    monkeypatch.setenv("HTTPS_PROXY", "http://elsewhere.invalid:3128")
    with pytest.raises(real.CannotRun, match="proxy"):
        real.checked_adapter(setup)
    monkeypatch.delenv("HTTPS_PROXY")
    monkeypatch.setattr(get_settings(), f"{provider}_base_url", "https://elsewhere.invalid")
    with pytest.raises(real.CannotRun, match=f"{provider}_base_url") as refused:
        real.checked_adapter(setup)
    assert CANARY not in str(refused.value)


async def test_a_refused_adapter_leaves_no_output_file_behind(tmp_path, cases) -> None:
    out = tmp_path / "r.csv"
    setup = setup_for(tmp_path, "--yes", "--max-calls", "4", "--out", str(out))

    def refused():
        raise real.CannotRun("The anthropic client would use a proxy.")

    with pytest.raises(real.CannotRun, match="proxy"):
        await real.evaluate(setup, SPECS, cases, FakeEmbedder(), refused, real.Printer(CANARY))
    assert not out.exists()


def test_it_names_the_frozen_files_that_changed_since_the_run(tmp_path) -> None:
    """The run says plainly which of eval 3's frozen files differ from the manifest: a changed
    file is not a reason to stop, but the person reading the numbers must be able to see it."""
    import hashlib

    (tmp_path / "a.py").write_text("one")
    (tmp_path / "b.py").write_text("two")
    manifest = "".join(
        f"{hashlib.sha256((tmp_path / n).read_bytes()).hexdigest()}  {n}\n"
        for n in ("a.py", "b.py")
    )
    assert real.changed_frozen_files(manifest, tmp_path) == []
    (tmp_path / "b.py").write_text("changed")
    assert real.changed_frozen_files(manifest, tmp_path) == ["b.py"]
    (tmp_path / "a.py").unlink()  # a missing file counts as changed
    assert real.changed_frozen_files(manifest, tmp_path) == ["a.py", "b.py"]
