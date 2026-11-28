"""Deterministic stand-in for a provider: used by every test and by COUNCIL_FAKE=1."""

import hashlib
import json
import re

from app.council import prompts
from app.council.adapters.base import Completion

FAKE_MODEL = "fake-model"

_FAKE_CONTRACTS = """=== FILE: openapi.yaml ===
openapi: 3.0.3
info:
  title: Demo API from the fake provider
  version: "0.1"
paths:
  /items:
    get:
      responses:
        "200":
          description: A list of items
=== FILE: schemas/item.schema.json ===
{"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}
"""


def _fake_revision(user: str, name: str, digest: str) -> str:
    cited = re.findall(r'"id": "([A-Z]\d+)"', user)[:2]
    changes = [
        {"change": f"Demo change for finding {i}", "why": "canned text", "findings": [i]}
        for i in cited
    ]
    return (
        f"=== FILE: revised_plan.md ===\n## Revised plan (fake)\nDemo output from the fake "
        f"provider ({name}, input {digest}).\n=== FILE: changes.json ===\n{json.dumps(changes)}\n"
    )


class FakeAdapter:
    def __init__(self, name: str, model: str = FAKE_MODEL) -> None:
        self.name = name
        self.model = model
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

    async def complete(self, system: str, user: str, max_tokens: int) -> Completion:
        self.calls.append((system, user))
        stage = prompts.stage_of(system)
        if self.error is not None and (self.fail_stages is None or stage in self.fail_stages):
            raise self.error
        digest = hashlib.sha256(user.encode()).hexdigest()[:8]
        if stage in self.stage_text:
            text = self.stage_text[stage]
        elif stage == "revision":
            text = _fake_revision(user, self.name, digest)
        elif stage == "contracts":
            text = _FAKE_CONTRACTS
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
