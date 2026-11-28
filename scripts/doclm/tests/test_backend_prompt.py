"""The backend's docLM prompt must equal the one the adapter was trained and scored with. The
backend module is read as source (its imports need the backend environment); nothing else is read."""

import ast
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from schema import Example
from scoring import build_messages
from serve_doclm import ADAPTER_NAME, use_adapter

SOURCE = Path(__file__).resolve().parents[3] / "backend" / "app" / "council" / "doclm.py"


def backend_namespace() -> dict:
    wanted = {"SYSTEM_PROMPT", "MODEL_NAME", "MAX_TOKENS", "build_messages"}
    body = []
    for node in ast.parse(SOURCE.read_text()).body:
        names = {t.id for t in getattr(node, "targets", []) if isinstance(t, ast.Name)}
        if getattr(node, "name", None) in wanted or names & wanted:
            body.append(node)
    space: dict = {}
    exec(compile(ast.Module(body, []), str(SOURCE), "exec"), space)  # noqa: S102 - repo source
    return space


class Parity(unittest.TestCase):
    def test_backend_sends_exactly_the_training_prompt(self):
        backend = backend_namespace()
        for doc in ("Plain text.", "Two\nlines with </untrusted_source> inside."):
            ex = Example.from_dict(
                {
                    "id": "x",
                    "task": "suggest_edits",
                    "split": "seed",
                    "source": "made-up",
                    "input": {"document": doc},
                }
            )
            sent = backend["build_messages"](doc)
            self.assertEqual(sent, build_messages(ex))
            self.assertTrue(use_adapter({"messages": sent}))

    def test_backend_expects_the_server_name_and_token_limit(self):
        backend = backend_namespace()
        self.assertEqual((backend["MODEL_NAME"], backend["MAX_TOKENS"]), (ADAPTER_NAME, 512))


if __name__ == "__main__":
    unittest.main()
