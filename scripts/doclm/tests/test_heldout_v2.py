"""Tests for the v2-only held-out report. All examples are made up; no data file is read."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import heldout_eval as H
import heldout_v2 as V
from schema import Example


def example(n, task="suggest_edits"):
    inp = {"document": f"Wombat note {n} has teh word."}
    ref = {"changes": [{"location": "x", "original": "teh", "replacement": "the", "reason": "r"}]}
    if task == "summarize":
        inp |= {"max_words": 20}
        ref = {"text": "A wombat note."}
    return Example.from_dict(
        {
            "id": f"synthetic-{n}",
            "task": task,
            "split": "seed",
            "source": "synthetic",
            "input": inp,
            "reference": ref,
        }
    )


EXAMPLES = [example(1), example(2), example(3, "summarize")]


def outputs(reply):
    return {e.id: {"reply": reply, "hit_max_new_tokens": False} for e in EXAMPLES}


OLD = H.build_report(
    EXAMPLES,
    {"base": outputs('{"changes": []}'), "lora": outputs(json.dumps(EXAMPLES[0].reference))},
    {},
    (0.597, 0.697),
)


class ParseOldReport(unittest.TestCase):
    def test_reads_both_columns_of_every_group(self):
        old = V.parse_report(OLD)
        self.assertEqual(set(old), {"suggest_edits", "summarize", "overall"})
        edits = old["suggest_edits"]
        self.assertEqual((edits["base"]["n"], edits["lora"]["n"]), ("2", "2"))
        self.assertEqual(edits["base"]["mean_score"], "0.0")
        self.assertEqual(edits["lora"]["mean_score"], "1.0")
        self.assertEqual(edits["lora"]["ci95"], "(1.0, 1.0)")

    def test_a_report_without_tables_is_refused(self):
        with self.assertRaises(ValueError):
            V.parse_report("nothing here")


class NewReport(unittest.TestCase):
    def setUp(self):
        reply = json.dumps(EXAMPLES[0].reference)
        self.text = V.build_report(EXAMPLES, outputs(reply), V.parse_report(OLD), {"k": "v"})

    def test_states_the_limits_plainly(self):
        for line in ("for information only", "not human-reviewed", "unpaired", "all six tasks"):
            self.assertIn(line, self.text)
        self.assertIn("examples per task: 1 to 2", self.text)

    def test_has_three_columns_and_failure_counts(self):
        self.assertIn("base", self.text)
        self.assertIn("v1c-lora", self.text)
        self.assertIn("v2-lora", self.text)
        self.assertIn("failure categories: v2", self.text)

    def test_no_example_text_or_ids(self):
        for word in ("Wombat", "wombat", "teh", "synthetic-"):
            self.assertNotIn(word, self.text)

    def test_groups_that_do_not_match_the_old_report_are_refused(self):
        old = V.parse_report(OLD)
        del old["summarize"]
        with self.assertRaises(ValueError):
            V.build_report(EXAMPLES, outputs("x"), old, {})


if __name__ == "__main__":
    unittest.main()
