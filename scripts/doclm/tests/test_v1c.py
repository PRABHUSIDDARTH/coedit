"""Tests for the v1c clean pass and the pure parts of the LoRA training and dev check scripts.

Everything here uses made-up fixtures in a temp dir. Nothing reads a held-out file, and nothing
needs torch.
"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import clean_v1 as C
import dev_check as D
import train_lora as T
from schema import Example
from scoring import build_messages


def record(n, doc, changes=(), split="train", optional=()):
    rec = {
        "id": f"docllm-{split}-edit-{n:04d}",
        "task": "suggest_edits",
        "split": "train",
        "source": "programmatic",
        "input": {"document": doc},
        "reference": {
            "changes": [
                {"location": "sentence 1", "original": o, "replacement": r, "reason": why}
                for o, r, why in changes
            ]
        },
    }
    if optional:
        rec["checks"] = {"optional_edits": list(optional)}
    return rec


class ArticleRule(unittest.TestCase):
    def assert_bad(self, *texts):
        for t in texts:
            self.assertTrue(C.article_slips(t), t)

    def assert_fine(self, *texts):
        for t in texts:
            self.assertEqual(C.article_slips(t), [], t)

    def test_a_before_vowel_sound_number(self):
        self.assert_bad(
            "a 8 percent rise",
            "a 11 percent rise",
            "A 18-week plan",
            "a 83 percent rise",
            "a 850 seat hall",
            "a 8,000 dollar bill",
            "a 11,000 dollar bill",
        )

    def test_an_before_consonant_sound_number(self):
        self.assert_bad("an 7 percent rise", "an 12 day trip", "an 110 seat hall")

    def test_correct_number_articles(self):
        self.assert_fine(
            "an 8 percent rise",
            "an 11 percent rise",
            "an 80 page book",
            "a 7 percent rise",
            "a 110 seat hall",
            "a 180 minute show",
            "a 12 day trip",
        )

    def test_word_articles(self):
        self.assert_bad("a apple", "a hour", "an banana", "an user")

    def test_consonant_sound_vowel_words_are_fine(self):
        self.assert_fine(
            "a one day pass",
            "a once quiet town",
            "a unique idea",
            "a university",
            "a useful tip",
            "a usual day",
            "a European trip",
            "a utensil",
        )

    def test_an_before_vowel_sound_un_words_is_fine(self):
        self.assert_fine("an uninformed guess", "an unimportant detail", "an upbeat tune")

    def test_vowel_sound_consonant_words_are_fine(self):
        self.assert_fine("an hour", "an honest answer", "an heir", "an honor", "an MP3 player")

    def test_letter_a_as_a_name_is_not_an_article(self):
        self.assert_fine("Plan A is ready.", "Vitamin A and iron.")


class GoldAndStyle(unittest.TestCase):
    def test_apply_gold_uses_positions_in_the_original_document(self):
        # a sequential str.replace would let the first replacement create a second match
        doc = "teh cat saw the the dog."
        changes = [
            {"original": "teh", "replacement": "the"},
            {"original": "the the", "replacement": "the"},
        ]
        self.assertEqual(C.apply_gold(doc, changes), "the cat saw the dog.")

    def test_apply_gold_refuses_missing_or_repeated_originals(self):
        for doc, orig in (("abc", "zzz"), ("on on on on", "on on")):
            with self.assertRaises(ValueError):
                C.apply_gold(doc, [{"original": orig, "replacement": "x"}])

    def test_left_over_style_phrases(self):
        self.assertEqual(C.style_leftovers("A large number of people came."), ["a large number of"])
        self.assertEqual(
            C.style_leftovers("We commence in order to win."), ["commence", "in order to"]
        )
        self.assertEqual(C.style_leftovers("The commencement was long."), [])

    def test_every_injector_phrase_is_checked(self):
        import error_injector as E

        for rule in E._STYLE_RULES:
            self.assertIn(rule.wordy, C.STYLE_PHRASES)

    def test_inflections_are_counted_but_are_not_hits(self):
        text = "They commenced and utilized it."
        self.assertEqual(C.style_leftovers(text), [])
        self.assertEqual(sorted(C.style_inflections(text)), ["commenced", "utilized"])


class RuleHits(unittest.TestCase):
    def test_listed_id(self):
        rec = record(602, "It is fine.")
        self.assertIn("a_doubtful_tense_id", C.rule_hits(rec))

    def test_slip_and_style_are_judged_on_the_corrected_text(self):
        fixed = record(1, "A large number of us came.", [("A large number of", "Many", "style")])
        self.assertEqual(C.rule_hits(fixed), {})
        kept = record(2, "We got a 11 percent rise and and left.", [("and and", "and", "x")])
        self.assertEqual(list(C.rule_hits(kept)), ["b_article_slip"])

    def test_rule_d_candidates_are_only_counted(self):
        doc = "On May 1, 2020, it opened. Last week, the pool is closed."
        rec = record(3, doc, [("is closed", "was closed", "Tense")])
        self.assertTrue(C.rule_d_candidate(rec, ["tense"]))
        self.assertFalse(C.rule_d_candidate(rec, ["typo"]))
        self.assertEqual(C.rule_hits(rec), {})


def make_source(root: Path, n_train=6, n_dev=3) -> Path:
    src = root / "v1"
    src.mkdir()
    for split, n in (("train", n_train), ("dev", n_dev)):
        recs, metas, chats = [], [], []
        for i in range(1, n + 1):
            if i == 1:
                rec = record(i, "Residents, we got a 11 percent rise.", split=split)
                kinds = []
            elif i == 2:
                rec = record(i, "Dear Residents, all is well.", split=split)
                kinds = []
            else:
                rec = record(i, f"Note {i} is is here.", [("is is", "is", "x")], split=split)
                kinds = ["doubled"]
            recs.append(rec)
            metas.append({"id": rec["id"], "error_kinds": kinds})
            msgs = build_messages(Example.from_dict(rec))
            reply = json.dumps({"changes": rec["reference"]["changes"]})
            chats.append(
                {"id": rec["id"], "messages": [*msgs, {"role": "assistant", "content": reply}]}
            )
        for suffix, rows in ((".jsonl", recs), (".meta.jsonl", metas), (".chat.jsonl", chats)):
            # unusual spacing on purpose: kept lines must be copied byte for byte
            text = "".join(json.dumps(r, separators=(", ", " :  ")) + "\n" for r in rows)
            (src / (split + suffix)).write_text(text, encoding="utf-8")
    return src


class RunClean(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.src = make_source(self.root)
        self.out = self.root / "v1c"

    def test_drops_the_same_ids_from_all_three_files_and_keeps_bytes(self):
        report = C.run_clean(self.src, self.out, min_train=1, required_ids=())
        for split in ("train", "dev"):
            for suffix in (".jsonl", ".meta.jsonl", ".chat.jsonl"):
                before = (self.src / (split + suffix)).read_bytes().splitlines(keepends=True)
                after = (self.out / (split + suffix)).read_bytes().splitlines(keepends=True)
                self.assertEqual(after, before[1:])
        self.assertEqual(report["left"], {"train": 5, "dev": 2})
        self.assertEqual(report["dropped"]["by_rule_non_exclusive"]["b_article_slip"], 2)
        self.assertEqual(report["dropped"]["total"], 2)
        self.assertEqual(report["status"], "ok")

    def test_shares(self):
        report = C.run_clean(self.src, self.out, min_train=1, required_ids=())
        train = report["splits"]["train"]
        self.assertEqual(train["error_kind_counts"]["doubled"], 4)
        self.assertEqual(train["error_kind_share"]["doubled"], 1.0)
        self.assertEqual(train["empty_changes_share"], 0.2)
        self.assertEqual(train["residents_opener_share"], 0.2)

    def test_sha256sums_covers_every_other_file(self):
        C.run_clean(self.src, self.out, min_train=1, required_ids=())
        lines = (self.out / "SHA256SUMS").read_text().splitlines()
        names = sorted(line.split("  ")[1] for line in lines)
        self.assertEqual(
            names, sorted(p.name for p in self.out.iterdir() if p.name != "SHA256SUMS")
        )
        self.assertIn("CLEAN_REPORT.json", names)
        for line in lines:
            digest, name = line.split("  ")
            self.assertEqual(hashlib.sha256((self.out / name).read_bytes()).hexdigest(), digest)

    def test_source_is_untouched_and_a_finished_folder_is_refused(self):
        before = {p.name: p.read_bytes() for p in self.src.iterdir()}
        C.run_clean(self.src, self.out, min_train=1, required_ids=())
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.src.iterdir()})
        with self.assertRaises(C.Refused):
            C.run_clean(self.src, self.out, min_train=1, required_ids=())
        with self.assertRaises(C.Refused):
            C.run_clean(self.src, self.src, min_train=1, required_ids=())

    def test_too_few_train_examples_is_a_stop(self):
        report = C.run_clean(self.src, self.out, min_train=900, required_ids=())
        self.assertEqual(report["status"], "stop_train_below_minimum")

    def test_a_required_id_that_is_missing_is_an_error(self):
        with self.assertRaises(ValueError):
            C.run_clean(self.src, self.out, min_train=1, required_ids=("docllm-train-edit-9999",))


class TrainHelpers(unittest.TestCase):
    def test_prompt_completion_split(self):
        rec = record(1, "Hi.")
        msgs = build_messages(Example.from_dict(rec))
        answer = {"role": "assistant", "content": '{"changes": []}'}
        row = T.to_prompt_completion({"id": rec["id"], "messages": [*msgs, answer]}, rec)
        self.assertEqual(row, {"prompt": msgs, "completion": [answer]})

    def test_prompt_must_match_what_evaluation_sends(self):
        rec = record(1, "Hi.")
        msgs = build_messages(Example.from_dict(rec))
        msgs[1] = {"role": "user", "content": "something else"}
        chat = {"id": rec["id"], "messages": [*msgs, {"role": "assistant", "content": "{}"}]}
        with self.assertRaises(ValueError):
            T.to_prompt_completion(chat, rec)

    def test_step_plan(self):
        # 1165 rows, batch 8 -> 146 micro batches, accum 2 -> 73 updates per epoch
        self.assertEqual(T.step_plan(1165, 8, 2, 2), (146, 8))

    def test_eval_points_include_the_final_step(self):
        self.assertEqual(T.eval_points(146, 50), [50, 100, 146])
        self.assertEqual(T.eval_points(150, 50), [50, 100, 150])

    def test_estimate(self):
        self.assertEqual(T.estimate_seconds(146, 2.0, 3, 10.0), 322.0)

    def test_last_complete_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(T.last_checkpoint(Path(d)))
            for step, complete in ((50, True), (100, True), (150, False)):
                ck = Path(d) / f"checkpoint-{step}"
                ck.mkdir()
                if complete:
                    (ck / "trainer_state.json").write_text("{}")
            self.assertEqual(T.last_checkpoint(Path(d)).name, "checkpoint-100")


class DevMetrics(unittest.TestCase):
    def test_table(self):
        empty = Example.from_dict(record(1, "All good."))
        edit = Example.from_dict(record(2, "It is is fine.", [("is is", "is", "x")]))
        gold = json.dumps({"changes": edit.to_dict()["reference"]["changes"]})
        rows = [
            (empty, '{"changes": []}', False),
            (edit, gold, False),
            (empty, '{"wrong": 1}', False),
            (edit, "```json\n" + gold + "\n```", True),
        ]
        m = D.metrics(rows)
        self.assertEqual(m["n"], 4)
        self.assertEqual(m["json_parse_rate"], 0.75)
        self.assertEqual(m["schema_valid_rate"], 0.5)
        self.assertEqual(m["mean_score"], 0.5)
        self.assertEqual((m["n_empty_gold"], m["mean_score_empty_gold"]), (2, 0.5))
        self.assertEqual((m["n_with_changes"], m["mean_score_with_changes"]), (2, 0.5))
        self.assertEqual(m["hit_max_new_tokens"], 1)


if __name__ == "__main__":
    unittest.main()
