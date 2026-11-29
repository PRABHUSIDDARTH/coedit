"""Tests for eval3_run's aggregation and adoption rule. All data is made up."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import eval3_run as E
from schema import Example

CHANGE = {"location": "sentence 1", "original": "a eror here", "replacement": "an error here",
          "reason": "Typo."}  # fmt: skip


def example(n, changes):
    return Example.from_dict(
        {
            "id": f"t-{n}",
            "task": "suggest_edits",
            "split": "train",
            "source": "test",
            "input": {"document": "There is a eror here today."},
            "reference": {"changes": changes},
        }
    )


def reply(changes):
    return {"reply": json.dumps({"changes": changes}), "hit_max_new_tokens": False}


EXAMPLES = [example(0, []), example(1, [CHANGE]), example(2, [CHANGE]), example(3, [CHANGE])]
META = [
    {"id": f"t-{i}", "kind_group": g, "error_kinds": [] if g == "clean" else [g + "_kind"]}
    for i, g in enumerate(("clean", "old", "newly_seen", "truly_unseen"))
]
GOOD = {e.id: reply(e.reference["changes"]) for e in EXAMPLES}
NOTHING = {e.id: reply([]) for e in EXAMPLES}


def rule_inputs(low=0.01, spur=(10.0, 10.0), jsons=(100.0, 100.0), e2=0.74, held=(0.6, 0.6)):
    s = {"n": 35, "mean": 0.1, "ci": [low, 0.2]}
    eval3 = {
        "paired_v3_minus": {"v2": {"all": s, "truly_unseen": s}},
        "models": {
            "v3": {"spurious_pct": spur[0], "valid_json_pct": jsons[0]},
            "v2": {"spurious_pct": spur[1]},
        },
    }
    eval2 = {"models": {"v3": {"valid_json_pct": jsons[1], "groups": {"all": {"mean": e2}}}}}
    heldout = {"v3": {"overall": {"mean_score": held[0]}, "suggest_edits": {"mean_score": held[1]}}}
    return eval3, eval2, heldout


class Summarise(unittest.TestCase):
    def test_groups_kinds_and_paired_difference(self):
        out = E.summarise(EXAMPLES, META, {"v2": NOTHING, "v3": GOOD})
        self.assertEqual(out["models"]["v3"]["groups"]["all"]["mean"], 1.0)
        self.assertEqual(out["models"]["v2"]["groups"]["clean"]["mean"], 1.0)
        self.assertEqual(out["models"]["v2"]["groups"]["old"]["mean"], 0.0)
        self.assertEqual(out["paired_v3_minus"]["v2"]["all"]["mean"], 0.75)
        self.assertEqual(out["paired_v3_minus"]["v2"]["truly_unseen"]["n"], 1)
        self.assertEqual(out["models"]["v3"]["kinds"]["old_kind"]["n"], 1)
        text = E.render("eval3", {}, out)
        self.assertNotIn("eror", text)
        self.assertNotIn("t-1", text)


class Rule(unittest.TestCase):
    def test_all_pass_with_ties(self):
        self.assertTrue(E.verdict(*rule_inputs())[1])

    def test_each_criterion_alone_blocks_adoption(self):
        for bad in (
            {"low": 0.0},
            {"spur": (10.1, 10.0)},
            {"jsons": (100.0, 99.3)},
            {"e2": 0.7382},
            {"held": (0.59, 0.6)},
            {"held": (0.6, 0.5937)},
        ):
            with self.subTest(**bad):
                checks, adopt = E.verdict(*rule_inputs(**bad))
                self.assertFalse(adopt)
                self.assertEqual(sum(not ok for _, ok, _ in checks), 1)


if __name__ == "__main__":
    unittest.main()
