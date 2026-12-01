"""Tests for the quantization gate. All data is made up."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cpu_gate as G


def side(mean=0.75, spurious=2, clean=45, valid=100.0):
    return {"mean": mean, "spurious_docs": spurious, "clean_docs": clean, "valid_json_pct": valid}


class Gate(unittest.TestCase):
    def test_ties_and_the_exact_margin_pass(self):
        checks, go = G.gate(side(0.7233), side(0.7533))
        self.assertTrue(go, checks)

    def test_each_criterion_alone_blocks(self):
        for bad in (
            {"mean": 0.7232},  # more than 0.03 below its own unquantized score
            {"spurious": 3},  # one more clean document than unquantized
            {"valid": 99.3},
        ):
            with self.subTest(**bad):
                checks, go = G.gate(side(**{"mean": 0.75, **bad}), side(0.7533))
                self.assertFalse(go)
                self.assertEqual(sum(not ok for _, ok, _ in checks), 1)

    def test_the_registered_cap_holds_even_when_unquantized_is_as_bad(self):
        checks, go = G.gate(side(spurious=7), side(spurious=7))  # 15.6 %
        self.assertFalse(go)
        self.assertEqual([ok for _, ok, _ in checks], [True, True, True, False])

    def test_different_clean_sets_are_refused(self):
        with self.assertRaises(ValueError):
            G.gate(side(clean=44), side())


class LongDocument(unittest.TestCase):
    def test_the_latency_document_has_500_words(self):
        self.assertEqual(len(G.long_document().split()), 500)


if __name__ == "__main__":
    unittest.main()
