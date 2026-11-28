"""Tests for error_injector_v2. All sentences are made up; no test reads a data file."""

import random
import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import data_filters as F
import error_injector_v2 as V
from clean_v1 import apply_gold
from schema import Example
from scoring import score_example

VOCAB = F.load_vocab()


def sites(kind, text):
    return V.FINDERS[kind](text, random.Random(1), VOCAB)  # noqa: S311


def corrupted(kind, text):
    return {text[: s.start] + s.corrupted + text[s.end :] for s in sites(kind, text)}


class Typo(unittest.TestCase):
    def test_result_is_never_a_word(self):
        text = "The server keeps a record of every request before closing the channel."
        for seed in range(40):
            for s in V.FINDERS["typo"](text, random.Random(seed), VOCAB):  # noqa: S311
                self.assertFalse(V.is_word(s.corrupted, VOCAB), s.corrupted)
                self.assertNotEqual(s.corrupted, text[s.start : s.end])

    def test_all_four_operations_are_used(self):
        rngs = map(random.Random, range(200))
        ops = Counter(V.typo_of("request", VOCAB, rng)[1] for rng in rngs)
        self.assertEqual(set(ops), {"swap", "drop", "insert", "replace"})


class Confusable(unittest.TestCase):
    def test_pairs(self):
        for text, wrong in (
            ("We keep their files here.", "We keep there files here."),
            ("We think there is a limit.", "We think their is a limit."),
            ("The tool prints its name.", "The tool prints it's name."),
            ("Now it's a simple step.", "Now its a simple step."),
            ("Check your settings first.", "Check you're settings first."),
            ("It needs more than one run.", "It needs more then one run."),
            ("If it fails, then stop.", "If it fails, than stop."),
            ("This can affect the result.", "This can effect the result."),
            ("This has no effect on output.", "This has no affect on output."),
            ("You may lose some data.", "You may loose some data."),
            ("We want to be sure.", "We want too be sure."),
            ("The list is too long.", "The list is to long."),
            ("A user whose name is new.", "A user who's name is new."),
        ):
            self.assertIn(wrong, corrupted("confusable", text), text)

    def test_swaps_that_could_stay_correct_are_skipped(self):
        for text in ("It reports its running total.", "They hope to effect change."):
            self.assertEqual(sites("confusable", text), [], text)


class Punctuation(unittest.TestCase):
    def test_contraction_and_possessive(self):
        self.assertIn("We dont stop.", corrupted("punctuation", "We don't stop."))
        self.assertIn(
            "It reads each users file.", corrupted("punctuation", "It reads each user's file.")
        )

    def test_comma_splice(self):
        got = corrupted("punctuation", "The tool reads the file. It is then closed.")
        self.assertIn("The tool reads the file, it is then closed.", got)

    def test_no_splice_after_an_abbreviation(self):
        self.assertEqual(sites("punctuation", "Files, logs, etc. It is all kept."), [])


class ArticlePreposition(unittest.TestCase):
    def test_article_and_preposition(self):
        self.assertIn("Use an file.", corrupted("article_prep", "Use a file."))
        self.assertIn("Use a option.", corrupted("article_prep", "Use an option."))
        self.assertIn(
            "It depends of the host.", corrupted("article_prep", "It depends on the host.")
        )


class Tense(unittest.TestCase):
    def test_needs_a_past_marker_in_the_same_sentence(self):
        for s in sites("tense", "The team added a flag. Last year was busy."):
            self.assertGreater(s.start, len("The team added a flag."))
        self.assertTrue(sites("tense", "In 2009 the team added a flag."))
        self.assertTrue(sites("tense", "Last year the format was changed."))

    def test_a_relative_clause_marker_is_not_enough(self):
        self.assertEqual(sites("tense", "The version released in 2009 was the first."), [])


class Agreement(unittest.TestCase):
    def test_each_of_them_is_left_alone(self):
        self.assertEqual(sites("agreement", "Each of them has a name."), [])
        self.assertIn("Now it are done.", corrupted("agreement", "Now it is done."))


class UnseenKinds(unittest.TestCase):
    def test_word_swap(self):
        self.assertIn("Open file the now.", corrupted("swap_words", "Open the file now."))

    def test_word_form(self):
        for text, wrong in (
            ("It prints information here.", "It prints informations here."),
            ("This is better for users.", "This is more better for users."),
            ("The page was written well.", "The page was writed well."),
        ):
            self.assertIn(wrong, corrupted("word_form", text))

    def test_they_are_not_among_the_training_kinds(self):
        self.assertFalse(set(V.UNSEEN_KINDS) & set(V.TRAIN_KINDS))
        self.assertEqual(set(V.CAPS), set(V.TRAIN_KINDS))
        self.assertAlmostEqual(sum(V.CAPS.values()), 1.0)


# a pool of made-up paragraphs with sites of every kind
SUBJECTS = ("parser", "server", "client", "reader", "writer", "monitor", "builder", "loader")


def paragraph(i):
    a, b = SUBJECTS[i % 8], SUBJECTS[(i // 8 + 3) % 8]
    return (
        f"The {a} keeps their records in a single folder and prints information about every "
        f"request. It is not hard to follow, and we don't hide anything from the people who "
        f"run it. In 2011 the {b} was changed so that each user's history depends on the "
        f"same format. This is better than the older approach number {i}."
    )


class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = [paragraph(i) for i in range(200)]
        cls.built, cls.stats = V.build_docs(cls.docs, extra=False, seed=5, vocab=VOCAB)

    def test_every_doc_is_built_and_30_percent_are_clean(self):
        self.assertEqual(len(self.built), 200)
        self.assertEqual(sum(not b.changes for b in self.built), 60)
        self.assertTrue(all(len(b.changes) <= 3 for b in self.built))

    def test_gold_rebuilds_the_source_and_originals_are_unique(self):
        for text, b in zip(self.docs, self.built, strict=True):
            self.assertEqual(apply_gold(b.document, b.changes), text)
            self.assertTrue(all(b.document.count(c["original"]) == 1 for c in b.changes))

    def test_real_scorer_gives_gold_one_and_empty_zero(self):
        import json

        for i, b in enumerate(self.built):
            ex = Example.from_dict(V.to_record(f"x-{i}", "train", "synthetic", b))
            self.assertEqual(score_example(ex, json.dumps({"changes": b.changes})).total, 1.0)
            empty = score_example(ex, '{"changes": []}').total
            self.assertEqual(empty, 0.0 if b.changes else 1.0)

    def test_caps_hold_over_the_build(self):
        counts = Counter(k for b in self.built for k in b.kinds)
        total = sum(counts.values())
        for kind, cap in V.CAPS.items():
            self.assertLessEqual(counts[kind] / total, cap + 1e-9, kind)
        self.assertFalse(set(counts) & set(V.UNSEEN_KINDS))

    def test_eval_build_uses_the_unseen_kinds_and_flags_them(self):
        built, _ = V.build_docs(self.docs[:120], extra=True, seed=5, vocab=VOCAB)
        counts = Counter(k for b in built for k in b.kinds)
        for kind in V.UNSEEN_KINDS:
            self.assertGreater(counts[kind], 0)
        for kind, cap in V.CAPS.items():
            self.assertLessEqual(counts[kind] / sum(counts.values()), cap + 1e-9, kind)
        for b in built:
            self.assertEqual(V.seen_kinds_only(b.kinds), not set(b.kinds) & set(V.UNSEEN_KINDS))

    def test_no_tense_caps_move_its_share_to_typo_and_agreement_only(self):
        caps = V.TRAIN_CAPS_NO_TENSE
        self.assertEqual((caps["tense"], caps["typo"], caps["agreement"]), (0.0, 0.30, 0.20))
        for kind in ("confusable", "doubled", "punctuation", "article_prep"):
            self.assertEqual(caps[kind], V.CAPS[kind])
        built, _ = V.build_docs(self.docs, extra=False, seed=5, vocab=VOCAB, caps=caps)
        counts = Counter(k for b in built for k in b.kinds)
        for kind, cap in caps.items():
            self.assertLessEqual(counts[kind] / sum(counts.values()), cap + 1e-9, kind)

    def test_eval_caps_drop_tense_and_stay_inside_every_stated_cap(self):
        caps = V.EVAL_CAPS_NO_TENSE
        self.assertEqual(caps, V.CAPS | {"tense": 0.0})
        built, _ = V.build_docs(self.docs[:120], extra=True, seed=5, vocab=VOCAB, caps=caps)
        counts = Counter(k for b in built for k in b.kinds)
        self.assertEqual(counts["tense"], 0)
        for kind, cap in V.CAPS.items():
            self.assertLessEqual(counts[kind] / sum(counts.values()), cap + 1e-9, kind)

    def test_eval_quotas_keep_each_unseen_kind_at_15_percent(self):
        quota = V._quotas(200, True, V.EVAL_CAPS_NO_TENSE)
        self.assertEqual(sum(quota.values()), 200)
        for kind in V.UNSEEN_KINDS:
            self.assertIn(quota[kind], range(30, 34))
        for kind, cap in V.CAPS.items():
            self.assertLessEqual(quota[kind], cap * 200, kind)

    def test_seeded(self):
        again, _ = V.build_docs(self.docs, extra=False, seed=5, vocab=VOCAB)
        self.assertEqual(again, self.built)

    def test_splice_gold_accepts_a_semicolon_too(self):
        import json

        done = 0
        for i, b in enumerate(self.built):
            alt = [dict(c) for c in b.changes]
            for kind, c in zip(b.kinds, alt, strict=True):
                if kind == "punctuation" and V.is_splice(c):
                    c["replacement"] = V.semicolon_fix(c["replacement"], c["original"])
                    done += 1
                    ex = Example.from_dict(V.to_record(f"x-{i}", "train", "synthetic", b))
                    self.assertEqual(score_example(ex, json.dumps({"changes": alt})).total, 1.0)
        self.assertGreater(done, 0)


if __name__ == "__main__":
    unittest.main()
