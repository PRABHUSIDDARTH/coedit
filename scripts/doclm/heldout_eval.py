#!/usr/bin/env python3
"""One-shot evaluation on the frozen held-out set: base and base + LoRA, aggregates only.

Loading and greedy generation are dev_check.py's. Prompts come from scoring.build_messages, as in
eval_runner.py, and scores from the unchanged scoring.score_example. Nothing printed or written to
the report holds document, gold or reply text, or example ids. Raw replies go only to
heldout_outputs.{base,lora}.jsonl in --out-dir. A rerun skips ids already written there, and a
finished report is never overwritten.

--dry-run is for checking the code on a NON held-out file: no freeze check, and it refuses any
input whose path contains "heldout".
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import traceback
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

import dev_check
from schema import Example, SchemaError, read_jsonl
from scoring import (
    _alts,
    _apply,
    _find_span,
    _span_fixed,
    parse_reply,
    score_example,
)

HERE = Path(__file__).resolve().parent
MODELS = ("base", "lora")
RESAMPLES, BOOTSTRAP_SEED = 1000, 5
CATEGORIES = (
    "invalid_json",
    "not_found",
    "ambiguous_quote",
    "wrong_replacement",
    "extra_edit",
    "missing_edit",
)
SCRIPTS = ("scripts/doclm/heldout_eval.py", "scripts/doclm/dev_check.py")
ONE_SHOT = "single run, no tuning after seeing results"


def hash_matches(data: Path, record: Path) -> bool:
    digest = hashlib.sha256(data.read_bytes()).hexdigest()
    return any(line.split() == [digest, data.name] for line in record.read_text().splitlines())


def safe_error(e: BaseException) -> str:
    """Exception type and code locations only: a message could quote the data."""
    frames = traceback.extract_tb(e.__traceback__)
    where = " <- ".join(f"{Path(f.filename).name}:{f.lineno}" for f in reversed(frames[-6:]))
    return f"{type(e).__name__} at {where or 'unknown location'} (message withheld)"


# ---------------------------------------------------------------- generation


def read_outputs(path: Path) -> dict[str, dict]:
    """Rows already written, by id. A torn last line (crash mid-write) is cut off."""
    if not path.exists():
        return {}
    data = path.read_bytes()
    whole = data[: data.rfind(b"\n") + 1]
    if whole != data:
        path.write_bytes(whole)
    return {row["id"]: row for row in map(json.loads, whole.splitlines())}


def generate_all(
    examples: Sequence[Example], path: Path, run: Callable[[Example], tuple[str, int, bool]]
) -> dict[str, dict]:
    done = read_outputs(path)
    with path.open("a", encoding="utf-8") as f:
        for ex in examples:
            if ex.id in done:
                continue
            reply, n_new, hit = run(ex)
            row = {
                "id": ex.id,
                "task": ex.task,
                "reply": reply,
                "new_tokens": n_new,
                "hit_max_new_tokens": hit,
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
            done[ex.id] = row
    return done


# ---------------------------------------------------------------- aggregates


def _mean(values: Sequence[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def bootstrap_ci(scores: Sequence[float]) -> tuple[float, float]:
    """Percentile 95% interval of the mean: 1000 resamples, seed 5."""
    rng = random.Random(BOOTSTRAP_SEED)  # noqa: S311 - reproducible statistics, not security
    n = len(scores)
    means = sorted(sum(rng.choices(scores, k=n)) / n for _ in range(RESAMPLES))
    return round(means[int(0.025 * RESAMPLES)], 4), round(means[int(0.975 * RESAMPLES) - 1], 4)


def versus_range(value: float, low: float, high: float) -> str:
    return "below" if value < low else "above" if value > high else "within"


def _proposes_edits(ex: Example, reply: str) -> bool | None:
    """None when the reply does not parse into the required shape."""
    try:
        return bool(parse_reply(ex.task, reply).changes)
    except SchemaError:
        return None


def aggregate(rows: Sequence[tuple[Example, str, bool]]) -> dict:
    scored = [(ex, reply, hit, score_example(ex, reply)) for ex, reply, hit in rows]
    totals = [s.total for *_, s in scored]
    out = {
        "n": len(rows),
        "mean_score": _mean(totals),
        "ci95": bootstrap_ci(totals),
        "hit_max_new_tokens": sum(hit for _, _, hit, _ in scored),
    }
    if all(ex.task == "suggest_edits" for ex, *_ in scored):
        empty = [(ex, r, s) for ex, r, _, s in scored if not ex.reference["changes"]]
        edits = [s.total for ex, _, _, s in scored if ex.reference["changes"]]
        proposals = [_proposes_edits(ex, r) for ex, r, _ in empty]
        out |= {
            "json_parse_rate": _mean([float(dev_check.parses_as_json(r)) for _, r, _, _ in scored]),
            "schema_valid_rate": _mean([float(bool(s.json_valid)) for *_, s in scored]),
            "n_gold_empty": len(empty),
            "mean_score_gold_empty": _mean([s.total for *_, s in empty]),
            "n_with_changes": len(edits),
            "mean_score_with_changes": _mean(edits),
            "pct_proposing_edits_when_gold_empty": (
                round(100 * sum(p is True for p in proposals) / len(empty), 1) if empty else None
            ),
            "gold_empty_unparseable": sum(p is None for p in proposals),
        }
    return out


# ---------------------------------------------------------------- failure categories


def _occurrences(doc: str, text: str) -> int:
    return len(re.findall(f"(?={re.escape(text)})", doc))


def failure_categories(ex: Example, reply: str) -> set[str]:
    """Which kinds of mistake a suggest_edits reply shows. Not exclusive. Spans, accepted
    alternatives and "is it fixed" are the scorer's own helpers; an ambiguous quote is located at
    its first occurrence, as the scorer does, so it can also show up as extra or missing."""
    try:
        changes = parse_reply(ex.task, reply).changes
    except SchemaError:
        return {"invalid_json"}
    doc = ex.input["document"]
    expected = parse_reply(ex.task, json.dumps(ex.reference)).changes
    alts_by_index = ex.checks.get("must_include", [])
    optional = set(ex.checks.get("optional_edits", []))
    gold = []
    for i, r in enumerate(expected):
        if (span := _find_span(doc, r.original)) is not None:
            alts = [r.replacement] + (_alts(alts_by_index[i]) if i < len(alts_by_index) else [])
            gold.append((span, r.original, alts, i in optional))

    def overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
        return a[0] < b[1] and b[0] < a[1]

    found: set[str] = set()
    spans = []
    for c in changes:
        span = _find_span(doc, c.original)
        if span is None:
            found.add("not_found")
            if not expected:
                found.add("extra_edit")
            continue
        spans.append(span)
        if _occurrences(doc, c.original) > 1:
            found.add("ambiguous_quote")
        touched = [g for g in gold if overlap(span, g[0])]
        if not touched:
            found.add("extra_edit")
            continue
        alone = _apply(doc, [(span, c.replacement)])
        if not any(opt or _span_fixed(doc, s, o, a, alone) for s, o, a, opt in touched):
            found.add("wrong_replacement")
    if any(not opt and not any(overlap(s, t) for t in spans) for s, _, _, opt in gold):
        found.add("missing_edit")
    return found


def count_failures(rows: Sequence[tuple[Example, str, bool]]) -> dict:
    counts: Counter[str] = Counter()
    failing = 0
    for ex, reply, _ in rows:
        if ex.task != "suggest_edits" or score_example(ex, reply).total >= 1.0:
            continue
        failing += 1
        cats = failure_categories(ex, reply)
        counts.update(cats or {"none_of_these"})
    return {"examples_below_1": failing} | {k: counts[k] for k in (*CATEGORIES, "none_of_these")}


# ---------------------------------------------------------------- report


def build_report(
    examples: Sequence[Example],
    outputs: dict[str, dict[str, dict]],
    header: dict[str, str],
    baseline: tuple[float, float],
) -> str:
    low, high = baseline
    rows = {
        m: [(e, outputs[m][e.id]["reply"], outputs[m][e.id]["hit_max_new_tokens"])
            for e in examples]
        for m in MODELS
    }  # fmt: skip
    tasks = sorted({e.task for e in examples})
    groups = [*tasks, "overall"]
    table = {
        g: {m: aggregate([r for r in rows[m] if g in ("overall", r[0].task)]) for m in MODELS}
        for g in groups
    }
    out = ["docLM frozen held-out evaluation (aggregates only)", ONE_SHOT, ""]
    out += [f"{k}: {v}" for k, v in header.items()]
    out += [
        (
            f"examples: {len(examples)}; greedy, max_new_tokens {dev_check.MAX_NEW_TOKENS}; "
            "bf16 base, adapter off for 'base'; prompt = scoring.build_messages(example)"
        )
    ]
    for g in groups:
        out += ["", f"== {g} ==", f"{'metric':38}{'base':>20}{'lora':>20}"]
        for key in table[g]["base"]:
            out.append(f"{key:38}{table[g]['base'][key]!s:>20}{table[g]['lora'][key]!s:>20}")
    out += [
        "",
        "ci95 = percentile bootstrap of the mean, 1000 resamples, seed 5.",
        "json_parse_rate = the whole reply is one JSON value; schema_valid_rate = it also has the",
        "required shape (suggest_edits only). pct_proposing_edits_when_gold_empty counts replies",
        "that have the required shape and a non-empty list, out of ALL gold-empty examples;",
        "gold_empty_unparseable counts the ones that could not be checked.",
        "",
        f"== recorded baseline range {low}-{high} ==",
    ]
    for g in groups:
        for m in MODELS:
            mean = table[g][m]["mean_score"]
            out.append(f"{g:16}{m:6}mean {mean:<8} {versus_range(mean, low, high)} the range")
    out += ["", "== failure categories: LoRA suggest_edits below 1.0 (counts, not exclusive) =="]
    out += [f"{k:22}{v}" for k, v in count_failures(rows["lora"]).items()]
    out += [
        "not_found: a quoted original is not in the document. ambiguous_quote: it occurs twice or",
        "more. wrong_replacement: a change touches a gold span but does not fix it. extra_edit: a",
        "change touches no gold span (any change on a clean document). missing_edit: no change",
        "touches a required gold span. none_of_these: below 1.0 for another reason.",
        "An ambiguous quote is placed at its FIRST occurrence, as the scorer does, so one such",
        "quote can also be counted as extra_edit and missing_edit.",
    ]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- main


def _git(*args: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed git subcommands on this repo
        ["git", "-C", str(HERE), *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def run(args: argparse.Namespace) -> int:
    data, out = args.data.expanduser(), args.out_dir.expanduser()
    report = out / "HELDOUT_REPORT.txt"
    if report.exists():
        print(f"refused: {report} exists; this evaluation runs once", file=sys.stderr)
        return 2
    header = {}
    if args.dry_run:
        if "heldout" in str(data).lower():
            print("refused: --dry-run is not for the held-out file", file=sys.stderr)
            return 2
        header["DRY RUN"] = "code check on non held-out data"
    else:
        if not hash_matches(data, HERE.parents[1] / "docs" / "doclm" / "HELDOUT_HASH.txt"):
            print("MISMATCH: the held-out file differs from HELDOUT_HASH.txt; stopping")
            return 3
        if _git("status", "--porcelain", "--", ":/scripts/doclm/*.py"):
            print("refused: commit the scripts before the held-out run", file=sys.stderr)
            return 2
        header["hash check"] = "MATCH (sha256 equals docs/doclm/HELDOUT_HASH.txt)"
        header["overlap check (v1c train)"] = args.overlap_line
        header["scripts commit"] = _git(
            "log", "-1", "--format=%H", "--", *(f":/{s}" for s in SCRIPTS)
        )
        header["HEAD at run time"] = _git("rev-parse", "HEAD")
        header["adapter"] = str(args.adapter.expanduser())
        header["baseline range source"] = (
            "quoted from the evaluation request; BASELINE.md was not opened and the numbers are in "
            "none of PLAN.md, DATA_BUILD.md, RUN_BASELINE.md, so what the range covers is unverified."
            " RUN_BASELINE.md's baseline command used max_tokens 1024; this run uses 512"
        )
    if args.note:
        header["note"] = args.note

    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch

    if not torch.cuda.is_available():
        print("ERROR: no CUDA device", file=sys.stderr)
        return 4
    examples = read_jsonl(data)
    if args.limit:
        if not args.dry_run:
            print("refused: --limit is only for --dry-run", file=sys.stderr)
            return 2
        examples = examples[: args.limit]
    out.mkdir(parents=True, exist_ok=True)
    model, tok = dev_check.load_models(args.model.expanduser(), args.adapter.expanduser())
    outputs = {}
    for name in MODELS:
        path = out / f"heldout_outputs.{name}.jsonl"
        had = len(read_outputs(path))
        context = model.disable_adapter() if name == "base" else contextlib.nullcontext()
        with context:
            outputs[name] = generate_all(
                examples, path, lambda ex: dev_check.generate(model, tok, ex)
            )
        print(f"{name}: {len(outputs[name])} outputs ({had} were already written)", flush=True)
    text = build_report(examples, outputs, header, tuple(args.baseline_range))
    report.write_text(text, encoding="utf-8")
    print(text)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--adapter", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--baseline-range", type=float, nargs=2, required=True)
    ap.add_argument("--overlap-line", default="not given")
    ap.add_argument("--note", help="e.g. a crash fix between runs")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, help="dry run only")
    try:
        return run(ap.parse_args(argv))
    except Exception as e:  # noqa: BLE001 - never let a traceback print data
        print(f"CRASH: {safe_error(e)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
