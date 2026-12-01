"""Tests for build_v3 and pool_v3. All text is made up; no test reads a data file."""

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import build_v3 as B
import pool_v3


class Variants(unittest.TestCase):
    def test_each_variant_changes_style_only(self):
        text = (
            "We do not stop in order to wait, because the colors differ. It reads one, two, "
            "and three."
        )
        found = dict(B.variants(text))
        self.assertIn("We don't stop", found["contract"])
        self.assertIn("one, two and three.", found["serial_comma"])
        self.assertIn("colours", found["british"])

    def test_british_spelling_keeps_endings(self):
        found = dict(B.variants("It will initialize and organized the color."))
        self.assertEqual(found["british"], "It will initialise and organised the colour.")

    def test_a_while_and_because_of_are_left_alone(self):
        self.assertEqual(B.variants("It waits a while because of that."), [])

    def test_hard_negatives_use_each_row_once(self):
        rows = [{"text": f"We do not stop at {i}."} for i in range(6)]
        made = B.hard_negatives(rows, 3, 2, random.Random(1))  # noqa: S311
        self.assertEqual(len(made), 5)
        self.assertEqual(len({id(r) for r, _, _ in made}), 5)
        self.assertEqual(sum(name == "plain" for _, _, name in made), 2)


class SplitGroups(unittest.TestCase):
    def test_a_package_is_in_one_part_and_capped(self):
        rows = [{"group": f"p{g}", "text": f"{g}-{i}"} for g in range(40) for i in range(20)]
        parts = B.split_groups(rows, 1)
        groups = [{r["group"] for r in rs} for rs in parts.values()]
        self.assertEqual(sum(map(len, groups)), len(set().union(*groups)))
        for name, rs in parts.items():
            for g in {r["group"] for r in rs}:
                self.assertEqual(sum(r["group"] == g for r in rs), B.PACKAGE_CAP[name])


class Candidates(unittest.TestCase):
    def test_used_installed_and_skipped_packages_are_left_out(self):
        text = "\n\n".join(
            f"Package: {name}\nSource: {src}\nSection: universe/{sec}\nInstalled-Size: 10"
            for name, src, sec in (
                ("alpha", "alpha", "utils"),
                ("alpha-tools", "alpha", "utils"),
                ("beta", "usedsrc", "utils"),
                ("gamma", "gamma", "utils"),
                ("libdelta", "delta", "utils"),
                ("eps", "eps", "games"),
            )
        )
        self.assertEqual(pool_v3.candidates(text, {"gamma"}, {"usedsrc"}), [("alpha", "alpha")])


if __name__ == "__main__":
    unittest.main()
