"""docLM data build, fixes after dry run 2: summary filters, style rules, windows, error mix.

Model-free: fixed strings only, no server, no network. The held-out file is never read here.
"""

from __future__ import annotations

import random
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import build_data as B
import data_filters as F
import data_topics as T
import error_injector as E


def rng(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 (seeded test data, not security)


NO_FACTS = F.Facts((), (), ())
SOURCE = (
    "On March 14, 2022, the library opened again. About 1,200 people came, 35 percent of them "
    "children, and 12% joined. Repairs cost 3.5 million. " + "More words follow here. " * 10
)


def problems(summary: str, source: str = SOURCE) -> list[str]:
    return F.candidate_problems(summary, source, 60, NO_FACTS).problems


class PromptLeakageTests(unittest.TestCase):
    def test_each_phrase_is_rejected_in_any_case(self) -> None:
        for phrase in ("untrusted", "the source", "the document", "the text above", "the passage"):
            for form in (phrase, phrase.upper(), phrase.capitalize()):
                text = f"As {form} says, the library opened."
                self.assertIn("prompt_leakage", problems(text), form)

    def test_longer_words_that_share_a_prefix_are_not_flagged(self) -> None:
        for text in ("She watched the documentary.", "People walked along the passageway."):
            self.assertEqual(problems(text), [], text)

    def test_ordinary_summary_is_not_flagged(self) -> None:
        self.assertEqual(problems("The library opened again and many people came."), [])


class WordCountNoteTests(unittest.TestCase):
    def test_notes_and_parentheticals_with_digits_are_rejected(self) -> None:
        for text in (
            "The library opened again. (50 words)",
            "The library opened again (35%) to all.",
            "The library opened again. (word count: fifty)",
            "The library opened again. (Fifty words)",
            "The library opened again. [50 words]",
            "The library opened again. Word count: 50.",
            "The library opened again. - 50 words.",
            "The library opened again. 50 words.",
        ):
            self.assertIn("word_count_note", problems(text), text)

    def test_plain_parenthetical_and_real_sentences_pass(self) -> None:
        for text in (
            "The library (on the corner) opened again.",
            "The library opened again (in other words, it is back).",
            "The library is back (in other words).",
            "Children at the library learned 12 words.",
        ):
            self.assertNotIn("word_count_note", problems(text), text)


class UngroundedNumberTests(unittest.TestCase):
    def verdict(self, summary: str) -> F.CandidateVerdict:
        return F.candidate_problems(summary, SOURCE, 60, NO_FACTS)

    def test_invented_number_is_rejected_and_listed(self) -> None:
        v = self.verdict("About 900 people came to the library in 2022.")
        self.assertIn("ungrounded_number", v.problems)
        self.assertEqual(v.ungrounded, ["900"])

    def test_percent_sign_and_word_are_equal_both_ways(self) -> None:
        for text in (
            "Of those, 35% were children and 12 percent joined.",
            "Of those, 35 percent were children and 12 per cent joined.",
            "A 35-percent share were children.",
        ):
            self.assertNotIn("ungrounded_number", self.verdict(text).problems, text)

    def test_a_percentage_is_not_grounded_by_a_plain_number_or_the_reverse(self) -> None:
        self.assertEqual(self.verdict("Then 14% joined.").ungrounded, ["14%"])
        self.assertEqual(self.verdict("Then 35 children joined.").ungrounded, ["35"])
        self.assertIn("ungrounded_number", self.verdict("Then 36% joined.").problems)

    def test_date_parts_commas_ordinals_and_decimals_are_grounded(self) -> None:
        text = "On 14th March 2022, 1200 people saw the 3.5 million repair."
        self.assertEqual(self.verdict(text).ungrounded, [])
        self.assertEqual(self.verdict("Repairs cost 3.6 million.").ungrounded, ["3.6"])


class RejectTableZeroTests(unittest.TestCase):
    def test_every_candidate_filter_is_listed_even_when_it_never_fired(self) -> None:
        table = B.reject_table([{"candidates": [{"problems": [], "scorer_pass": True}]}])
        counts = table["any_reason_(non-exclusive)"]
        self.assertEqual(set(counts), set(F.CANDIDATE_FILTERS))
        for name in ("prompt_leakage", "word_count_note", "ungrounded_number"):
            self.assertEqual(counts[name], 0)


class StyleRuleTests(unittest.TestCase):
    def sites(self, text: str) -> list[str]:
        return [s.corrupted.lower() for s in E.find_style(text, rng(0), frozenset())]

    def test_the_now_rule_is_gone(self) -> None:
        for text in ("As of now it is open.", "Come right now.", "The shop is open now."):
            self.assertEqual(self.sites(text), [], text)
        self.assertNotIn("at this point in time", [r.wordy for r in E._STYLE_RULES])

    def test_fixed_phrases_are_left_alone(self) -> None:
        for text in (
            # because
            "It matters, just because the town cares.",
            # to use
            "We put the old room to use.",
            "They plan to use up the paint.",
            # to start
            "It is good to start with soup.",
            "We had to start over.",
            "We want to start off well.",
            # before
            "She spoke before the council.",
            "He sang before a live audience.",
            # after
            "Please look after the plants.",
            "The hall was named after the mayor.",
            "They named the hall after the mayor.",
            "One after the other they left.",
            "It works after a while.",
            "He takes after the owner.",
            # many
            "How many people came?",
            "There were so many visitors.",
            "Too many cars were parked.",
            "Bring as many bags as you can.",
            "There are as many cats as dogs.",
            "Many thanks to all.",
            "It helps in many ways.",
            "The many volunteers were happy.",
            "A great many people came.",
            # every day / week / month
            "It is open every day of the week.",
            "Every day brings a surprise.",
            "Each and every day matters.",
            "A fee applies for every day late.",
            "We meet once every month.",
            "It runs twice each week.",
            "Read every month's newsletter.",
            "At the end of every week we rest.",
            "We open every day and every night.",
        ):
            self.assertEqual(self.sites(text), [], text)

    def test_the_ordinary_uses_still_match(self) -> None:
        cases = {
            "We left because it rained.": "due to the fact that",
            "They want to use the room.": "utilize",
            "We plan to start the work.": "commence",
            "Arrive before the show.": "prior to",
            "We rested after the walk.": "subsequent to",
            "The town has many gardens.": "a large number of",
            "I walk there every day.": "on a daily basis",
            "We meet every week at noon.": "on a weekly basis",
            "Each month, the group meets.": "on a monthly basis",
        }
        for text, wordy in cases.items():
            self.assertEqual(self.sites(text), [wordy], text)


LONG = "the town library opened a second quiet reading room for all of the local families here"


def sentence(first: str) -> str:
    return f"{first} {LONG}."


class WindowTests(unittest.TestCase):
    def test_windows_never_start_with_a_pronoun_or_deictic(self) -> None:
        openers = ("He", "She", "They", "It", "This", "That", "These", "Those", "There")
        for opener in (*openers, "It's", "There's", "They're", '"This'):
            text = " ".join([sentence("Today"), sentence(opener), sentence("Soon")] * 2)
            windows = B.window_order(text, rng(0))
            self.assertTrue(windows, opener)
            for w in windows:
                self.assertFalse(w.startswith(opener + " "), (opener, w))

    def test_words_that_only_begin_like_an_opener_are_allowed(self) -> None:
        text = " ".join(sentence(w) for w in ("Theirs", "Items", "Hence"))
        self.assertEqual(B.window_order(text, rng(0)), [text])

    def test_windows_starting_at_the_first_sentence_come_first(self) -> None:
        sents = [sentence(f"Day{c}") for c in "ABCDEF"]
        text = " ".join(sents)
        for seed in range(20):
            order = B.window_order(text, rng(seed))
            lead = [w.startswith(sents[0]) for w in order]
            self.assertTrue(lead[0])
            self.assertEqual(lead, sorted(lead, reverse=True), seed)
            self.assertIn(False, lead)  # later starts remain as a fallback

    def test_no_window_when_every_start_is_a_pronoun(self) -> None:
        text = " ".join([sentence("It")] * 4)
        self.assertEqual(B.window_order(text, rng(0)), [])

    def test_built_example_starts_at_the_first_sentence_when_it_can(self) -> None:
        sents = [sentence(w) for w in ("First", "Second", "Third", "Fourth", "Fifth")]
        passage = {"passage_id": "p", "topic": "t", "generation": {}, "text": " ".join(sents)}
        vocab = frozenset(f"{LONG} first second third fourth fifth".split())
        for seed in range(10):
            built = B.build_edit_example(passage, "none", 1, rng(seed), vocab, "r")
            self.assertTrue(built[0].input["document"].startswith(sents[0]), seed)


# many agreement, doubled and typo sites; one past-anchored sentence for tense
RICH = (
    "Visitors came to the harbour museum because entry stayed free. Last year, the museum opened another "
    "gallery for the public. They are proud of the quiet reading corner beside the entrance. "
    "These rooms are suitable for children and grandparents. Volunteers prepare detailed "
    "labels for every exhibit inside."
)
NO_OTHER_SITES = "Visitors enjoy harbour walks, museum galleries, quiet corners."


class ErrorMixTests(unittest.TestCase):
    VOCAB = frozenset(w.strip(".,").lower() for w in RICH.split())

    def test_max_typos_keeps_the_running_share_at_or_below_half(self) -> None:
        self.assertEqual(E.TYPO_CAP, 0.5)
        self.assertEqual(E.max_typos(Counter(), 1), 0)
        self.assertEqual(E.max_typos(Counter(), 2), 1)
        self.assertEqual(E.max_typos(Counter({"typo": 1, "doubled": 1}), 2), 1)
        self.assertEqual(E.max_typos(Counter({"doubled": 3}), 1), 1)
        self.assertEqual(E.max_typos(Counter({"typo": 2, "doubled": 2}), 1), 0)
        # style is optional, not an injected error: it does not make room for typos
        self.assertEqual(E.max_typos(Counter({"style": 9}), 1), 0)

    def test_plan_sites_never_exceeds_the_typo_budget(self) -> None:
        for seed in range(30):
            sites = E.plan_sites(RICH, ["typo", "typo", "typo"], rng(seed), self.VOCAB, 1)
            self.assertIsNotNone(sites)
            self.assertLessEqual(sum(s.kind == "typo" for s in sites), 1, seed)
        none = E.plan_sites(RICH, ["typo", "typo"], rng(0), self.VOCAB, 0)
        self.assertEqual([s.kind for s in none if s.kind == "typo"], [])

    def test_fallback_is_not_biased_to_typos(self) -> None:
        """RICH has no 'agreement' site once its agreement sentences go: fallbacks must vary."""
        text = "Visitors admire detailed harbour paintings. Volunteers prepare careful labels."
        vocab = frozenset(w.strip(".,").lower() for w in text.split())
        got = Counter(E.plan_sites(text, ["agreement"], rng(s), vocab)[0].kind for s in range(200))
        self.assertGreater(got["doubled"], 0)
        self.assertGreater(got["typo"], 0)

    def test_other_kinds_are_weighted_at_least_as_high_as_typo(self) -> None:
        w = E.KIND_WEIGHTS
        self.assertEqual(set(w), set(E.ERROR_KINDS))
        self.assertGreater(w["agreement"], w["typo"])
        self.assertGreater(w["tense"], w["typo"])
        self.assertGreaterEqual(w["doubled"], w["typo"])
        first = Counter(E.weighted_kinds(rng(s))[0] for s in range(3000))
        self.assertGreater(first["tense"], first["typo"])
        self.assertEqual(sorted(E.weighted_kinds(rng(0))), sorted(E.ERROR_KINDS))

    def test_a_whole_build_stays_at_or_below_the_cap(self) -> None:
        # typo weighted far above everything else: only the cap can hold it at half
        heavy = {"typo": 1000, "agreement": 1, "doubled": 1, "tense": 1}
        passages = [
            {"passage_id": f"p{i}", "topic": "t", "generation": {}, "text": RICH} for i in range(40)
        ]
        for seed in range(8):
            with mock.patch.object(E, "KIND_WEIGHTS", heavy):
                edits, tried = B.build_edits(passages, 30, rng(seed), self.VOCAB, "r")
            self.assertEqual(len(edits), 30, seed)
            self.assertGreaterEqual(tried, 30)
            mix = B.error_mix([m for _, m in edits])
            self.assertLessEqual(mix["share"]["typo"], 0.5, (seed, mix))
            self.assertTrue(mix["typo_within_cap"])
            self.assertGreater(mix["counts"]["typo"], 0)

    def test_error_mix_leaves_style_out_and_lists_every_kind(self) -> None:
        mix = B.error_mix([{"error_kinds": ["typo", "doubled", "style"]}, {"error_kinds": []}])
        self.assertEqual(mix["injected_errors"], 2)
        self.assertEqual(mix["counts"], {"typo": 1, "agreement": 0, "doubled": 1, "tense": 0})
        self.assertEqual(mix["share"]["typo"], 0.5)
        self.assertEqual((mix["typo_cap"], mix["optional_style_edits"]), (0.5, 1))
        empty = B.error_mix([])
        self.assertEqual((empty["injected_errors"], empty["share"]["typo"]), (0, 0.0))


class TenseAnchorPromptTests(unittest.TestCase):
    def test_a_share_of_the_plan_asks_for_a_past_anchor(self) -> None:
        plan = T.passage_plan(200, 3)
        share = sum(spec.anchor is not None for _, _, spec in plan) / len(plan)
        self.assertTrue(0.35 <= share <= 0.65, share)
        self.assertEqual(plan, T.passage_plan(200, 3))

    def test_prompt_asks_for_the_anchor_only_when_planned(self) -> None:
        for topic, genre, spec in T.passage_plan(40, 3):
            text = T.passage_prompt(topic, genre, spec)[0]["content"]
            if spec.anchor:
                self.assertIn(f'"{spec.anchor},"', text)
                self.assertIn("past tense", text)
            else:
                self.assertNotIn("past tense", text)

    def test_every_anchor_gives_the_injector_a_tense_site_and_adds_no_fact(self) -> None:
        for anchor in T.PAST_ANCHORS:
            text = f"{anchor}, the club opened a second room."
            self.assertEqual(len(E.find_tense(text, rng(0), frozenset())), 1, anchor)
            self.assertFalse(any(c.isdigit() for c in anchor), anchor)
            self.assertEqual(F.extract_facts(text, frozenset({"last", "yesterday"})).all(), [])

    def test_anchor_is_not_a_required_fact(self) -> None:
        spec = T.FactSpec("Maya Ortiz", "March 1, 2020", 40, 12, "Last year")
        self.assertNotIn("Last year", spec.phrases())


if __name__ == "__main__":
    unittest.main()
