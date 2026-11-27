"""suggest_edits build at scale: topic split, scheduler, duplicates, resume, stop conditions.

Model-free: synthetic passages, no server, no network. The held-out file is only read inside
check_overlap (called by the builder before it writes), never by these tests.
"""

from __future__ import annotations

import csv
import hashlib
import json
import random
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from typing import ClassVar
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import build_data as B
import build_edits_scale as S
import data_topics as T
import export_review_sheet as X
from schema import read_jsonl
from scoring import score_example


def rng(seed: object) -> random.Random:
    return random.Random(str(seed))  # noqa: S311 (seeded test data, not security)


NOUNS = [a + b for a in ("bar", "cel", "dor", "fin", "gal", "hum", "jat", "kel", "lom", "mir")
         for b in ("ton", "vale", "wick", "ford", "mere", "stead", "holm", "gate", "croft", "by")]  # fmt: skip
FIXED = (
    "last year the club opened a room beside near and they are proud of these rooms suitable for "
    "people visitors came because entry stayed free volunteers prepare careful labels inside every"
)
VOCAB = frozenset(NOUNS) | frozenset(FIXED.split())


def fake_text(key: object, style: bool) -> str:
    r = rng(key)

    def n() -> str:
        return r.choice(NOUNS)

    first = f"Visitors came {n()} {n()} because entry stayed {n()}." if style else (
        f"Visitors came {n()} {n()} entry stayed {n()} free."
    )  # fmt: skip
    return " ".join(
        [
            first,
            f"Last year, the {n()} club opened a {n()} room beside {n()} {n()}.",
            f"They are proud of the {n()} {n()} near {n()} {n()}.",
            f"These rooms are suitable for {n()} {n()} and {n()} people.",
            f"Volunteers prepare careful {n()} labels inside every {n()} {n()}.",
        ]
    )


def fake_generate(style_every: int = 4, calls: list[str] | None = None, die_after: int = 10**9):
    made = [0]

    def generate(passage_id: str, topic: str, genre: str, spec: T.FactSpec) -> dict:
        if made[0] >= die_after:
            raise KeyboardInterrupt
        made[0] += 1
        if calls is not None:
            calls.append(passage_id)
        k = int(passage_id.rsplit("p", 1)[1])
        return {
            "passage_id": passage_id,
            "topic": topic,
            "genre": genre,
            "text": fake_text(passage_id, k % style_every == 0),
            "problems": [],
            "tense_anchor_requested": spec.anchor,
            "generation": {"seconds": 0.0},
        }

    return generate


def builder(targets: dict[str, int] | None = None, seed: int = 6) -> S.ScaleBuilder:
    return S.ScaleBuilder("v1", seed, targets or {"train": 60, "dev": 20}, VOCAB)


class TopicSplitTests(unittest.TestCase):
    def test_eight_dev_topics_seeded_and_disjoint(self) -> None:
        train, dev = S.split_topics(6)
        self.assertEqual((len(train), len(dev)), (32, 8))
        self.assertEqual(set(train) | set(dev), set(T.TOPICS))
        self.assertFalse(set(train) & set(dev))
        self.assertEqual(S.split_topics(6), (train, dev))
        self.assertNotEqual(set(S.split_topics(7)[1]), set(dev))

    def test_each_split_only_uses_its_own_topics_and_plans_are_prefix_stable(self) -> None:
        train, dev = S.split_topics(6)
        for split, topics in (("train", train), ("dev", dev)):
            plan = S.split_plan(split, 6, 100)
            self.assertEqual({t for t, _, _ in plan}, set(topics))
            self.assertEqual(plan[:30], S.split_plan(split, 6, 30))
        self.assertNotEqual(S.plan_seeds(6)["train"], S.plan_seeds(6)["dev"])
        self.assertFalse(set(S.plan_seeds(6).values()) & {1, 2, 3, 4, 5})


class TargetTests(unittest.TestCase):
    def test_category_targets(self) -> None:
        b = builder({"train": 1200, "dev": 150})
        self.assertEqual(b.wanted["train"], Counter(none=360, optional=277, errors=563))
        self.assertEqual(b.wanted["dev"], Counter(none=45, optional=35, errors=70))


class SchedulerTests(unittest.TestCase):
    def run_build(self, b: S.ScaleBuilder, style_every: int = 12) -> list[float]:
        """Feed passages until done; return the none share of train after each one."""
        shares = []
        gen = fake_generate(style_every)
        n = Counter()
        while split := b.next_split():
            i = n[split]
            n[split] += 1
            topic, genre, spec = S.split_plan(split, 6, i + 1)[i]
            b.add_passage(split, gen(f"v1-{split}-p{i:05d}", topic, genre, spec))
            ex = b.examples["train"]
            if len(ex) >= 20:
                cats = [m["category"] for _, m in ex]
                shares.append(cats.count("none") / len(cats))
            self.assertLess(sum(n.values()), 3000, "did not finish")
        return shares

    def test_full_build_hits_targets_and_none_stays_in_range_all_the_way(self) -> None:
        b = builder({"train": 200, "dev": 40})
        shares = self.run_build(b)
        for split in ("train", "dev"):
            got = Counter(m["category"] for _, m in b.examples[split])
            self.assertEqual(got, b.wanted[split], split)
        self.assertTrue(0.25 <= min(shares) and max(shares) <= 0.35, (min(shares), max(shares)))
        self.assertEqual(S.stop_reasons(b.metas(), final=True), [])

    def test_a_passage_that_can_host_optional_is_used_for_optional_first(self) -> None:
        b = builder({"train": 200, "dev": 40})
        gen = fake_generate(style_every=1)
        topic, genre, spec = S.split_plan("train", 6, 1)[0]
        b.add_passage("train", gen("v1-train-p00000", topic, genre, spec))
        self.assertEqual(b.examples["train"][0][1]["category"], "optional")

    def test_dev_records_are_marked_dev_and_keep_a_schema_split(self) -> None:
        b = builder()
        self.run_build(b, style_every=3)
        ex, meta = b.examples["dev"][0]
        self.assertEqual((ex.id, ex.split), ("docllm-dev-edit-0001", "train"))
        self.assertEqual((meta["id"], meta["split_role"]), (ex.id, "dev"))
        _, dev_topics = S.split_topics(6)
        self.assertTrue(
            all(m["input_text_origin"]["topic"] in dev_topics for _, m in b.examples["dev"])
        )

    def test_every_kept_example_passes_the_gates(self) -> None:
        b = builder()
        self.run_build(b, style_every=3)
        for split in b.examples:
            for ex, _meta in b.examples[split]:
                clean = b.clean[ex.id]
                self.assertTrue(B.verify_edit(ex, clean)["ok"])
                self.assertEqual(score_example(ex, json.dumps(ex.reference)).total, 1.0)
        self.assertEqual(S.regate(b), [])


class RejectCountTests(unittest.TestCase):
    def test_gate_failures_are_counted_by_reason(self) -> None:
        passage = {"passage_id": "p0", "topic": "t", "generation": {}, "text": fake_text(1, True)}
        real = B.verify_edit

        def broken(ex, clean):
            return {**real(ex, clean), "self_score": 0.5, "ok": False}

        drops: Counter = Counter()
        with mock.patch.object(B, "verify_edit", broken):
            self.assertIsNone(
                B.build_edit_example(passage, "errors", 1, rng(0), VOCAB, "r", drops=drops)
            )
        self.assertGreater(drops["gate_scorer_self_score"], 0)
        self.assertEqual(drops["gate_round_trip"], 0)

    def test_unclean_windows_and_missing_sites_are_counted(self) -> None:
        drops: Counter = Counter()
        bad = {"passage_id": "p0", "topic": "t", "generation": {}, "text": fake_text(1, False)}
        self.assertIsNone(B.build_edit_example(bad, "optional", 1, rng(0), VOCAB, "r", drops=drops))
        self.assertGreater(drops["no_error_or_style_sites"], 0)
        drops.clear()
        self.assertIsNone(
            B.build_edit_example(bad, "none", 1, rng(0), frozenset(), "r", drops=drops)
        )
        self.assertGreater(drops["window_not_clean"], 0)

    def test_passage_filter_rejects_and_window_openers_are_counted(self) -> None:
        b = builder()
        row = {"passage_id": "v1-train-p00000", "topic": "t", "genre": "g", "generation": {},
               "text": fake_text(1, False), "problems": ["unknown_word"],
               "tense_anchor_requested": None}  # fmt: skip
        b.add_passage("train", row)
        self.assertEqual(b.counts["train"]["passage:unknown_word"], 1)
        self.assertEqual(b.examples["train"], [])
        # long enough that a window can start at the "They ..." sentence
        longer = (
            row["text"]
            + " Volunteers prepare careful labels inside every barton celvale beside the club room."
        )
        b.add_passage(
            "train", {**row, "passage_id": "v1-train-p00001", "problems": [], "text": longer}
        )
        self.assertGreater(b.counts["train"]["windows_rejected_pronoun_opener"], 0)


class NearDuplicateTests(unittest.TestCase):
    def test_overlap_uses_the_smaller_set_and_the_threshold_is_strict(self) -> None:
        idx = S.NgramIndex()
        words = [f"w{i}" for i in range(24)]
        idx.add(" ".join(words))
        self.assertEqual(idx.max_overlap(" ".join(words)), 1.0)
        self.assertEqual(idx.max_overlap(" ".join(words[:10])), 1.0)  # contained in a kept one
        # 14 words = 10 five-grams; exactly 5 shared is not "above 0.5"
        half = words[:9] + [f"z{i}" for i in range(5)]
        self.assertEqual(idx.max_overlap(" ".join(half)), 0.5)
        self.assertFalse(idx.is_near_duplicate(" ".join(half)))
        self.assertTrue(idx.is_near_duplicate(" ".join(words[:10] + ["z"])))
        self.assertEqual(idx.max_overlap("entirely different words appear in this short line"), 0.0)

    def test_duplicates_are_dropped_across_splits_and_counted(self) -> None:
        b = builder()
        row = {"topic": "t", "genre": "g", "generation": {}, "text": fake_text(9, False),
               "problems": [], "tense_anchor_requested": None}  # fmt: skip
        b.add_passage("dev", {**row, "passage_id": "v1-dev-p00000"})
        b.add_passage("train", {**row, "passage_id": "v1-train-p00000"})
        self.assertEqual(b.counts["train"]["near_duplicate"], 1)
        self.assertEqual(b.examples["train"], [])


class StopConditionTests(unittest.TestCase):
    @staticmethod
    def metas(none: int, errors: int, kinds: list[str]) -> dict:
        rows = [{"category": "none", "error_kinds": []} for _ in range(none)]
        rows += [{"category": "errors", "error_kinds": []} for _ in range(errors - 1)]
        rows.append({"category": "errors", "error_kinds": kinds})
        return {"train": rows}

    def reasons(self, *a: object) -> str:
        return " | ".join(S.stop_reasons(self.metas(*a), final=True))

    def test_each_condition(self) -> None:
        even = ["typo"] * 3 + ["doubled"] * 4 + ["tense"] * 3
        self.assertEqual(self.reasons(30, 70, even), "")
        self.assertIn("typo", self.reasons(30, 70, ["typo"] * 6 + ["doubled"] * 4))
        self.assertIn("doubled", self.reasons(30, 70, ["doubled"] * 7 + ["tense"] * 3))
        self.assertNotIn("doubled", self.reasons(30, 70, ["doubled"] * 6 + ["tense"] * 4))
        self.assertIn("none", self.reasons(24, 76, even))
        self.assertIn("none", self.reasons(36, 64, even))

    def test_mid_run_checks_wait_for_200_examples(self) -> None:
        small = self.metas(90, 10, ["typo"])
        self.assertEqual(S.stop_reasons(small, final=False), [])
        self.assertTrue(S.stop_reasons(self.metas(190, 20, ["typo"]), final=False))


class EtaTests(unittest.TestCase):
    def test_eta_follows_the_scarcest_category(self) -> None:
        e = S.eta(total=1350, optional=312, generated=200, usable=150, optional_hosts=20,
                  per_minute=30.0)  # fmt: skip
        self.assertEqual(e["passages_for_all_examples"], 1800)
        self.assertEqual(e["passages_for_optional"], 3120)
        self.assertEqual(e["eta_hours_ignoring_categories"], 1.0)
        self.assertEqual(e["eta_hours"], round(3120 / 30 / 60, 2))

    def test_no_optional_host_gives_no_finite_eta(self) -> None:
        e = S.eta(1350, 312, 50, 40, 0, 30.0)
        self.assertIsNone(e["eta_hours"])


class RunTests(unittest.TestCase):
    TARGETS: ClassVar = {"train": 40, "dev": 12}

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def run_once(self, name: str, **kw: object) -> int:
        kw.setdefault("generate", fake_generate(3))
        return S.run(self.root / name, "v1", 6, self.TARGETS, VOCAB, max_passages=1500,
                     review_n=10, **kw)  # fmt: skip

    def files(self, name: str) -> dict[str, str]:
        return {p.name: p.read_text() for p in (self.root / name).iterdir()}

    def test_outputs_hashes_and_overlap(self) -> None:
        self.assertEqual(self.run_once("a"), 0)
        out = self.root / "a"
        names = {p.name for p in out.iterdir()}
        self.assertTrue(
            {"train.jsonl", "train.meta.jsonl", "train.chat.jsonl", "dev.jsonl", "dev.meta.jsonl",
             "dev.chat.jsonl", "report.json", "review_sheet.csv", "SHA256SUMS"} <= names
        )  # fmt: skip
        self.assertEqual(len(read_jsonl(out / "train.jsonl")), 40)
        self.assertEqual(len(read_jsonl(out / "dev.jsonl")), 12)
        listed = dict(
            line.split("  ", 1)[::-1] for line in (out / "SHA256SUMS").read_text().splitlines()
        )
        self.assertEqual(set(listed), names - {"SHA256SUMS"})
        for name, sha in listed.items():
            self.assertEqual(hashlib.sha256((out / name).read_bytes()).hexdigest(), sha, name)
        with (out / "review_sheet.csv").open(newline="") as f:
            reader = csv.DictReader(f)
            self.assertEqual(
                reader.fieldnames, ["id", "task", "document", "gold", "verdict", "note"]
            )
            self.assertEqual(len(list(reader)), 10)
        report = json.loads((out / "report.json").read_text())
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["config"]["topic_split_seed"], 6)
        self.assertEqual(len(report["config"]["dev_topics"]), 8)
        self.assertIn("error_mix", report["splits"]["train"])
        self.assertEqual({r["exit_code"] for r in report["overlap_check"].values()}, {0})

    def test_a_crash_then_resume_gives_the_same_data_without_repeating_calls(self) -> None:
        self.assertEqual(self.run_once("whole"), 0)
        first: list[str] = []
        with self.assertRaises(KeyboardInterrupt):
            self.run_once("cut", generate=fake_generate(3, first, die_after=25))
        log = self.root / "cut" / "passages.jsonl"
        with log.open("a") as f:
            f.write('{"split": "train", "passage_id": "v1-tr')  # torn last line
        second: list[str] = []
        self.assertEqual(self.run_once("cut", generate=fake_generate(3, second)), 0)
        self.assertEqual(len(first), 25)
        self.assertFalse(set(first) & set(second))
        a, b = self.files("whole"), self.files("cut")
        for name in ("train.jsonl", "train.meta.jsonl", "dev.jsonl", "review_sheet.csv"):
            self.assertEqual(a[name], b[name], name)

    def test_stop_after_leaves_a_checkpoint_only_and_resume_finishes(self) -> None:
        self.assertEqual(self.run_once("a", stop_after=20), 0)
        self.assertEqual(
            {p.name for p in (self.root / "a").iterdir()}, {"passages.jsonl", "config.json"}
        )
        calls: list[str] = []
        self.assertEqual(self.run_once("a", generate=fake_generate(3, calls)), 0)
        self.assertTrue((self.root / "a" / "SHA256SUMS").exists())

    def test_resume_refuses_a_different_config_and_a_finished_folder(self) -> None:
        self.run_once("a", stop_after=5)
        self.assertEqual(
            S.run(self.root / "a", "v1", 7, self.TARGETS, VOCAB, max_passages=1500, review_n=10,
                  generate=fake_generate(3)), 2
        )  # fmt: skip
        self.assertEqual(self.run_once("a"), 0)
        before = self.files("a")
        self.assertEqual(self.run_once("a"), 2)
        self.assertEqual(self.files("a"), before)

    def test_passage_cap_stops_without_final_files(self) -> None:
        code = S.run(self.root / "a", "v1", 6, self.TARGETS, VOCAB, max_passages=8, review_n=10,
                     generate=fake_generate(3))  # fmt: skip
        self.assertEqual(code, 3)
        self.assertFalse((self.root / "a" / "train.jsonl").exists())
        self.assertIn("cap", (self.root / "a" / "stopped.json").read_text())

    def test_a_stop_condition_stops_without_final_files(self) -> None:
        with mock.patch.object(S, "stop_reasons", return_value=["typos exceed 50%"]):
            self.assertEqual(self.run_once("a"), 3)
        self.assertFalse((self.root / "a" / "train.jsonl").exists())


class GoldLayoutTests(unittest.TestCase):
    TRAIN: ClassVar = [
        {"id": f"e{i}", "task": "suggest_edits", "split": "train", "input": {"document": f"d{i}"},
         "reference": {"changes": []}}
        for i in range(30)
    ]  # fmt: skip
    META: ClassVar = [{"id": f"e{i}"} for i in range(30)]

    def test_gold_columns_and_seeded_sample(self) -> None:
        rows = X.review_rows(self.TRAIN, self.META, X.GOLD_COLUMNS)
        self.assertEqual(list(rows[0]), ["id", "task", "document", "gold", "verdict", "note"])
        self.assertEqual(json.loads(rows[0]["gold"]), {"changes": []})
        a = X.sample_rows(rows, 10, 6)
        self.assertEqual(a, X.sample_rows(rows, 10, 6))
        self.assertEqual(len({r["id"] for r in a}), 10)
        self.assertNotEqual(a, X.sample_rows(rows, 10, 7))
        self.assertEqual(len(X.sample_rows(rows, 99, 6)), 30)

    def test_command_line_options_and_unchanged_default(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            for name, rows in (("train.jsonl", self.TRAIN), ("train.meta.jsonl", self.META)):
                Path(d, name).write_text("".join(json.dumps(r) + "\n" for r in rows))
            out = Path(d, "s.csv")
            args = ["--dir", d, "--out", str(out)]
            self.assertEqual(
                X.main([*args, "--gold-layout", "--sample", "5", "--sample-seed", "6"]), 0
            )

            def lines() -> list[list[str]]:
                with out.open(newline="") as f:
                    return list(csv.reader(f))

            self.assertEqual((lines()[0], len(lines())), (list(X.GOLD_COLUMNS), 6))
            self.assertEqual(X.main(args), 0)
            self.assertEqual(lines()[0], list(X.COLUMNS))


if __name__ == "__main__":
    unittest.main()
