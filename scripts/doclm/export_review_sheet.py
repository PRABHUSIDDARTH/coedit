#!/usr/bin/env python3
"""Write a CSV for human review of a training build. Reads ONLY the two training files.

  python3 scripts/doclm/export_review_sheet.py --dir <build dir>          # train.jsonl, train.meta.jsonl
  python3 scripts/doclm/export_review_sheet.py --train <file> --meta <file> --out sheet.csv

Columns: id, task, document, model_output_or_gold, key_facts, verdict, note, or with --gold-layout:
id, task, document, gold, verdict, note. --sample N --sample-seed S picks N rows at random.
`verdict` and `note` are left blank for the reviewer. For summarize, model_output_or_gold is the kept model summary; for
suggest_edits it is the gold JSON. No held-out file is read: any path whose name (after following
links) contains "heldout" is refused before it is opened, and a held-out record stops the export.
Exit 0 = written, 2 = usage or data error. Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from pathlib import Path
from typing import Any

COLUMNS = ("id", "task", "document", "model_output_or_gold", "key_facts", "verdict", "note")
GOLD_COLUMNS = ("id", "task", "document", "gold", "verdict", "note")  # --gold-layout


def _check_name(path: Path) -> None:
    for name in (path.name, path.resolve().name):
        if "heldout" in name.lower():
            raise ValueError(f"refusing a held-out file: {path}")


def _read_lines(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def review_rows(
    train: list[dict[str, Any]],
    meta: list[dict[str, Any]],
    columns: tuple[str, ...] = COLUMNS,
) -> list[dict[str, str]]:
    by_id = {m["id"]: m for m in meta}
    rows = []
    for ex in train:
        if ex.get("split") != "train":
            raise ValueError(f"{ex.get('id')}: split is {ex.get('split')!r}, not 'train'")
        if ex["id"] not in by_id:
            raise ValueError(f"{ex['id']}: no line in the meta file")
        ref = ex["reference"]
        output = ref["text"] if "text" in ref else json.dumps(ref, ensure_ascii=False)
        row = {
            "id": ex["id"],
            "task": ex["task"],
            "document": ex["input"]["document"],
            "model_output_or_gold": output,
            "gold": output,
            "key_facts": "; ".join(by_id[ex["id"]].get("key_facts", [])),
            "verdict": "",
            "note": "",
        }
        rows.append({c: row[c] for c in columns})
    return rows


def sample_rows(rows: list[dict[str, str]], n: int, seed: int) -> list[dict[str, str]]:
    """`n` rows chosen at random with a fixed seed (all of them, shuffled, if there are fewer)."""
    return random.Random(seed).sample(rows, min(n, len(rows)))  # noqa: S311 (data sampling)


def write_sheet(path: Path, rows: list[dict[str, str]], columns: tuple[str, ...] = COLUMNS) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--dir", help="build directory holding train.jsonl and train.meta.jsonl")
    ap.add_argument("--train", help="training file (overrides <dir>/train.jsonl)")
    ap.add_argument("--meta", help="sidecar file (overrides <dir>/train.meta.jsonl)")
    ap.add_argument("--out", help="CSV to write (default: review_sheet.csv next to the train file)")
    ap.add_argument(
        "--gold-layout", action="store_true", help="columns: " + ", ".join(GOLD_COLUMNS)
    )
    ap.add_argument("--sample", type=int, help="write this many randomly chosen rows")
    ap.add_argument("--sample-seed", type=int, default=0)
    args = ap.parse_args(argv)
    if not args.dir and not (args.train and args.meta):
        ap.error("give --dir, or both --train and --meta")
    base = Path(args.dir or ".").expanduser()
    train = Path(args.train).expanduser() if args.train else base / "train.jsonl"
    meta = Path(args.meta).expanduser() if args.meta else base / "train.meta.jsonl"
    out = Path(args.out).expanduser() if args.out else train.parent / "review_sheet.csv"
    try:
        for p in (train, meta, out):
            _check_name(p)
        if out.resolve() in (train.resolve(), meta.resolve()):
            raise ValueError("--out would overwrite an input file")
        columns = GOLD_COLUMNS if args.gold_layout else COLUMNS
        rows = review_rows(_read_lines(train), _read_lines(meta), columns)
        if args.sample is not None:
            rows = sample_rows(rows, args.sample, args.sample_seed)
        write_sheet(out, rows, columns)
    except (OSError, ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"wrote {len(rows)} rows to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
