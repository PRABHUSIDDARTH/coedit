"""Tests for eval3_run's aggregation and adoption rule. All data is made up."""

import argparse
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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


class EndToEnd(unittest.TestCase):
    """The three commands with a fake model that always answers with an empty list."""

    def test_set_heldout_and_verdict(self):
        records = [
            {"id": e.id, "task": e.task, "split": "train", "source": "test", "input": e.input,
             "reference": e.reference}
            for e in EXAMPLES
        ]  # fmt: skip
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / "made.jsonl"
            data.write_text("".join(json.dumps(r) + "\n" for r in records))
            meta = root / "made.meta.jsonl"
            meta.write_text("".join(json.dumps(m) + "\n" for m in META))
            hashes = root / "HASH.txt"
            hashes.write_text(
                "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                        for p in (data, meta))
            )  # fmt: skip
            saved = root / "v2.jsonl"
            saved.write_text(
                "".join(json.dumps({"id": e.id, **GOOD[e.id]}) + "\n" for e in EXAMPLES)
            )
            fake = lambda *_a, **_k: ('{"changes": []}', 5, False)
            select = lambda _name: contextlib.nullcontext()
            paths = {k: Path("unused") for k in
                     ("model", "v1c_adapter", "v2_adapter", "v3_adapter")}  # fmt: skip
            with (
                mock.patch.object(E, "_committed", return_value=True),
                mock.patch.object(E, "_gpu"),
                mock.patch.object(E, "_git", return_value="abc"),
                mock.patch.object(E, "load_four", return_value=(select, None, None)),
                mock.patch.object(E, "hash_matches", return_value=True),
                mock.patch.object(E.dev_check, "load_models", return_value=(None, None)),
                mock.patch.object(E.dev_check, "generate", fake),
                contextlib.redirect_stdout(io.StringIO()) as shown,
            ):
                for name in ("eval3", "eval2"):
                    args = argparse.Namespace(
                        name=name, data=data, hash_file=hashes, out_dir=root / name, **paths
                    )
                    self.assertEqual(E.run_set(args), 0)
                    self.assertEqual(E.run_set(args), 2)  # a finished report is kept
                args = argparse.Namespace(
                    data=data, v2_outputs=saved, out_dir=root / "held", **paths
                )
                with mock.patch.object(E, "HELDOUT_V2", {"overall": 1.0, "suggest_edits": 1.0}):
                    self.assertEqual(E.run_heldout(args), 0)
                    args = argparse.Namespace(
                        eval3=root / "eval3", eval2=root / "eval2", heldout=root / "held",
                        out=root / "VERDICT.txt",
                    )  # fmt: skip
                    self.assertEqual(E.run_verdict(args), 0)
            self.assertIn("DO NOT ADOPT", (root / "VERDICT.txt").read_text())
            reports = shown.getvalue()
            self.assertNotIn("eror", reports)
            self.assertNotIn("t-1", reports)


class MixedMeta(unittest.TestCase):
    def test_a_set_with_group_fields_on_only_some_rows_has_no_such_groups(self):
        meta = [{k: v for k, v in m.items() if k != "kind_group" or i > 1}
                for i, m in enumerate(META)]  # fmt: skip
        self.assertEqual(list(E.groups_of(EXAMPLES, meta)), ["all", "clean", "with errors"])


class FakeSwitch:
    """A model whose reply depends on which adapter is active. `broken` names one fault."""

    def __init__(self, broken=None):
        self.broken, self.active, self.four = broken, "v1c", False

    def select(self, name):
        if name != "base":
            self.active = name
        previous, current = self.active, "base" if name == "base" else self.active

        @contextlib.contextmanager
        def context():
            self.current = current
            yield
            self.active = previous

        return context()

    def generate(self, _model, _tok, ex):
        who = self.current
        if who == "v3":
            who = "v2" if self.broken != "v3_differs" else "other"
        if self.broken == "fourth_changes" and self.four and who == "v1c":
            who = "changed"
        if self.broken == "no_switch":
            who = "same"
        return f'{{"changes": [], "by": "{who}-{ex.id}"}}', 5, False


class Smoke(unittest.TestCase):
    def run_smoke(self, broken=None, name="dev.jsonl", listed=True):
        records = [
            {"id": e.id, "task": e.task, "split": "train", "source": "test", "input": e.input,
             "reference": e.reference}
            for e in EXAMPLES
        ]  # fmt: skip
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / name
            data.write_text("".join(json.dumps(r) + "\n" for r in records))
            (root / name.replace(".jsonl", ".meta.jsonl")).write_text(
                "".join(json.dumps(m) + "\n" for m in META)
            )
            digest = hashlib.sha256(data.read_bytes()).hexdigest() if listed else "0" * 64
            (root / "SHA256SUMS").write_text(f"{digest}  dev.jsonl\n")
            fake = FakeSwitch(broken)

            def add(*_a):
                fake.four = True
                return fake.select

            args = argparse.Namespace(
                data=data, model=Path("unused"), v1c_adapter=Path("unused"),
                v2_adapter=Path("unused"), out_dir=root / "out",
            )  # fmt: skip
            with (
                mock.patch.object(E, "_gpu"),
                mock.patch.object(E, "_git", return_value="abc"),
                mock.patch.object(E, "load_three", return_value=(fake.select, None, None)),
                mock.patch.object(E, "add_v3", add),
                mock.patch.object(E.dev_check, "generate", fake.generate),
                contextlib.redirect_stdout(io.StringIO()) as shown,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                code = E.run_smoke(args)
                again = E.run_smoke(args) if code == 0 else None
            return code, shown.getvalue(), again

    def test_a_working_switch_passes_and_the_folder_is_not_reused(self):
        code, shown, again = self.run_smoke()
        self.assertEqual(code, 0, shown)
        self.assertIn("SMOKE PASS", shown)
        self.assertEqual(again, 2)  # saved replies would hide a later failure
        self.assertNotIn("eror", shown)
        self.assertNotIn("t-1", shown)

    def test_each_fault_fails(self):
        for broken in ("v3_differs", "fourth_changes", "no_switch"):
            with self.subTest(broken=broken):
                code, shown, _ = self.run_smoke(broken)
                self.assertEqual(code, 6, shown)
                self.assertIn("SMOKE FAIL", shown)

    def test_only_the_listed_dev_file_is_accepted(self):
        for name, listed in (("eval3.jsonl", True), ("eval2.jsonl", True), ("dev.jsonl", False)):
            with self.subTest(name=name, listed=listed):
                self.assertEqual(self.run_smoke(name=name, listed=listed)[0], 2)


if __name__ == "__main__":
    unittest.main()
