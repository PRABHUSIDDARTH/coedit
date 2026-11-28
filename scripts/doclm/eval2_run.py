#!/usr/bin/env python3
"""One-shot eval2 comparison of three models: base, base + v1c adapter, base + v2 adapter.

Same bf16 base, greedy decoding and 512-token limit as dev_check.py and heldout_eval.py; prompts
from scoring.build_messages, scores from the unchanged scoring.score_example. Nothing printed or
written to the report holds document, gold or reply text, or example ids. Raw replies go only to
eval2_outputs.{base,v1c,v2}.jsonl in --out-dir. A rerun skips ids already written there, and a
finished report is never overwritten.

--check-switching DEV SAVED_DIR does not touch eval2: it loads both adapters and checks that the
first dev examples give the same replies that dev_check.py saved for base and the v1c adapter.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import dev_check
from heldout_eval import (
    ONE_SHOT,
    _git,
    _proposes_edits,
    bootstrap_ci,
    count_failures,
    generate_all,
    hash_matches,
    read_outputs,
    safe_error,
)
from schema import Example, read_jsonl
from scoring import score_example

HERE = Path(__file__).resolve().parent
MODELS = ("base", "v1c", "v2")
REPORT_NAME = "EVAL2_REPORT.txt"


def _groups(examples: Sequence[Example], seen: dict[str, bool]) -> dict[str, list[int]]:
    """Named subsets, as positions. seen_kinds_only is true for documents with no errors."""
    every = range(len(examples))
    edits = [i for i in every if examples[i].reference["changes"]]
    return {
        "mean all": list(every),
        "mean gold-empty": [i for i in every if i not in set(edits)],
        "mean with changes": edits,
        "mean seen_kinds_only=true": [i for i in every if seen[examples[i].id]],
        "mean seen_kinds_only=false": [i for i in every if not seen[examples[i].id]],
        "mean seen=true, with changes": [i for i in edits if seen[examples[i].id]],
    }


def _stat(values: Sequence[float]) -> tuple:
    """(n, mean, 95% bootstrap CI)."""
    if not values:
        return 0, None, None
    return len(values), round(sum(values) / len(values), 4), bootstrap_ci(values)


def _scores(rows) -> list[float]:
    return [score_example(ex, reply).total for ex, reply, _ in rows]


def model_metrics(rows: Sequence[tuple[Example, str, bool]], seen: dict[str, bool]) -> dict:
    examples = [ex for ex, _, _ in rows]
    totals = _scores(rows)
    n = len(rows)
    empty = [(ex, r) for ex, r, _ in rows if not ex.reference["changes"]]
    proposals = [_proposes_edits(ex, r) for ex, r in empty]
    out = {
        "n": n,
        "valid_json_pct": round(100 * sum(dev_check.parses_as_json(r) for _, r, _ in rows) / n, 1),
        "schema_valid_pct": round(
            100 * sum(bool(score_example(e, r).json_valid) for e, r, _ in rows) / n, 1
        ),
        "hit_max_new_tokens": sum(hit for _, _, hit in rows),
        "spurious_pct_when_none_needed": (
            round(100 * sum(p is True for p in proposals) / len(empty), 1) if empty else None
        ),
        "unparseable_on_gold_empty": sum(p is None for p in proposals),
    }
    for name, where in _groups(examples, seen).items():
        out[name] = _stat([totals[i] for i in where])
    return out


def paired(rows_a, rows_b, seen: dict[str, bool]) -> dict:
    """Mean of (a - b) per subset. Resampling the per-example differences is the paired
    bootstrap: both models are drawn with the same example indices (seed 5)."""
    examples = [ex for ex, _, _ in rows_a]
    if [e.id for e in examples] != [ex.id for ex, _, _ in rows_b]:
        raise ValueError("the two models' rows do not line up")
    diffs = [a - b for a, b in zip(_scores(rows_a), _scores(rows_b), strict=True)]
    return {
        name: _stat([diffs[i] for i in where]) for name, where in _groups(examples, seen).items()
    }


def verdict(other: str, difference: float, ci: tuple[float, float]) -> str:
    low, high = ci
    if low <= 0 <= high:
        return (
            f"v2 is NOT distinguishable from {other} on mean score: difference {difference}, "
            f"95% CI {low} to {high} includes 0."
        )
    word = "higher" if low > 0 else "lower"
    return (
        f"v2 scores {word} than {other} on mean score: difference {difference}, 95% CI "
        f"{low} to {high} excludes 0."
    )


def _show(value) -> str:
    if isinstance(value, tuple):
        n, mean, ci = value
        return "-" if not n else f"{mean} [{ci[0]}, {ci[1]}]"
    return str(value)


def build_report(
    examples: Sequence[Example],
    seen: dict[str, bool],
    outputs: dict[str, dict[str, dict]],
    header: dict[str, str],
) -> str:
    rows = {
        m: [(e, outputs[m][e.id]["reply"], outputs[m][e.id]["hit_max_new_tokens"])
            for e in examples]
        for m in MODELS
    }  # fmt: skip
    table = {m: model_metrics(rows[m], seen) for m in MODELS}
    nothing = model_metrics([(e, '{"changes": []}', False) for e in examples], seen)
    diffs = {other: paired(rows["v2"], rows[other], seen) for other in ("base", "v1c")}

    out = ["docLM eval2: base vs v1c-lora vs v2-lora (aggregates only)", ONE_SHOT, "", "== verdict"]
    out += [verdict(other, d["mean all"][1], d["mean all"][2]) for other, d in diffs.items()]
    out += [""] + [f"{k}: {v}" for k, v in header.items()]
    out += [
        (
            f"examples: {len(examples)}; greedy, max_new_tokens {dev_check.MAX_NEW_TOKENS}; "
            "bf16 base, adapter off for 'base'; prompt = scoring.build_messages(example)"
        ),
        "",
        "== per model: value, or mean score [95% CI]",
        f"{'metric (n)':36}" + "".join(f"{m:>26}" for m in MODELS),
    ]
    for key, value in table["base"].items():
        label = f"{key} ({value[0]})" if isinstance(value, tuple) else key
        out.append(f"{label:36}" + "".join(f"{_show(table[m][key]):>26}" for m in MODELS))
    out += ["", "reference point, not a model: always answer no changes"]
    out += [
        f"{k} ({v[0]}): {_show(v)}" for k, v in nothing.items() if isinstance(v, tuple) and v[0]
    ]
    out += ["", "== paired bootstrap differences: mean of per-example (a - b) [95% CI]"]
    out.append(f"{'subset (n)':36}{'v2 - base':>28}{'v2 - v1c':>28}")
    for key, value in diffs["base"].items():
        out.append(
            f"{f'{key} ({value[0]})':36}"
            + "".join(f"{_show(diffs[o][key]):>28}" for o in ("base", "v1c"))
        )
    out += ["", "== failure categories: v2 replies scoring below 1.0 (counts, not exclusive)"]
    out += [f"{k:22}{v}" for k, v in count_failures(rows["v2"]).items()]
    out += [
        "",
        "CIs: percentile bootstrap, 1000 resamples, seed 5; the same example indices for every",
        "model. Examples are resampled one by one; that several come from the same package is",
        "ignored, so the intervals may be somewhat too narrow. Subset CIs are not corrected for",
        "the number of comparisons. seen_kinds_only=true includes every document with no errors.",
        "spurious % = replies with a non-empty change list, out of all documents that need none.",
        "not_found: a quoted original is not in the document. ambiguous_quote: it occurs twice or",
        "more. wrong_replacement: a change touches a gold span but does not fix it. extra_edit: a",
        "change touches no gold span. missing_edit: no change touches a required gold span.",
    ]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- models


def load_three(model_path: Path, v1c: Path, v2: Path):
    """(select(name) -> context manager, model, tokenizer). One base, two adapters."""
    model, tok = dev_check.load_models(model_path, v1c)
    model.load_adapter(v2, adapter_name="v2")
    model.eval()
    first = next(n for n in model.peft_config if n != "v2")

    def select(name: str):
        if name == "base":
            return model.disable_adapter()
        model.set_adapter(first if name == "v1c" else "v2")
        return contextlib.nullcontext()

    return select, model, tok


def check_switching(select, model, tok, dev: Path, saved: Path, limit: int) -> bool:
    examples = read_jsonl(dev)[:limit]
    ok = True
    replies = {}
    # v2 runs between the others, so a switch that did not take effect would show
    for name, saved_as in (("base", "base"), ("v2", None), ("v1c", "lora")):
        with select(name):
            replies[name] = [dev_check.generate(model, tok, e)[0] for e in examples]
        if saved_as:
            old = read_outputs(saved / f"dev_outputs.{saved_as}.jsonl")
            same = sum(
                r == old[e.id]["reply"] for e, r in zip(examples, replies[name], strict=True)
            )
            print(f"{name}: {same}/{len(examples)} replies identical to the saved dev replies")
            ok &= same == len(examples)
    for other in ("base", "v1c"):
        n = sum(a != b for a, b in zip(replies["v2"], replies[other], strict=True))
        print(f"v2 differs from {other} on {n}/{len(examples)} dev replies")
    return ok


# ---------------------------------------------------------------- main


def run(args: argparse.Namespace) -> int:
    adapters = (args.v1c_adapter.expanduser(), args.v2_adapter.expanduser())
    if not args.check_switching:
        data, out = args.data.expanduser(), args.out_dir.expanduser()
        report = out / REPORT_NAME
        if report.exists():
            print(f"refused: {report} exists; this evaluation runs once", file=sys.stderr)
            return 2
        meta_path = data.with_name(data.stem + ".meta.jsonl")
        record = HERE.parents[1] / "docs" / "doclm" / "EVAL2_HASH.txt"
        if not (hash_matches(data, record) and hash_matches(meta_path, record)):
            print("MISMATCH: eval2 differs from EVAL2_HASH.txt; stopping")
            return 3
        if _git("status", "--porcelain", "--", ":/scripts/doclm/*.py"):
            print("refused: commit the scripts before the eval2 run", file=sys.stderr)
            return 2
        header = {
            "hash check": "MATCH (eval2.jsonl and eval2.meta.jsonl equal EVAL2_HASH.txt)",
            "scripts commit": _git("rev-parse", "HEAD"),
            "v1c adapter": str(adapters[0]),
            "v2 adapter": str(adapters[1]),
        }
        for line in args.note or []:
            key, _, value = line.partition("=")
            header[key] = value

    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch

    if not torch.cuda.is_available():
        print("ERROR: no CUDA device", file=sys.stderr)
        return 4
    select, model, tok = load_three(args.model.expanduser(), *adapters)
    if args.check_switching:
        dev, saved = (Path(p).expanduser() for p in args.check_switching)
        if "heldout" in f"{dev} {saved}".lower() or "eval2" in f"{dev} {saved}".lower():
            print("refused: the switching check is for dev files only", file=sys.stderr)
            return 2
        return 0 if check_switching(select, model, tok, dev, saved, args.limit) else 5

    examples = read_jsonl(data)
    meta = [json.loads(x) for x in meta_path.read_text().splitlines()]
    seen = {m["id"]: m["seen_kinds_only"] for m in meta}
    out.mkdir(parents=True, exist_ok=True)
    outputs = {}
    for name in MODELS:
        path = out / f"eval2_outputs.{name}.jsonl"
        had = len(read_outputs(path))
        with select(name):
            outputs[name] = generate_all(
                examples, path, lambda ex: dev_check.generate(model, tok, ex)
            )
        print(f"{name}: {len(outputs[name])} outputs ({had} were already written)", flush=True)
    text = build_report(examples, seen, outputs, header)
    report.write_text(text, encoding="utf-8")
    print(text)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--v1c-adapter", type=Path, required=True)
    ap.add_argument("--v2-adapter", type=Path, required=True)
    ap.add_argument("--data", type=Path, help="eval2.jsonl")
    ap.add_argument("--out-dir", type=Path)
    ap.add_argument("--note", action="append", help="KEY=VALUE line for the report header")
    ap.add_argument("--check-switching", nargs=2, metavar=("DEV", "SAVED_DIR"))
    ap.add_argument("--limit", type=int, default=12, help="switching check only")
    args = ap.parse_args(argv)
    if not args.check_switching and not (args.data and args.out_dir):
        ap.error("--data and --out-dir are required")
    try:
        return run(args)
    except Exception as e:  # noqa: BLE001 - never let a traceback print data
        print(f"CRASH: {safe_error(e)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
