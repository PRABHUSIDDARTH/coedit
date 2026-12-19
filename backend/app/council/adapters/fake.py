"""Deterministic stand-in for a provider: used by every test and by COUNCIL_FAKE=1."""

import hashlib
import json
import re

from app.council import prompts
from app.council.adapters.base import Completion

FAKE_MODEL = "fake-model"

_FAKE_CONTRACTS = json.dumps(
    {
        "endpoints": [
            {
                "method": "GET",
                "path": "/items",
                "summary": "A list of items from the fake provider",
                "request": None,
                "response": "Item",
            }
        ],
        "components": [
            {
                "name": "Item",
                "schema": {
                    "type": "object",
                    "properties": {"id": {"type": "string"}},
                    "required": ["id"],
                },
            }
        ],
    }
)


def _fake_rag(user: str) -> str:
    first = re.search(
        r'<untrusted_source id="S1">\n[^\n]*\n(.*?)\n</untrusted_source>', user, re.DOTALL
    )
    if not first:
        return json.dumps({"found": False})
    quote = first[1][:80]
    return json.dumps(
        {
            "found": True,
            "answer": f"Demo output from the fake provider. First source says: {quote}",
            "citations": [{"source": "S1", "quote": quote}],
        }
    )


def _fake_revision(user: str, name: str, digest: str) -> str:
    cited = re.findall(r'"id": "([A-Z]\d+)"', user)[:1]
    plan = re.search(r'<untrusted_source id="plan">\n(.*?)\n</untrusted_source>', user, re.DOTALL)
    first = next(
        (line.strip() for line in (plan[1] if plan else "").splitlines() if line.strip()), ""
    )
    return json.dumps(
        [
            {
                "op": "insert_after",
                "find": first,
                "text": f"Demo output from the fake provider ({name}, input {digest}).",
                "finding_ids": cited,
                "rationale": "canned text",
            }
        ]
    )


_FAKE_ARCHITECTURE = """# Architecture (fake)

## Overview

Demo output from the fake provider.

## API

- GET /items
"""


def _fake_batch(user: str) -> str:
    """Answers for a batch of survey personas (seat respondents): varied but deterministic."""
    out = []
    for ident in re.findall(r"^id (\d+):", user, re.MULTILINE):
        i = int(ident)
        out.append(
            {
                "id": i,
                "problem_severity": 1 + i % 5,
                "would_use": 1 + (i * 3) % 5,
                "would_pay_band": i % 3,
                "biggest_concern": "volunteers may not open it",
                "must_have": "reminders",
                "dealbreaker": "needing an account for every volunteer",
            }
        )
    return json.dumps(out)


class FakeAdapter:
    accepts_sampling = True

    def __init__(self, name: str, model: str = FAKE_MODEL) -> None:
        self.name = name
        self.model = model
        self.model_key = model  # every default fake is the same "model"
        #: the sampling settings of each call, in the order of `calls`
        self.samplings: list[dict | None] = []
        #: every (system, user) pair received, in order
        self.calls: list[tuple[str, str]] = []
        #: raised instead of answering; limited to `fail_stages` when that is set
        self.error: Exception | None = None
        self.fail_stages: set[str] | None = None
        #: replaces the generated synthesis output
        self.synthesis_text: str | None = None
        #: replaces the generated output of a stage, by stage name
        self.stage_text: dict[str, str] = {}
        #: (input, output) token counts to report instead of chars/4
        self.tokens: tuple[int, int] | None = None

    async def complete(
        self, system: str, user: str, max_tokens: int, sampling: dict | None = None
    ) -> Completion:
        self.calls.append((system, user))
        self.samplings.append(sampling)
        stage = prompts.stage_of(system)
        if self.error is not None and (self.fail_stages is None or stage in self.fail_stages):
            raise self.error
        digest = hashlib.sha256(user.encode()).hexdigest()[:8]
        if stage in self.stage_text:
            text = self.stage_text[stage]
        elif user.startswith("The people:"):
            text = _fake_batch(user)
        elif stage == "rag":
            text = _fake_rag(user)
        elif stage == "revision":
            text = _fake_revision(user, self.name, digest)
        elif stage == "contracts":
            text = _FAKE_CONTRACTS
        elif stage == "architecture":
            text = _FAKE_ARCHITECTURE
        elif stage == "synthesis":
            text = self.synthesis_text or "".join(
                f"=== FILE: {name} ===\n# {name}\n\nDemo output from the fake provider "
                f"({self.name}, input {digest}).\n\n"
                for name in prompts.ALLOWED_FILES
            )
        else:
            text = (
                f"[{self.name}] {stage} of input {digest}: looks reasonable; keep the scope small."
            )
            if stage == "critique":
                names = re.findall(r'<untrusted_source id="draft-([^"]+)"', user)
                text += "\nSCORES: " + json.dumps({n: 7 for n in names})
        tokens_in, tokens_out = self.tokens or (
            (len(system) + len(user)) // 4,
            min(len(text) // 4, max_tokens),
        )
        return Completion(text, tokens_in, tokens_out, self.model)
