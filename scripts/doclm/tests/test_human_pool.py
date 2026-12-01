"""Tests for the human-text pool. All text here is made up; no test reads a data file."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import data_filters as F
import human_pool as P

PLAIN = (
    "The library keeps a small record of every request that it sends to the server. When a "
    "request fails, the record shows what was tried and how long it took. This helps people "
    "find slow steps without adding extra code to their own programs. The record is removed "
    "when the program ends, so nothing is left behind on the disk after a normal run."
)
VOCAB = F.load_vocab()


class Prose(unittest.TestCase):
    def reason(self, text):
        return P.reject_reason(text, VOCAB)

    def test_plain_paragraph_is_kept(self):
        self.assertIsNone(self.reason(PLAIN))

    def test_length_limits(self):
        self.assertEqual(self.reason("This is far too short to be used here."), "length")
        self.assertEqual(self.reason(" ".join([PLAIN] * 3)), "length")

    def test_code_urls_options_and_non_ascii_are_rejected(self):
        for bad in (
            PLAIN.replace("the server", "http://example.org"),
            PLAIN.replace("the server", "www.example.org"),
            PLAIN.replace("extra code", "open(path)"),
            PLAIN.replace("extra code", "the --verbose flag"),
            PLAIN.replace("extra code", "a file in /etc/hosts"),
            PLAIN.replace("extra code", "the setup.py file"),
            PLAIN.replace("extra code", "extra_code"),
            PLAIN.replace("people", "peöple"),
        ):
            self.assertIsNotNone(self.reason(bad), bad)

    def test_licence_text_is_rejected(self):
        bad = PLAIN.replace("nothing is left behind", "no warranty is given")
        self.assertEqual(self.reason(bad), "licence")

    def test_existing_errors_are_rejected_so_gold_stays_clean(self):
        for bad in (
            PLAIN.replace("the server", "the the server"),
            PLAIN.replace("record", "recrod"),
            PLAIN.replace("a small record", "an small record"),
        ):
            self.assertIsNotNone(self.reason(bad), bad)

    def test_a_fragment_is_rejected(self):
        self.assertIsNotNone(self.reason(PLAIN[4:]))
        self.assertIsNotNone(self.reason(PLAIN[:-1] + ":"))


class Blocks(unittest.TestCase):
    def test_wrapped_readme_paragraph_is_joined(self):
        text = "Title\n=====\n\nFirst line of text\nsecond line.\n\n    indented code\n\n- item\n"
        self.assertEqual(P.doc_blocks(text), ["First line of text second line."])

    def test_lists_tables_quotes_and_headings_are_skipped(self):
        for text in ("* a\n* b", "| a | b |", "> quoted", "# Heading", "1. first", ".. note::"):
            self.assertEqual(P.doc_blocks(text), [], text)

    def test_uneven_indent_is_skipped_but_a_first_line_indent_is_allowed(self):
        self.assertEqual(P.doc_blocks("Tag\n   its description."), [])
        self.assertEqual(
            P.doc_blocks("   Starts indented\nthen wraps."), ["Starts indented then wraps."]
        )

    def test_metadata_body_starts_after_the_headers(self):
        raw = "Metadata-Version: 2.1\nName: x\n\nBody text here.\n"
        self.assertEqual(P.metadata_body(raw).strip(), "Body text here.")

    def test_man_lines_are_paragraphs(self):
        text = "NAME\n       one line of prose.\n\tanother line."
        self.assertEqual(P.man_blocks(text), ["NAME", "one line of prose.", "another line."])


class Grouping(unittest.TestCase):
    def test_debian_and_wheel_names_of_one_project_share_a_group(self):
        self.assertEqual(P.group_name("python3-requests"), P.group_name("Requests"))
        self.assertEqual(P.group_name("typing_extensions"), P.group_name("typing-extensions"))
        self.assertEqual(P.group_name("git-man"), P.group_name("git"))
        self.assertEqual(P.group_name("gawk-doc"), "gawk")

    def test_excluded_file_names(self):
        for name in ("copyright", "COPYING.md", "LICENSE.txt", "changelog.gz", "NEWS.md.gz",
                     "changelog.Debian.gz", "AUTHORS.txt"):  # fmt: skip
            self.assertTrue(P.excluded_file(name), name)
        self.assertFalse(P.excluded_file("README.md.gz"))


def para(n, words):
    return {"text": words, "file": f"f{n}", "group": f"g{n}", "type": "man"}


class Dedupe(unittest.TestCase):
    def test_near_copies_are_dropped_and_different_text_is_kept(self):
        other = (
            "Gardens near the river stay wet for most of the spring, which means that planting "
            "has to wait until the soil can be worked by hand without sticking to the tools."
        )
        rows = [para(1, PLAIN), para(2, PLAIN.replace("disk", "drive")), para(3, other)]
        self.assertEqual([r["file"] for r in P.dedupe(rows)], ["f1", "f3"])

    def test_a_paragraph_contained_in_a_longer_one_is_a_duplicate(self):
        longer = PLAIN + " Another sentence follows here with a few more plain words in it."
        self.assertEqual(len(P.dedupe([para(1, PLAIN), para(2, longer)])), 1)


class Split(unittest.TestCase):
    def rows(self):
        types = ("man", "metadata", "doc")
        return [
            {"text": f"t{g}-{i}", "file": f"g{g}/f{i % 2}", "group": f"g{g}", "type": types[g % 3]}
            for g in range(300)
            for i in range(1 + g % 7)
        ]

    def test_no_group_or_file_is_shared_and_sizes_are_exact(self):
        ev, dev, train, dropped = P.split_pool(self.rows(), n_eval=150, n_dev=100, cap=4, seed=5)
        self.assertEqual((len(ev), len(dev)), (150, 100))
        for key in ("group", "file"):
            sets = [{r[key] for r in part} for part in (ev, dev, train)]
            self.assertFalse(sets[0] & sets[1] or sets[0] & sets[2] or sets[1] & sets[2], key)
        self.assertEqual(len(ev) + len(dev) + len(train) + len(dropped), len(self.rows()))

    def test_leftovers_of_a_held_out_group_are_dropped_and_the_cap_holds(self):
        ev, dev, _, dropped = P.split_pool(self.rows(), n_eval=150, n_dev=100, cap=4, seed=5)
        held = {r["group"] for r in ev} | {r["group"] for r in dev}
        self.assertTrue(all(r["group"] in held for r in dropped))
        for part in (ev, dev):
            self.assertLessEqual(max(sum(r["group"] == g for r in part) for g in held), 4)

    def test_seeded(self):
        a = P.split_pool(self.rows(), n_eval=150, n_dev=100, cap=4, seed=5)
        self.assertEqual(a, P.split_pool(self.rows(), n_eval=150, n_dev=100, cap=4, seed=5))


if __name__ == "__main__":
    unittest.main()
