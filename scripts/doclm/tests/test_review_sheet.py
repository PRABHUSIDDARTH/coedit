"""export_review_sheet.py: training files in, review CSV out. Temp files only."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import export_review_sheet as X

COLUMNS = ["id", "task", "document", "model_output_or_gold", "key_facts", "verdict", "note"]
CHANGES = [{"location": "sentence 1", "original": "teh", "replacement": "the", "reason": "r"}]
TRAIN = [
    {
        "id": "s1",
        "task": "summarize",
        "split": "train",
        "input": {"document": 'A "quoted", comma-filled document.', "max_words": 50},
        "reference": {"text": "A summary, with a comma."},
    },
    {
        "id": "e1",
        "task": "suggest_edits",
        "split": "train",
        "input": {"document": "Open teh door."},
        "reference": {"changes": CHANGES},
    },
]
META = [{"id": "e1", "task": "suggest_edits"}, {"id": "s1", "key_facts": ["Maya Ortiz", "240"]}]


def write_lines(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


class ExportTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        write_lines(self.dir / "train.jsonl", TRAIN)
        write_lines(self.dir / "train.meta.jsonl", META)
        self.out = self.dir / "sheet.csv"

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(HERE / "export_review_sheet.py"), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def rows(self) -> list[dict[str, str]]:
        with self.out.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            self.assertEqual(reader.fieldnames, COLUMNS)
            return list(reader)

    def test_default_names_in_a_directory(self) -> None:
        r = self.run_cli("--dir", str(self.dir), "--out", str(self.out))
        self.assertEqual(r.returncode, 0, r.stderr)
        s, e = self.rows()
        self.assertEqual(
            (s["id"], s["task"], s["document"]), ("s1", "summarize", TRAIN[0]["input"]["document"])
        )
        self.assertEqual(s["model_output_or_gold"], "A summary, with a comma.")
        self.assertEqual(s["key_facts"], "Maya Ortiz; 240")
        self.assertEqual(json.loads(e["model_output_or_gold"]), {"changes": CHANGES})
        self.assertEqual(e["key_facts"], "")
        for row in (s, e):
            self.assertEqual((row["verdict"], row["note"]), ("", ""))

    def test_explicit_file_names(self) -> None:
        (self.dir / "train.jsonl").rename(self.dir / "train.dryrun.jsonl")
        (self.dir / "train.meta.jsonl").rename(self.dir / "train.dryrun.meta.jsonl")
        r = self.run_cli(
            "--train", str(self.dir / "train.dryrun.jsonl"),
            "--meta", str(self.dir / "train.dryrun.meta.jsonl"),
            "--out", str(self.out),
        )  # fmt: skip
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.rows()), 2)

    def test_a_record_without_meta_is_an_error_and_writes_nothing(self) -> None:
        write_lines(self.dir / "train.meta.jsonl", META[:1])
        r = self.run_cli("--dir", str(self.dir), "--out", str(self.out))
        self.assertEqual(r.returncode, 2)
        self.assertFalse(self.out.exists())

    def test_held_out_names_are_refused_before_opening(self) -> None:
        for name in ("heldout.v1.jsonl", "HELDOUT_REVIEW.md", "heldout.draft.jsonl"):
            for flag in ("--train", "--meta"):
                paths = {"--train": "train.jsonl", "--meta": "train.meta.jsonl", flag: name}
                argv = [a for k, v in paths.items() for a in (k, str(self.dir / v))]
                with mock.patch.object(Path, "open", side_effect=AssertionError("opened")):
                    self.assertEqual(X.main([*argv, "--out", str(self.out)]), 2, (flag, name))

    def test_a_link_to_a_held_out_name_is_refused(self) -> None:
        target = self.dir / "heldout.v1.jsonl"
        write_lines(target, TRAIN)
        (self.dir / "innocent.jsonl").symlink_to(target)
        r = self.run_cli(
            "--train", str(self.dir / "innocent.jsonl"),
            "--meta", str(self.dir / "train.meta.jsonl"),
            "--out", str(self.out),
        )  # fmt: skip
        self.assertEqual(r.returncode, 2)

    def test_a_held_out_record_is_refused(self) -> None:
        write_lines(self.dir / "train.jsonl", [{**TRAIN[0], "split": "heldout"}])
        r = self.run_cli("--dir", str(self.dir), "--out", str(self.out))
        self.assertEqual(r.returncode, 2)
        self.assertFalse(self.out.exists())

    def test_only_the_two_inputs_and_the_output_are_opened(self) -> None:
        opened: list[str] = []
        real = Path.open

        def spy(self: Path, *a: object, **k: object) -> object:
            opened.append(self.name)
            return real(self, *a, **k)

        with mock.patch.object(Path, "open", spy):
            self.assertEqual(X.main(["--dir", str(self.dir), "--out", str(self.out)]), 0)
        self.assertEqual(sorted(opened), ["sheet.csv", "train.jsonl", "train.meta.jsonl"])
        source = (HERE / "export_review_sheet.py").read_text(encoding="utf-8")
        self.assertNotIn("import check_overlap", source)


if __name__ == "__main__":
    unittest.main()
