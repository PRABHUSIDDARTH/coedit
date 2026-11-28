#!/usr/bin/env python3
"""One extra, report-only run of the frozen held-out set: base + v2 adapter, aggregates only.

heldout_eval.py's loading, generation, scoring and aggregation, run once for v2 with the adapter on
for all six tasks, as the v1c run did. Base and v1c are NOT rerun: their numbers are copied from
the existing HELDOUT_REPORT.txt. Nothing printed or reported holds document, gold or reply text,
or example ids. Raw replies go only to heldout_outputs.v2.jsonl. A finished report is never
overwritten.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import dev_check
from heldout_eval import (
    _git,
    aggregate,
    count_failures,
    generate_all,
    hash_matches,
    read_outputs,
    safe_error,
)
from schema import Example, read_jsonl

HERE = Path(__file__).resolve().parent
REPORT_NAME = "HELDOUT_V2_REPORT.txt"
# HELDOUT_REPORT.txt table rows: 38 characters of name, then 20 for base and 20 for lora
_KEY, _COL = 38, 20


def parse_report(text: str) -> dict[str, dict[str, dict[str, str]]]:
    """{group: {"base": {metric: value}, "lora": {...}}} from a heldout_eval report."""
    out: dict[str, dict[str, dict[str, str]]] = {}
    group = None
    for line in text.splitlines():
        if line.startswith("== "):
            group = line.strip("= ")
        elif group and line.startswith("metric ") and line.split() == ["metric", "base", "lora"]:
            out[group] = {"base": {}, "lora": {}}
        elif group in out and len(line) == _KEY + 2 * _COL:
            key = line[:_KEY].strip()
            out[group]["base"][key] = line[_KEY : _KEY + _COL].strip()
            out[group]["lora"][key] = line[_KEY + _COL :].strip()
        elif not line.strip():
            group = None
    if not out:
        raise ValueError("no result tables found in the earlier report")
    return out


def build_report(
    examples: Sequence[Example],
    outputs: dict[str, dict],
    old: dict[str, dict[str, dict[str, str]]],
    header: dict[str, str],
) -> str:
    rows = [(e, outputs[e.id]["reply"], outputs[e.id]["hit_max_new_tokens"]) for e in examples]
    tasks = sorted({e.task for e in examples})
    groups = [*tasks, "overall"]
    if set(groups) != set(old):
        raise ValueError("the earlier report does not cover the same task groups")
    new = {g: aggregate([r for r in rows if g in ("overall", r[0].task)]) for g in groups}
    for g in groups:
        if str(new[g]["n"]) != old[g]["base"]["n"]:
            raise ValueError("a group has a different number of examples than the earlier report")
    sizes = sorted(new[t]["n"] for t in tasks)
    size = f"{len(examples)} examples, examples per task: {sizes[0]} to {sizes[-1]}."
    out = [
        "docLM held-out: v2-lora beside the earlier base and v1c-lora numbers (aggregates only)",
        "This is for information only. Nothing was tuned or chosen with it.",
        f"The held-out set is tiny: {size}",
        "It is a frozen, Claude-drafted set, not human-reviewed.",
        "v2-lora here has its adapter ON for all six tasks (as the v1c-lora run did), although it",
        "was trained on suggest_edits only and scoped serving uses it for that task alone.",
        "The intervals are unpaired, one per column: overlap or non-overlap is not a test.",
        "base and v1c-lora columns are copied from HELDOUT_REPORT.txt (single earlier run).",
        "",
    ]
    out += [f"{k}: {v}" for k, v in header.items()]
    for g in groups:
        out += ["", f"== {g} ==", f"{'metric':38}{'base':>20}{'v1c-lora':>20}{'v2-lora':>20}"]
        for key, value in new[g].items():
            out.append(
                f"{key:38}{old[g]['base'].get(key, '-'):>20}"
                f"{old[g]['lora'].get(key, '-'):>20}{value!s:>20}"
            )
    out += [
        "",
        "ci95 = percentile bootstrap of the mean, 1000 resamples, seed 5.",
        "",
        "== failure categories: v2-lora suggest_edits below 1.0 (counts, not exclusive) ==",
    ]
    out += [f"{k:22}{v}" for k, v in count_failures(rows).items()]
    return "\n".join(out) + "\n"


def run(args: argparse.Namespace) -> int:
    data, out = args.data.expanduser(), args.out_dir.expanduser()
    report = out / REPORT_NAME
    if report.exists():
        print(f"refused: {report} exists; this run happens once", file=sys.stderr)
        return 2
    if not hash_matches(data, HERE.parents[1] / "docs" / "doclm" / "HELDOUT_HASH.txt"):
        print("MISMATCH: the held-out file differs from HELDOUT_HASH.txt; stopping")
        return 3
    if _git("status", "--porcelain", "--", ":/scripts/doclm/*.py"):
        print("refused: commit the scripts before the held-out run", file=sys.stderr)
        return 2
    old = parse_report(args.old_report.expanduser().read_text(encoding="utf-8"))
    header = {
        "hash check": "MATCH (sha256 equals docs/doclm/HELDOUT_HASH.txt)",
        "overlap check (v2 train)": args.overlap_line,
        "scripts commit": _git("rev-parse", "HEAD"),
        "adapter": str(args.adapter.expanduser()),
        "settings": f"greedy, max_new_tokens {dev_check.MAX_NEW_TOKENS}, bf16 base",
    }

    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch

    if not torch.cuda.is_available():
        print("ERROR: no CUDA device", file=sys.stderr)
        return 4
    examples = read_jsonl(data)
    model, tok = dev_check.load_models(args.model.expanduser(), args.adapter.expanduser())
    path = out / "heldout_outputs.v2.jsonl"
    had = len(read_outputs(path))
    outputs = generate_all(examples, path, lambda ex: dev_check.generate(model, tok, ex))
    print(f"v2: {len(outputs)} outputs ({had} were already written)", flush=True)
    text = build_report(examples, outputs, old, header)
    report.write_text(text, encoding="utf-8")
    print(text)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--adapter", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--old-report", type=Path, required=True)
    ap.add_argument("--overlap-line", required=True)
    try:
        return run(ap.parse_args(argv))
    except Exception as e:  # noqa: BLE001 - never let a traceback print data
        print(f"CRASH: {safe_error(e)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
