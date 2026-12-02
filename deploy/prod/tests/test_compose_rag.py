"""RAG ("Ask workspace") in the production compose file: off unless a setting names the model
directory, the model mounted read-only into the API only, and the API's memory limit raised in
one place. Runs `docker compose config` only (starts nothing). Skipped without Docker Compose.

    python3 -m unittest discover -s deploy/prod/tests -p 'test_*.py'
"""

import json
import re
import subprocess
import unittest
from pathlib import Path

from test_compose import available, resolve

ROOT = Path(__file__).resolve().parents[3]
PROD = ROOT / "deploy" / "prod"
GIB = 1024**3


@unittest.skipUnless(available(), "Docker Compose is not installed")
class RagInProduction(unittest.TestCase):
    def services(self, **extra: str) -> dict:
        done = resolve(**extra)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["services"]

    def test_it_is_off_by_default(self) -> None:
        api = self.services()["api"]["environment"]
        self.assertEqual(api["RAG_EMBED_DIR"], "")  # empty = no "Ask workspace" button
        self.assertEqual((api["RAG_DAILY_QUESTIONS"], api["RAG_MAX_OUTPUT_TOKENS"]), ("50", "700"))

    def test_one_setting_turns_it_on_and_the_limits_can_be_set(self) -> None:
        api = self.services(
            RAG_EMBED_DIR="/models/rag", RAG_DAILY_QUESTIONS="20", RAG_MAX_OUTPUT_TOKENS="400"
        )["api"]["environment"]
        self.assertEqual(api["RAG_EMBED_DIR"], "/models/rag")
        self.assertEqual((api["RAG_DAILY_QUESTIONS"], api["RAG_MAX_OUTPUT_TOKENS"]), ("20", "400"))

    def test_the_model_directory_is_mounted_read_only_where_the_setting_points(self) -> None:
        (mount,) = [v for v in self.services()["api"]["volumes"] if v["target"] == "/models/rag"]
        self.assertEqual(mount["type"], "bind")
        self.assertTrue(mount["read_only"])
        self.assertEqual(Path(mount["source"]), PROD / "rag-model")  # next to the compose file

    def test_the_host_directory_can_be_chosen(self) -> None:
        volumes = self.services(RAG_MODEL_DIR="/srv/models/bge")["api"]["volumes"]
        (mount,) = [v for v in volumes if v["target"] == "/models/rag"]
        self.assertEqual(mount["source"], "/srv/models/bge")

    def test_nothing_but_the_api_gets_the_settings_or_the_model(self) -> None:
        services = self.services(RAG_EMBED_DIR="/models/rag")
        for name, service in services.items():
            if name == "api":
                continue
            with self.subTest(service=name):
                env = service.get("environment") or {}
                self.assertEqual([k for k in env if k.startswith("RAG_")], [])
                targets = [v["target"] for v in service.get("volumes") or []]
                self.assertNotIn("/models/rag", targets)

    def test_the_api_stays_in_production_with_it_on(self) -> None:
        """Consent (rag_consents) is required because APP_ENV is production, fixed here."""
        api = self.services(RAG_EMBED_DIR="/models/rag", APP_ENV="development")["api"]
        self.assertEqual(api["environment"]["APP_ENV"], "production")
        self.assertEqual(api["environment"]["COUNCIL_FAKE"], "0")

    def test_the_api_limit_is_1g_until_it_is_raised_in_one_place(self) -> None:
        api = self.services()["api"]
        self.assertEqual((api["mem_limit"], api["memswap_limit"]), (str(GIB), str(GIB)))
        raised = self.services(API_MEM_LIMIT="2g")["api"]
        self.assertEqual((raised["mem_limit"], raised["memswap_limit"]), (str(2 * GIB),) * 2)

    def test_with_the_raised_limit_all_limits_still_fit_the_12_gb_vm_with_room_to_spare(
        self,
    ) -> None:
        total = sum(int(s["mem_limit"]) for s in self.services(API_MEM_LIMIT="2g").values())
        self.assertLess(total, 9 * GIB, "the sum of all limits, on a 12 GB machine")


class RagFilesAndDocs(unittest.TestCase):
    """Needs no Docker."""

    def test_the_model_directory_exists_in_the_checkout_but_holds_nothing_committed(self) -> None:
        """The bind mount is there even with RAG off: if the directory were missing, Docker
        would create it as root and the download step, run as the deploy user, could not write."""
        tracked = subprocess.run(
            ["git", "ls-files", "deploy/prod/rag-model"], cwd=ROOT, capture_output=True, text=True
        ).stdout.split()
        self.assertEqual(tracked, ["deploy/prod/rag-model/.gitignore"])
        for name in ("model.onnx", "tokenizer.json", "model.onnx.partial"):
            done = subprocess.run(["git", "check-ignore", "-q", f"deploy/prod/rag-model/{name}"], cwd=ROOT)
            self.assertEqual(done.returncode, 0, f"{name} must be ignored")

    def test_the_env_example_documents_the_settings_and_leaves_them_off(self) -> None:
        text = (PROD / ".env.example").read_text()
        for name in ("RAG_EMBED_DIR", "RAG_MODEL_DIR", "API_MEM_LIMIT"):
            self.assertIn(name, text)
        live = [ln for ln in text.splitlines() if re.match(r"(RAG_|API_MEM)", ln)]
        self.assertEqual(live, [], "RAG must be off in the example: leave these lines commented")

    def test_the_documented_download_command_names_a_script_that_exists(self) -> None:
        guide = (ROOT / "docs" / "DEPLOY.md").read_text()
        self.assertIn("python3 scripts/rag/fetch_embedding_model.py deploy/prod/rag-model", guide)
        self.assertTrue((ROOT / "scripts" / "rag" / "fetch_embedding_model.py").is_file())

    def test_the_guide_gives_the_measured_memory_figures(self) -> None:
        guide = (ROOT / "docs" / "DEPLOY.md").read_text()
        section = guide[guide.index("## Ask workspace") :]
        for part in ("API_MEM_LIMIT=2g", "245 MB", "960 MB", "one batch at a time", "RAG_EMBED_DIR=/models/rag"):
            self.assertIn(part, section)


if __name__ == "__main__":
    unittest.main()
