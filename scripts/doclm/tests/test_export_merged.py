"""export_merged: the comparison and the refusals. Made-up examples; no torch, no GPU."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import export_merged as M
from schema import Example


def example(n):
    return Example.from_dict(
        {
            "id": f"synthetic-{n}",
            "task": "suggest_edits",
            "split": "train",
            "source": "synthetic",
            "input": {"document": "All is well here."},
            "reference": {"changes": []},
        }
    )


class Compare(unittest.TestCase):
    def test_counts_exact_matches_and_score_differences(self):
        examples = [example(i) for i in range(4)]
        good = '{"changes": []}'
        adapter = [good, good, good, "x"]
        merged = [good, '{"changes":[]}', "x", "x"]
        got = M.compare(examples, adapter, merged)
        self.assertEqual((got["n"], got["exact_match"], got["exact_match_rate"]), (4, 2, 0.5))
        self.assertEqual((got["mean_score_adapter"], got["mean_score_merged"]), (0.75, 0.5))
        self.assertEqual((got["examples_with_a_different_score"], got["mean_abs_score_diff"]),
                         (1, 0.25))  # fmt: skip

    def test_lengths_must_match(self):
        with self.assertRaises(ValueError):
            M.compare([example(1)], ["a"], [])


class Refusals(unittest.TestCase):
    def test_an_existing_output_folder_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIn("exists", M.refusal(Path(d), Path(d) / "check.json"))

    def test_an_existing_check_file_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            check = Path(d) / "check.json"
            check.write_text(json.dumps({}))
            self.assertIn("exists", M.refusal(Path(d) / "new", check))
            check.unlink()
            self.assertIsNone(M.refusal(Path(d) / "new", check))


if __name__ == "__main__":
    unittest.main()
