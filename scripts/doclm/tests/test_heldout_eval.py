"""Tests for the aggregate-only evaluation script. All examples here are made up; no test reads a
data file from the repo."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import heldout_eval as H
from schema import Example

DOC = "Alpha teh beta. The cats is here. Plain words stay."


def change(original, replacement):
    return {"location": "x", "original": original, "replacement": replacement, "reason": "r"}


def edits(*pairs):
    return json.dumps({"changes": [change(o, r) for o, r in pairs]})


def example(n, doc=DOC, gold=(), optional=()):
    rec = {
        "id": f"synthetic-{n}",
        "task": "suggest_edits",
        "split": "seed",
        "source": "synthetic",
        "input": {"document": doc},
        "reference": {"changes": [change(o, r) for o, r in gold]},
    }
    if optional:
        rec["checks"] = {"optional_edits": list(optional)}
    return Example.from_dict(rec)


GOLD = (("teh", "the"), ("cats is", "cats are"))


class Failures(unittest.TestCase):
    def cats(self, reply, **kw):
        return H.failure_categories(example(1, gold=GOLD, **kw), reply)

    def test_invalid_json_stands_alone(self):
        self.assertEqual(self.cats("```json\n{}\n```"), {"invalid_json"})

    def test_missing_edit(self):
        self.assertEqual(self.cats(edits(("teh", "the"))), {"missing_edit"})

    def test_wrong_replacement(self):
        reply = edits(("teh", "ten"), ("cats is", "cats are"))
        self.assertEqual(self.cats(reply), {"wrong_replacement"})

    def test_extra_edit(self):
        reply = edits(*GOLD, ("Plain", "Simple"))
        self.assertEqual(self.cats(reply), {"extra_edit"})

    def test_not_found(self):
        reply = edits(("teh", "the"), ("catz is", "cats are"))
        self.assertEqual(self.cats(reply), {"not_found", "missing_edit"})

    def test_ambiguous_quote(self):
        doc = "We are here and they is gone, so we are done."
        ex = example(2, doc=doc, gold=(("they is", "they are"),))
        got = H.failure_categories(ex, edits(("are", "is")))
        self.assertIn("ambiguous_quote", got)

    def test_edit_on_a_clean_document_is_extra(self):
        got = H.failure_categories(example(3), edits(("Plain", "Simple")))
        self.assertEqual(got, {"extra_edit"})

    def test_skipped_optional_edit_is_not_missing(self):
        got = self.cats(edits(("teh", "the"), ("Plain", "Simple")), optional=(1,))
        self.assertEqual(got, {"extra_edit"})


class Aggregates(unittest.TestCase):
    def rows(self):
        empty, edit = example(1), example(2, gold=GOLD)
        return [
            (empty, '{"changes": []}', False),
            (empty, edits(("Plain", "Simple")), False),
            (empty, "not json", True),
            (edit, edits(*GOLD), False),
        ]

    def test_summary(self):
        m = H.aggregate(self.rows())
        self.assertEqual(m["n"], 4)
        self.assertEqual(m["json_parse_rate"], 0.75)
        self.assertEqual(m["schema_valid_rate"], 0.75)
        self.assertEqual(m["mean_score"], 0.5)
        self.assertEqual((m["n_gold_empty"], m["mean_score_gold_empty"]), (3, 0.3333))
        self.assertEqual((m["n_with_changes"], m["mean_score_with_changes"]), (1, 1.0))
        self.assertEqual(m["hit_max_new_tokens"], 1)
        self.assertEqual(m["pct_proposing_edits_when_gold_empty"], 33.3)
        self.assertEqual(m["gold_empty_unparseable"], 1)

    def test_bootstrap_is_seeded_and_brackets_the_mean(self):
        scores = [0.0, 1.0, 1.0, 0.5, 1.0, 0.0, 1.0, 1.0]
        low, high = H.bootstrap_ci(scores)
        self.assertEqual((low, high), H.bootstrap_ci(scores))
        self.assertTrue(low < sum(scores) / len(scores) < high)
        self.assertEqual(H.bootstrap_ci([1.0, 1.0]), (1.0, 1.0))

    def test_range_position(self):
        self.assertEqual(H.versus_range(0.5, 0.597, 0.697), "below")
        self.assertEqual(H.versus_range(0.65, 0.597, 0.697), "within")
        self.assertEqual(H.versus_range(0.9, 0.597, 0.697), "above")


class FilesAndReport(unittest.TestCase):
    def test_hash_check(self):
        with tempfile.TemporaryDirectory() as d:
            data, record = Path(d) / "set.jsonl", Path(d) / "HASH.txt"
            data.write_bytes(b"abc\n")
            digest = hashlib.sha256(b"abc\n").hexdigest()
            record.write_text(f"{digest}  set.jsonl\nfrozen: today\n")
            self.assertTrue(H.hash_matches(data, record))
            data.write_bytes(b"abd\n")
            self.assertFalse(H.hash_matches(data, record))

    def test_resume_keeps_complete_lines_and_cuts_a_torn_one(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "out.jsonl"
            path.write_text(
                '{"id": "a", "reply": "x", "hit_max_new_tokens": false}\n{"id": "b", "re'
            )
            self.assertEqual(list(H.read_outputs(path)), ["a"])
            self.assertTrue(path.read_text().endswith("}\n"))
            self.assertEqual(path.read_text().count("\n"), 1)

    def test_generation_skips_ids_already_written(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "out.jsonl"
            path.write_text('{"id": "synthetic-1", "reply": "old", "hit_max_new_tokens": false}\n')
            asked = []

            def fake(ex):
                asked.append(ex.id)
                return "new", 3, False

            done = H.generate_all([example(1), example(2)], path, fake)
            self.assertEqual(asked, ["synthetic-2"])
            self.assertEqual(
                {k: v["reply"] for k, v in done.items()},
                {"synthetic-1": "old", "synthetic-2": "new"},
            )

    def test_report_carries_no_document_gold_or_reply_text(self):
        hidden_doc = "Zebracorn quillfeather documents teh secret."
        ex = example(7, doc=hidden_doc, gold=(("teh", "the"),))
        outputs = {
            n: {ex.id: {"reply": edits(("quillfeather", "xylophant")), "hit_max_new_tokens": False}}
            for n in ("base", "lora")
        }
        text = H.build_report([ex], outputs, {"hash": "MATCH"}, (0.597, 0.697))
        for word in ("Zebracorn", "quillfeather", "xylophant", "secret", ex.id):
            self.assertNotIn(word, text)
        self.assertIn("single run, no tuning after seeing results", text)

    def test_safe_error_hides_the_message(self):
        try:
            raise ValueError("Zebracorn document text")
        except ValueError as e:
            shown = H.safe_error(e)
        self.assertIn("ValueError", shown)
        self.assertNotIn("Zebracorn", shown)


if __name__ == "__main__":
    unittest.main()
