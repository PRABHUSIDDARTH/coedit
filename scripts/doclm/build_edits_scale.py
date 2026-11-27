#!/usr/bin/env python3
"""docLM data build at scale: suggest_edits only. Design: docs/doclm/DATA_BUILD.md section 10.

Same passage prompt, filters, error injector and gates as build_data.py. It adds a topic-level
train/dev split, a near-duplicate passage filter, resume from a passage log, stop conditions and
hashed outputs. Summarize is NOT built here: its labels need human review first.

Checkpoint: every generated passage is appended to <out>/passages.jsonl. Everything else is a pure
function of that log and the seed, so a restart replays the log and carries on with the next call.
The dev split is for training-time validation. It is NOT the frozen held-out set.

  python3 scripts/doclm/build_edits_scale.py --out ~/doclm-data/v1 --probe 50   # throughput probe
  python3 scripts/doclm/build_edits_scale.py --out ~/doclm-data/v1              # build or resume

Exit 0 = finished (or probe done), 2 = refused to start, 3 = stopped (see <out>/stopped.json).
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import math
import os
import random
import statistics
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_data as B
import check_overlap
import data_filters as F
import data_topics as T
import export_review_sheet as X
from schema import Example, write_jsonl
from scoring import _apply, _find_span

HERE = Path(__file__).resolve().parent
SPLIT_NAMES = ("train", "dev")
DEV_TOPICS = 8
USED_SEEDS = frozenset({1, 2, 3, 4, 5})  # the earlier dry runs
NONE_SHARE = 0.3
NEAR_DUP_THRESHOLD = 0.5
CHUNK = 100  # passages between progress lines and mid-run stop checks
MID_RUN_MIN_EXAMPLES = 200  # shares of a smaller set are too noisy to stop on
MAX_TYPO_SHARE, MAX_KIND_SHARE = 0.5, 0.6
NONE_RANGE = (0.25, 0.35)
CODE_FILES = (
    "build_edits_scale.py", "build_data.py", "data_filters.py", "data_topics.py",
    "error_injector.py", "export_review_sheet.py", "scoring.py", "schema.py",
    "data_wordlist_extra.txt",
)  # fmt: skip

Generate = Callable[[str, str, str, T.FactSpec], dict[str, Any]]


# --------------------------------------------------------------------------- split design


def split_topics(seed: int) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(train topics, dev topics): a seeded shuffle, the first DEV_TOPICS go to dev."""
    order = list(T.TOPICS)
    random.Random(f"topic-split:{seed}").shuffle(order)  # noqa: S311 (data split)
    return tuple(order[DEV_TOPICS:]), tuple(order[:DEV_TOPICS])


def plan_seeds(seed: int) -> dict[str, int]:
    return {"train": seed * 10 + 1, "dev": seed * 10 + 2}


def split_plan(split: str, seed: int, n: int) -> list[tuple[str, str, T.FactSpec]]:
    topics = split_topics(seed)[SPLIT_NAMES.index(split)]
    return T.passage_plan(n, plan_seeds(seed)[split], topics)


# --------------------------------------------------------------------------- near duplicates


class NgramIndex:
    """Inverted index of word 5-grams over kept passages. Overlap of two passages = shared
    5-grams / size of the SMALLER 5-gram set, so a passage contained in another scores 1.0."""

    def __init__(self) -> None:
        self.sizes: list[int] = []
        self.postings: dict[tuple[str, ...], list[int]] = {}

    def max_overlap(self, text: str) -> float:
        grams = check_overlap.ngrams(text)
        shared = Counter(i for g in grams for i in self.postings.get(g, ()))
        return max((n / min(len(grams), self.sizes[i]) for i, n in shared.items()), default=0.0)

    def is_near_duplicate(self, text: str) -> bool:
        return self.max_overlap(text) > NEAR_DUP_THRESHOLD

    def add(self, text: str) -> None:
        grams = check_overlap.ngrams(text)
        for g in grams:
            self.postings.setdefault(g, []).append(len(self.sizes))
        self.sizes.append(len(grams))


# --------------------------------------------------------------------------- builder


class ScaleBuilder:
    """State of the build: feed it logged passages in order. No model, no files."""

    def __init__(
        self, run_id: str, seed: int, targets: dict[str, int], vocab: frozenset[str]
    ) -> None:
        self.run_id, self.seed, self.targets, self.vocab = run_id, seed, targets, vocab
        rng = random.Random(seed)  # noqa: S311 (only the counts are used)
        self.wanted = {s: Counter(B.edit_categories(targets[s], rng)) for s in SPLIT_NAMES}
        self.examples: dict[str, list[tuple[Example, dict[str, Any]]]] = {
            s: [] for s in SPLIT_NAMES
        }
        self.clean: dict[str, str] = {}  # example id -> the clean window its gold must restore
        self.source: dict[str, str] = {}  # example id -> the passage it came from
        self.counts: dict[str, Counter[str]] = {s: Counter() for s in SPLIT_NAMES}
        self.drops: dict[str, Counter[str]] = {s: Counter() for s in SPLIT_NAMES}
        self.errors: dict[str, Counter[str]] = {s: Counter() for s in SPLIT_NAMES}
        self.index = NgramIndex()  # one index: dev and train may not near-duplicate each other

    def metas(self) -> dict[str, list[dict[str, Any]]]:
        return {s: [m for _, m in self.examples[s]] for s in SPLIT_NAMES}

    def next_split(self) -> str | None:
        """The unfinished split that is furthest behind its target."""
        todo = [s for s in SPLIT_NAMES if len(self.examples[s]) < self.targets[s]]
        return min(todo, key=lambda s: len(self.examples[s]) / self.targets[s], default=None)

    def categories(self, split: str) -> list[str]:
        """Categories to try on the next passage, in order. `optional` comes first while any is
        still wanted: few passages can host a style edit, so none may go to waste. `none` is only
        offered while it is under NONE_SHARE of the examples so far, so a build that is still
        short of optional examples does not fill up with unchanged documents."""
        have = Counter(m["category"] for _, m in self.examples[split])
        left = self.wanted[split] - have
        order = ["optional"] if left["optional"] > 0 else []
        if left["none"] > 0 and have["none"] < NONE_SHARE * (len(self.examples[split]) + 1):
            order.append("none")
        if left["errors"] > 0:
            order.append("errors")
        return order

    def _window_stats(self, split: str, text: str) -> None:
        """Per passage, over every window of a usable size."""
        sents = B.sentences(text)
        for a in range(len(sents)):
            for b in range(a + 3, min(len(sents), a + 6) + 1):
                window = " ".join(sents[a:b])
                if not 40 <= len(window.split()) <= 150:
                    continue
                self.counts[split]["windows_considered"] += 1
                if B.NO_ANTECEDENT_RE.match(sents[a]):
                    self.counts[split]["windows_rejected_pronoun_opener"] += 1
                    continue
                for reason in F.clean_text_problems(window, self.vocab, B.NAMES):
                    self.counts[split][f"window_unclean:{reason}"] += 1

    def add_passage(self, split: str, row: dict[str, Any]) -> None:
        counts = self.counts[split]
        counts["generated"] += 1
        if row["problems"]:
            counts["passages_failing_filters"] += 1
            counts.update(f"passage:{p}" for p in row["problems"])
            return
        if self.index.is_near_duplicate(row["text"]):
            counts["near_duplicate"] += 1
            return
        self.index.add(row["text"])
        counts["passages_kept"] += 1
        done = len(self.examples[split])
        if done >= self.targets[split]:
            counts["unused_split_full"] += 1
            return
        self._window_stats(split, row["text"])
        rng = random.Random(f"{self.seed}:build:{row['passage_id']}")  # noqa: S311
        for category in self.categories(split):
            built = B.build_edit_example(
                row, category, done + 1, rng, self.vocab, self.run_id,
                self.errors[split], drops=self.drops[split],
            )  # fmt: skip
            if built:
                ex, meta = built
                ex = dataclasses.replace(ex, id=f"docllm-{split}-edit-{done + 1:04d}")
                meta = {**meta, "id": ex.id, "split_role": split, "base_seed": self.seed}
                self.examples[split].append((ex, meta))
                self.errors[split].update(meta["error_kinds"])
                self.clean[ex.id] = restore(ex)
                self.source[ex.id] = row["text"]
                counts["used"] += 1
                return
        counts["kept_but_no_example"] += 1


def restore(ex: Example) -> str:
    """The document with every gold change applied (what verify_edit's round trip compares)."""
    doc = ex.input["document"]
    return _apply(doc, [(_find_span(doc, c["original"]), c["replacement"])
                        for c in ex.reference["changes"]])  # fmt: skip


def regate(builder: ScaleBuilder) -> list[str]:
    """Re-run every gate on every kept example; also the restored text must be a verbatim part
    of the source passage. Returns the ids that fail."""
    return [
        ex.id
        for split in SPLIT_NAMES
        for ex, _ in builder.examples[split]
        if not B.verify_edit(ex, builder.clean[ex.id])["ok"]
        or builder.clean[ex.id] not in builder.source[ex.id]
    ]


# --------------------------------------------------------------------------- checks and numbers


def category_mix(metas: list[dict[str, Any]]) -> dict[str, Any]:
    counts = Counter(m["category"] for m in metas)
    return {
        "counts": {c: counts[c] for c in ("none", "optional", "errors")},
        "share": {
            c: round(counts[c] / len(metas), 3) if metas else 0.0
            for c in ("none", "optional", "errors")
        },
    }


def stop_reasons(metas: dict[str, list[dict[str, Any]]], *, final: bool) -> list[str]:
    """Why the build must stop: checked for each split and for both together. Mid-run only sets
    of at least MID_RUN_MIN_EXAMPLES are checked."""
    sets = dict(metas)
    sets["all"] = [m for rows in metas.values() for m in rows]
    out = []
    for name, rows in sets.items():
        if not rows or (not final and len(rows) < MID_RUN_MIN_EXAMPLES):
            continue
        mix = B.error_mix(rows)
        total = mix["injected_errors"]
        if total and mix["counts"]["typo"] > MAX_TYPO_SHARE * total:
            out.append(f"{name}: typos exceed 50% of errors ({mix['counts']['typo']}/{total})")
        for kind, n in mix["counts"].items():
            if total and n > MAX_KIND_SHARE * total:
                out.append(f"{name}: error kind {kind} exceeds 60% ({n}/{total})")
        none = sum(m["category"] == "none" for m in rows) / len(rows)
        if not NONE_RANGE[0] <= none <= NONE_RANGE[1]:
            out.append(f"{name}: 'none' examples are {none:.1%}, outside 25 to 35%")
    return out


def eta(
    total: int, optional: int, generated: int, usable: int, optional_hosts: int, per_minute: float
) -> dict[str, Any]:
    """Time for the whole build from a sample. Every usable passage can host a `none` or
    `errors` example, but few can host `optional`, so the larger of the two needs decides."""
    everything = math.ceil(total * generated / usable) if usable else None
    scarce = math.ceil(optional * generated / optional_hosts) if optional_hosts else None

    def hours(n: int | None) -> float | None:
        return None if n is None else round(n / per_minute / 60, 2)

    need = None if everything is None or scarce is None else max(everything, scarce)
    return {
        "sample_passages": generated,
        "passages_per_minute": round(per_minute, 1),
        "usable_share": round(usable / generated, 3),
        "optional_host_share": round(optional_hosts / generated, 3),
        "passages_for_all_examples": everything,
        "passages_for_optional": scarce,
        "eta_hours_ignoring_categories": hours(everything),
        "eta_hours": hours(need),
    }


def hosts_optional(row: dict[str, Any], vocab: frozenset[str]) -> bool:
    """Could this usable passage give an `optional` example, tried on its own?"""
    rng = random.Random(f"probe:{row['passage_id']}")  # noqa: S311
    return B.build_edit_example(row, "optional", 1, rng, vocab, "probe") is not None


def word_counts(examples: list[tuple[Example, dict[str, Any]]]) -> dict[str, float]:
    n = [len(e.input["document"].split()) for e, _ in examples]
    return {"min": min(n), "median": statistics.median(n), "max": max(n)} if n else {}


# --------------------------------------------------------------------------- files


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def json_lines(rows: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)


def read_log(path: Path) -> list[dict[str, Any]]:
    """The passage log. A torn last line (crash while writing) is cut off; a damaged line
    anywhere else is an error."""
    if not path.exists():
        return []
    data = path.read_bytes()
    complete = data[: data.rfind(b"\n") + 1]
    if complete != data:
        with path.open("r+b") as f:
            f.truncate(len(complete))
    return [json.loads(line) for line in complete.decode("utf-8").splitlines()]


def run_config(run_id: str, seed: int, targets: dict[str, int]) -> dict[str, Any]:
    train_topics, dev_topics = split_topics(seed)
    return {
        "run_id": run_id,
        "seed": seed,
        "targets": targets,
        "task": "suggest_edits",
        "topic_split_seed": seed,
        "topic_split_method": f"random.Random('topic-split:{seed}').shuffle(data_topics.TOPICS); "
        f"first {DEV_TOPICS} are dev",
        "train_topics": list(train_topics),
        "dev_topics": list(dev_topics),
        "passage_plan_seeds": plan_seeds(seed),
        "near_duplicate_threshold": NEAR_DUP_THRESHOLD,
        "code_sha256": {n: hashlib.sha256((HERE / n).read_bytes()).hexdigest() for n in CODE_FILES},
    }


def build_report(
    builder: ScaleBuilder, config: dict[str, Any], rows: list[dict[str, Any]]
) -> dict[str, Any]:
    splits = {}
    for s in SPLIT_NAMES:
        ex = builder.examples[s]
        counts = builder.counts[s]
        splits[s] = {
            "examples": len(ex),
            "categories": category_mix([m for _, m in ex]),
            "error_mix": B.error_mix([m for _, m in ex]),
            "word_counts": word_counts(ex),
            "examples_per_topic": dict(
                sorted(Counter(m["input_text_origin"]["topic"] for _, m in ex).items())
            ),
            "passages": {
                "generated": counts["generated"],
                "failing_filters": counts["passages_failing_filters"],
                "near_duplicates_dropped": counts["near_duplicate"],
                "kept": counts["passages_kept"],
                "used": counts["used"],
                "kept_but_no_example": counts["kept_but_no_example"],
                "unused_split_full": counts["unused_split_full"],
                "example_yield_per_generated": round(len(ex) / counts["generated"], 3)
                if counts["generated"]
                else 0.0,
            },
            "reject_counts": {
                "passage_filters_(non-exclusive)": {
                    k.split(":", 1)[1]: v for k, v in sorted(counts.items())
                    if k.startswith("passage:")
                },
                "windows_(per_passage)": {
                    k: v for k, v in sorted(counts.items()) if k.startswith("window")
                },
                "build_attempts_given_up": dict(sorted(builder.drops[s].items())),
            },
        }  # fmt: skip
    metas = [m for s in SPLIT_NAMES for _, m in builder.examples[s]]
    gates = Counter()
    for gate in (
        "gate_grounded", "gate_original_unique", "gate_round_trip", "gate_scorer_self_score",
        "gate_empty_answer",
    ):  # fmt: skip
        gates[gate] = sum(builder.drops[s][gate] for s in SPLIT_NAMES)
    seconds = [r["generation"]["seconds"] for r in rows]
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],  # noqa: S607 (git from PATH, fixed arguments)
        cwd=HERE, capture_output=True, text=True, check=False,
    ).stdout.strip()  # fmt: skip
    return {
        "status": "complete",
        "config": config,
        "git_head": head,
        "totals": {
            "examples": len(metas),
            "passages_generated": len(rows),
            "near_duplicates_dropped": sum(
                builder.counts[s]["near_duplicate"] for s in SPLIT_NAMES
            ),
            "categories": category_mix(metas),
            "error_mix": B.error_mix(metas),
        },
        "scorer_gate_drops_(attempts)": dict(gates),
        "gates_rechecked_on_kept": {"examples": len(metas), "failures": regate(builder)},
        "splits": splits,
        "timing_seconds": {
            "model_calls": len(seconds),
            "model_call_total": round(sum(seconds), 1),
            "mean_per_call": round(sum(seconds) / len(seconds), 2) if seconds else None,
        },
    }


def finalize(
    out: Path, builder: ScaleBuilder, config: dict[str, Any], rows: list[dict[str, Any]],
    review_n: int,
) -> list[str]:  # fmt: skip
    """Write the data files, run the overlap check on them, then report, sheet and hashes.
    Returns stop reasons; SHA256SUMS is written only when there are none."""
    everything = [e for s in SPLIT_NAMES for e, _ in builder.examples[s]]
    check_overlap.assert_no_overlap(everything)  # before any train/dev file exists
    for s in SPLIT_NAMES:
        examples = [e for e, _ in builder.examples[s]]
        tmp = out / f"{s}.jsonl.tmp"
        write_jsonl(tmp, examples)
        os.replace(tmp, out / f"{s}.jsonl")
        write_atomic(out / f"{s}.meta.jsonl", json_lines([m for _, m in builder.examples[s]]))
        chat = [{"id": e.id, "messages": B.training_messages(e)} for e in examples]
        write_atomic(
            out / f"{s}.chat.jsonl",
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in chat),
        )
    overlap = {}
    for s in SPLIT_NAMES:
        r = subprocess.run(  # noqa: S603 (this repo's own script, fixed arguments)
            [sys.executable, str(HERE / "check_overlap.py"), "--train", str(out / f"{s}.jsonl")],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        overlap[f"{s}.jsonl"] = {"exit_code": r.returncode, "output": (r.stdout + r.stderr).strip()}
    failed = [f"check_overlap exit {v['exit_code']} on {k}" for k, v in overlap.items()
              if v["exit_code"] != 0]  # fmt: skip
    if failed:
        return failed
    sheet = X.review_rows(
        [e.to_dict() for e in everything],
        [m for s in SPLIT_NAMES for _, m in builder.examples[s]],
        X.GOLD_COLUMNS,
    )
    X.write_sheet(
        out / "review_sheet.csv", X.sample_rows(sheet, review_n, builder.seed), X.GOLD_COLUMNS
    )
    report = build_report(builder, config, rows)
    report["overlap_check"] = overlap
    report["review_sheet"] = {"rows": min(review_n, len(sheet)), "sample_seed": builder.seed}
    write_atomic(out / "report.json", json.dumps(report, indent=2) + "\n")
    sums = "".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
        for p in sorted(out.iterdir())
        if p.is_file() and p.name != "SHA256SUMS"
    )
    write_atomic(out / "SHA256SUMS", sums)
    return []


def run(
    out: Path,
    run_id: str,
    seed: int,
    targets: dict[str, int],
    vocab: frozenset[str],
    *,
    generate: Generate,
    max_passages: int,
    review_n: int = 100,
    stop_after: int | None = None,
) -> int:
    out.mkdir(parents=True, exist_ok=True)
    if (out / "SHA256SUMS").exists():
        print(f"error: {out} holds a finished build; it is not changed", file=sys.stderr)
        return 2
    config = run_config(run_id, seed, targets)
    config_path = out / "config.json"
    if config_path.exists():
        if json.loads(config_path.read_text()) != config:
            print("error: config or code differs from this folder's checkpoint", file=sys.stderr)
            return 2
    else:
        write_atomic(config_path, json.dumps(config, indent=2) + "\n")
    (out / "stopped.json").unlink(missing_ok=True)

    def stop(reasons: list[str]) -> int:
        report = build_report(builder, config, rows)
        report.update(status="stopped", stop_reasons=reasons)
        write_atomic(out / "stopped.json", json.dumps(report, indent=2) + "\n")
        print("STOPPED: " + "; ".join(reasons), flush=True)
        return 3

    builder = ScaleBuilder(run_id, seed, targets, vocab)
    log_path = out / "passages.jsonl"
    rows = read_log(log_path)
    for row in rows:  # replay: no model call
        if builder.next_split() not in (row["split"], None):
            print("error: the passage log does not replay in order", file=sys.stderr)
            return 2
        builder.add_passage(row["split"], row)
    if rows:
        print(f"resumed: replayed {len(rows)} logged passages", flush=True)
    plans = {s: split_plan(s, seed, max_passages) for s in SPLIT_NAMES}
    started, new = time.perf_counter(), 0
    with log_path.open("a", encoding="utf-8") as log:
        while split := builder.next_split():
            if stop_after is not None and len(rows) >= stop_after:
                return 0
            if len(rows) >= max_passages:
                return stop([f"passage cap of {max_passages} reached before the targets"])
            i = builder.counts[split]["generated"]
            topic, genre, spec = plans[split][i]
            row = generate(f"{run_id}-{split}-p{i:05d}", topic, genre, spec)
            row["split"] = split
            log.write(json.dumps(row, ensure_ascii=False) + "\n")
            log.flush()
            os.fsync(log.fileno())  # checkpoint: this call is never repeated
            rows.append(row)
            builder.add_passage(split, row)
            new += 1
            if len(rows) % CHUNK == 0:
                rate = new / (time.perf_counter() - started) * 60
                done = {s: len(builder.examples[s]) for s in SPLIT_NAMES}
                cats = category_mix([m for r in builder.metas().values() for m in r])["counts"]
                print(f"{len(rows)} passages, {done}, {cats}, {rate:.1f}/min", flush=True)
                reasons = stop_reasons(builder.metas(), final=False)
                if reasons:
                    return stop(reasons)
    reasons = stop_reasons(builder.metas(), final=True)
    failures = regate(builder)
    if failures:
        reasons.append(f"gates fail on kept examples: {failures[:10]}")
    if not reasons:
        reasons = finalize(out, builder, config, rows, review_n)
    if reasons:
        return stop(reasons)
    print(f"complete: {out}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", required=True, help="output directory, OUTSIDE the repo")
    ap.add_argument("--run-id", default="v1")
    ap.add_argument("--seed", type=int, default=6)
    ap.add_argument("--train", type=int, default=1200)
    ap.add_argument("--dev", type=int, default=150)
    ap.add_argument("--max-passages", type=int, default=7000)
    ap.add_argument("--probe", type=int, help="generate this many passages, print the ETA, stop")
    ap.add_argument("--base-url", default="http://127.0.0.1:8008/v1")
    ap.add_argument("--model", default="phi4-mini-base")
    args = ap.parse_args(argv)
    out = Path(args.out).expanduser()
    repo = HERE.parents[1]
    if repo in out.resolve().parents or out.resolve() == repo:
        print("error: --out must be outside the repository", file=sys.stderr)
        return 2
    if args.seed in USED_SEEDS:
        print(f"error: seed {args.seed} was used by an earlier run", file=sys.stderr)
        return 2
    vocab, common = F.load_vocab(), F.common_words()
    client = B.Client(args.base_url, args.model)

    def generate(pid: str, topic: str, genre: str, spec: T.FactSpec) -> dict[str, Any]:
        return B.generate_passage(client, pid, topic, genre, spec, vocab, common, B.NAMES)

    targets = {"train": args.train, "dev": args.dev}
    before = len(read_log(out / "passages.jsonl"))
    t0 = time.perf_counter()
    code = run(
        out, args.run_id, args.seed, targets, vocab, generate=generate,
        max_passages=args.max_passages, stop_after=args.probe,
    )  # fmt: skip
    minutes = (time.perf_counter() - t0) / 60
    print(f"session: {minutes:.1f} min", flush=True)
    if args.probe and code == 0:
        rows = read_log(out / "passages.jsonl")
        probe = ScaleBuilder(args.run_id, args.seed, targets, vocab)
        for row in rows:
            probe.add_passage(row["split"], row)
        usable = [r for r in rows if not r["problems"]]
        dups = sum(c["near_duplicate"] for c in probe.counts.values())
        made = sum(len(v) for v in probe.examples.values())
        optional = sum(probe.wanted[s]["optional"] for s in SPLIT_NAMES)
        hosts = sum(hosts_optional(r, vocab) for r in usable)
        result = eta(
            sum(targets.values()), optional, len(rows), len(usable) - dups, hosts,
            (len(rows) - before) / minutes,
        )  # fmt: skip
        result.update(
            examples_made=made,
            example_yield_per_passage=round(made / len(rows), 3),
            categories=category_mix([m for r in probe.metas().values() for m in r])["counts"],
            near_duplicates=dups,
            optional_hosts=hosts,
            optional_target=optional,
        )
        print("PROBE " + json.dumps(result, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
