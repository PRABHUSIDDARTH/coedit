"""Tests for build_v2 on a made-up pool and a made-up v1c folder. No repo data file is read."""

import contextlib
import csv
import hashlib
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import build_v2 as B
import train_lora
from heldout_eval import hash_matches
from schema import read_jsonl

SUBJECTS = ("parser", "server", "client", "reader", "writer", "monitor", "builder", "loader",
            "printer", "scanner", "mapper", "sorter", "tracer", "packer", "runner", "viewer")  # fmt: skip


def pool_row(i):
    a, b = SUBJECTS[i % 16], SUBJECTS[(i // 16) % 16]
    text = (
        f"The {a} keeps their records in a single folder and prints information about every "
        f"request. It is not hard to follow, and we don't hide anything from the people who "
        f"run it. The {b} is kept apart so that each user's history depends on the same "
        f"format. This is better than the older approach number {i}."
    )
    kind = ("man", "doc")[i % 2]
    return {"text": text, "file": f"/x/g{i // 3}/f{i}", "group": f"g{i // 3}", "type": kind}


def fake_v1c(folder, n):
    rows, chats, metas = [], [], []
    for i in range(n):
        rec = {
            "id": f"docllm-train-edit-{i:04d}",
            "task": "suggest_edits",
            "split": "train",
            "source": "synthetic",
            "input": {"document": f"Made up model text number {i} is here."},
            "reference": {"changes": []},
        }
        rows.append(rec)
        chats.append(B.chat_row(rec, []))
        metas.append({"id": rec["id"], "error_kinds": ["doubled"] if i % 2 else []})
    folder.mkdir()
    for name, data in (("train", rows), ("train.chat", chats), ("train.meta", metas)):
        (folder / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in data))


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.v1c, cls.out = root / "v1c", root / "v2"
        cls.hashes = root / "EVAL2_HASH.txt"
        fake_v1c(cls.v1c, 200)
        cls.before = {p.name: p.read_bytes() for p in cls.v1c.iterdir()}
        cls.args = {
            "pool": [pool_row(i) for i in range(700)],
            "v1c": cls.v1c,
            "out": cls.out,
            "hash_file": cls.hashes,
            "n_train_human": 180,
        }
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            cls.report = B.build(**cls.args)
        cls.printed = printed.getvalue()

    @classmethod
    def tearDownClass(cls):
        for p in cls.out.iterdir():
            os.chmod(p, 0o644)
        cls.tmp.cleanup()

    def load(self, name):
        return [json.loads(x) for x in (self.out / name).read_text().splitlines()]

    def test_mix_is_60_percent_human_and_sizes_are_right(self):
        train = self.load("train.jsonl")
        human = [r for r in train if r["id"].startswith("docllm-train2-human")]
        self.assertEqual((len(human), len(train) - len(human)), (180, 120))
        self.assertEqual(len(read_jsonl(self.out / "dev.jsonl")), 100)
        self.assertEqual(len(read_jsonl(self.out / "eval2.jsonl")), 150)
        self.assertEqual(len({r["id"] for r in train}), len(train))

    def test_v1c_rows_are_copied_unchanged_and_v1c_is_not_written(self):
        old = set(self.before["train.jsonl"].decode().splitlines())
        for line in (self.out / "train.jsonl").read_text().splitlines():
            if "docllm-train-edit" in line:
                self.assertIn(line, old)
        self.assertEqual({p.name: p.read_bytes() for p in self.v1c.iterdir()}, self.before)

    def test_chat_files_use_the_training_format(self):
        for split in ("train", "dev"):
            self.assertEqual(
                len(train_lora.load_rows(self.out, split)), len(self.load(f"{split}.jsonl"))
            )
        for chat, rec in zip(self.load("eval2.chat.jsonl"), self.load("eval2.jsonl"), strict=True):
            train_lora.to_prompt_completion(chat, rec)

    def test_no_source_file_is_in_two_parts(self):
        files = {}
        for part in ("train", "dev", "eval2"):
            files[part] = {m["source_file"] for m in self.load(f"{part}.meta.jsonl")
                           if "source_file" in m}  # fmt: skip
        self.assertFalse(files["train"] & files["dev"])
        self.assertFalse(files["train"] & files["eval2"])
        self.assertFalse(files["dev"] & files["eval2"])

    def test_unseen_kinds_only_in_eval2_and_every_row_is_tagged(self):
        unseen = {"swap_words", "word_form"}
        for part in ("train", "dev"):
            for m in self.load(f"{part}.meta.jsonl"):
                self.assertFalse(unseen & set(m["error_kinds"]))
        metas = self.load("eval2.meta.jsonl")
        self.assertTrue(any(not m["seen_kinds_only"] for m in metas))
        for m in metas:
            self.assertEqual(m["seen_kinds_only"], not unseen & set(m["error_kinds"]))

    def test_eval2_is_hashed_and_read_only(self):
        for name in ("eval2.jsonl", "eval2.meta.jsonl", "eval2.chat.jsonl"):
            self.assertTrue(hash_matches(self.out / name, self.hashes), name)
            self.assertFalse(os.stat(self.out / name).st_mode & (stat.S_IWUSR | stat.S_IWGRP
                                                                 | stat.S_IWOTH))  # fmt: skip

    def test_review_sheet(self):
        with (self.out / "eval2_review.csv").open(newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], ["document", "gold", "note"])
        self.assertEqual(len(rows), 41)
        docs = {r["input"]["document"] for r in self.load("eval2.jsonl")}
        self.assertTrue(all(r[0] in docs for r in rows[1:]))

    def test_nothing_printed_or_reported_holds_eval2_text(self):
        report = json.dumps(self.report)
        for r in self.load("eval2.jsonl"):
            doc = r["input"]["document"]
            self.assertNotIn(doc[:60], self.printed + report)
            for c in r["reference"]["changes"]:
                self.assertNotIn(f'"{c["original"]}"', self.printed + report)

    def test_a_second_build_is_refused(self):
        digest = hashlib.sha256((self.out / "eval2.jsonl").read_bytes()).hexdigest()
        with self.assertRaises(B.Refused):
            B.build(**self.args)
        self.assertEqual(
            hashlib.sha256((self.out / "eval2.jsonl").read_bytes()).hexdigest(), digest
        )


if __name__ == "__main__":
    unittest.main()
