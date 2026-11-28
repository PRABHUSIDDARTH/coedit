"""Tests for the three-model eval2 report. All examples are made up; no data file is read."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import eval2_run as R
from heldout_eval import bootstrap_ci
from schema import Example

NOTHING = '{"changes": []}'


def example(n, wrong=None):
    doc = f"Quokka paragraph {n} keeps {wrong or 'the'} record safe for readers."
    changes = []
    if wrong:
        changes = [{"location": "sentence 1", "original": wrong, "replacement": "the",
                    "reason": "Misspelled word."}]  # fmt: skip
    return Example.from_dict(
        {
            "id": f"synthetic-{n}",
            "task": "suggest_edits",
            "split": "heldout",
            "source": "synthetic",
            "input": {"document": doc},
            "reference": {"changes": changes},
        }
    )


def gold(ex):
    return json.dumps(ex.reference)


# 4 clean documents, 4 with an error; documents 7 and 8 carry an unseen kind
EXAMPLES = [example(i) for i in range(1, 5)] + [example(i, "teh") for i in range(5, 9)]
SEEN = {e.id: e.id not in ("synthetic-7", "synthetic-8") for e in EXAMPLES}
REPLIES = {
    "base": {e.id: NOTHING for e in EXAMPLES},
    "v1c": {e.id: "not json" for e in EXAMPLES},
    "v2": {e.id: gold(e) for e in EXAMPLES},
}


def rows(model):
    return [(e, REPLIES[model][e.id], False) for e in EXAMPLES]


class Metrics(unittest.TestCase):
    def test_groups(self):
        m = R.model_metrics(rows("base"), SEEN)
        self.assertEqual(m["n"], 8)
        self.assertEqual(m["valid_json_pct"], 100.0)
        self.assertEqual(m["mean all"][:2], (8, 0.5))
        self.assertEqual(m["mean gold-empty"][:2], (4, 1.0))
        self.assertEqual(m["mean with changes"][:2], (4, 0.0))
        self.assertEqual(m["mean seen_kinds_only=true"][:2], (6, 0.6667))
        self.assertEqual(m["mean seen_kinds_only=false"][:2], (2, 0.0))
        self.assertEqual(m["mean seen=true, with changes"][:2], (2, 0.0))
        self.assertEqual(m["spurious_pct_when_none_needed"], 0.0)

    def test_unparseable_replies(self):
        m = R.model_metrics(rows("v1c"), SEEN)
        self.assertEqual((m["valid_json_pct"], m["mean all"][1]), (0.0, 0.0))
        self.assertEqual(m["unparseable_on_gold_empty"], 4)

    def test_paired_difference_uses_the_per_example_differences(self):
        diff = R.paired(rows("v2"), rows("base"), SEEN)
        self.assertEqual(diff["mean all"][:2], (8, 0.5))
        self.assertEqual(diff["mean all"][2], bootstrap_ci([0.0] * 4 + [1.0] * 4))
        self.assertEqual(diff["mean gold-empty"], (4, 0.0, (0.0, 0.0)))

    def test_paired_refuses_rows_that_do_not_line_up(self):
        with self.assertRaises(ValueError):
            R.paired(rows("v2"), rows("base")[::-1], SEEN)

    def test_verdict(self):
        self.assertIn("NOT distinguishable", R.verdict("base", 0.02, (-0.01, 0.05)))
        self.assertIn("NOT distinguishable", R.verdict("base", 0.02, (0.0, 0.05)))
        self.assertIn("higher than base", R.verdict("base", 0.05, (0.01, 0.09)))
        self.assertIn("lower than base", R.verdict("base", -0.05, (-0.09, -0.01)))


class Report(unittest.TestCase):
    def test_report_has_every_part_and_no_example_text(self):
        outputs = {
            m: {i: {"reply": r, "hit_max_new_tokens": False} for i, r in REPLIES[m].items()}
            for m in R.MODELS
        }
        text = R.build_report(EXAMPLES, SEEN, outputs, {"hash check": "MATCH"})
        for part in ("single run, no tuning after seeing results", "v2 - base", "v2 - v1c",
                     "always answer no changes", "failure categories: v2"):  # fmt: skip
            self.assertIn(part, text)
        for word in ("Quokka", "teh", "synthetic-"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
