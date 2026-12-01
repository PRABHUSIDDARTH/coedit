"""Tests for error_injector_v3. All sentences are made up; no test reads a data file."""

import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import data_filters as F
import error_injector_v2 as V2
import error_injector_v3 as V3
from clean_v1 import apply_gold
from schema import Example
from scoring import score_example

VOCAB = F.load_vocab()

# kind -> (clean sentence, expected wrong sentence)
CASES = {
    "verb_s": ("When it returns early the loop ends.", "When it return early the loop ends."),
    "modal_form": ("The user can set a limit here.", "The user can sets a limit here."),
    "missing_to": ("We were able to read the data.", "We were able read the data."),
    "extra_apostrophe": ("Then the files are closed.", "Then the file's are closed."),
    "adverb_form": ("The index is automatically updated.", "The index is automatic updated."),
    "missing_article": ("The call returns a list of names.", "The call returns list of names."),
    "number_noun": ("It reads two files in order.", "It reads two file in order."),
    "pronoun_case": ("This allows them to wait.", "This allows they to wait."),
    "intro_comma": ("However, the cache stays.", "However the cache stays."),
    "relative_pronoun": ("Keep the file which is open.", "Keep the file who is open."),
}
# sentences where the changed text could be correct, so no site may be offered
SKIP = {
    "verb_s": ("It is important that it returns early.", "We let it run."),
    "modal_form": ("Put it in the can use side.", "In May use the new form."),
    "missing_to": ("She wants to use more of it.",),
    "extra_apostrophe": ("The files in that place stay.",),
    "adverb_form": ("The result is completely new.",),
    "missing_article": ("It has a few lines of text.", "It uses a key management service."),
    "number_noun": ("It needs two files systems.",),
    "pronoun_case": ("We saw them yesterday.",),
    "intro_comma": ("It works, however, the cache stays.",),
    "relative_pronoun": ("We know that is true.",),
}


def sites(kind, text):
    return V3.FINDERS[kind](text, random.Random(1), VOCAB)  # noqa: S311


def doc_for(kind, clean):
    return V2.build_one(clean, [sites(kind, clean)[0]])


class Kinds(unittest.TestCase):
    def test_split_is_the_registered_draw(self):
        order = (  # noqa: SIM905
            "missing_article number_noun verb_s modal_form missing_to pronoun_case intro_comma "
            "extra_apostrophe adverb_form relative_pronoun"
        ).split()
        drawn = random.Random(3).sample(order, 5)  # noqa: S311
        self.assertEqual(set(drawn), set(V3.NEWLY_SEEN))
        self.assertEqual(set(order) - set(drawn), set(V3.TRULY_UNSEEN))

    def test_new_names_do_not_reuse_v2_names(self):
        self.assertFalse(set(V3.NEW_KINDS) & set(V2.FINDERS))

    def test_each_kind_makes_the_expected_error(self):
        for kind, (clean, wrong) in CASES.items():
            with self.subTest(kind):
                s = sites(kind, clean)[0]
                self.assertEqual(clean[: s.start] + s.corrupted + clean[s.end :], wrong)

    def test_gold_scores_one_and_empty_scores_zero(self):
        for kind, (clean, wrong) in CASES.items():
            with self.subTest(kind):
                doc = doc_for(kind, clean)
                self.assertIsNotNone(doc)
                self.assertEqual(doc.document, wrong)
                self.assertEqual(apply_gold(doc.document, doc.changes), clean)
                ex = Example.from_dict(V3.to_record("t-1", "train", "test", doc))
                gold = json.dumps({"changes": doc.changes})
                self.assertEqual(score_example(ex, gold).total, 1.0)
                self.assertEqual(score_example(ex, '{"changes": []}').total, 0.0)

    def test_unsafe_sentences_are_skipped(self):
        for kind, texts in SKIP.items():
            for text in texts:
                with self.subTest(kind=kind, text=text):
                    self.assertEqual(sites(kind, text), [])

    def test_both_relative_pronouns_score_one(self):
        doc = doc_for("relative_pronoun", CASES["relative_pronoun"][0])
        ex = Example.from_dict(V3.to_record("t-1", "train", "test", doc))
        for word in ("which", "that"):
            change = dict(doc.changes[0])
            change["replacement"] = change["original"].replace("who", word)
            self.assertEqual(score_example(ex, json.dumps({"changes": [change]})).total, 1.0, word)


class DrawDoc(unittest.TestCase):
    def test_errors_stay_in_the_given_kinds_and_usage_is_counted(self):
        text = (
            "However, the user can set a limit here for the second run. After that long first "
            "step is over, this allows them to wait."
        )
        rng = random.Random(2)  # noqa: S311
        found = V3.sites_of(text, V3.TRULY_UNSEEN, rng, VOCAB)
        used: dict[str, int] = {}
        doc = V3.draw_doc(text, found, used, 2, rng)
        self.assertEqual(len(doc.changes), 2)
        self.assertTrue(set(doc.kinds) <= set(V3.TRULY_UNSEEN))
        self.assertEqual(sum(used.values()), 2)


if __name__ == "__main__":
    unittest.main()
