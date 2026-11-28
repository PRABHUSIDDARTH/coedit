#!/usr/bin/env python3
"""Build v2: eval2 and dev2 from human text, and train2 = 60% human text + 40% v1c.

Reads the pool written by human_pool.py and the finished v1c train split (never written to).
Prints and reports counts only: no document, gold or CSV text. eval2 is hashed and made
read-only, and a build is refused once its hash file exists.

    python3 scripts/doclm/build_v2.py --pool ~/doclm-data/v2/pool.jsonl \
        --v1c ~/doclm-data/v1c --out ~/doclm-data/v2 --hash-file docs/doclm/EVAL2_HASH.txt
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import data_filters as F
import error_injector_v2 as V
import human_pool as P
from schema import Example
from scoring import build_messages

SEED = 5
N_EVAL, N_DEV, N_TRAIN_HUMAN = 150, 100, 1200
HELD_CAP = 5  # most paragraphs one package may give to eval2 or dev2
HUMAN_SHARE = 0.6
REVIEW_ROWS = 40
PARTS = {  # name -> (id prefix, record split, unseen kinds, caps, injection seed)
    "eval2": ("docllm-eval2", "heldout", True, V.EVAL_CAPS_NO_TENSE, SEED + 1),
    "dev": ("docllm-dev2-human", "train", False, V.TRAIN_CAPS_NO_TENSE, SEED + 2),
    "train": ("docllm-train2-human", "train", False, V.TRAIN_CAPS_NO_TENSE, SEED + 3),
}


class Refused(Exception):
    pass


def chat_row(record: dict, changes: Sequence[dict]) -> dict:
    """The v1c chat format: the evaluation prompt plus the gold as the assistant's answer."""
    answer = json.dumps({"changes": list(changes)}, ensure_ascii=False)
    prompt = build_messages(Example.from_dict(record))
    return {"id": record["id"], "messages": [*prompt, {"role": "assistant", "content": answer}]}


def _dumps(row: dict) -> str:
    return json.dumps(row, ensure_ascii=False, sort_keys=True)


def human_part(name: str, rows: Sequence[dict], vocab: frozenset[str]):
    """(record lines, chat lines, meta dicts, injector stats) for one human-text part."""
    prefix, split, extra, caps, seed = PARTS[name]
    docs, stats = V.build_docs(
        [r["text"] for r in rows], extra=extra, seed=seed, vocab=vocab, caps=caps
    )
    records, chats, metas = [], [], []
    for n, (row, doc) in enumerate(zip(rows, docs, strict=True), 1):
        rec = V.to_record(f"{prefix}-{n:04d}", split, f"human-{row['type']}", doc)
        Example.from_dict(rec)
        meta = {
            "id": rec["id"],
            "origin": "human",
            "error_kinds": doc.kinds,
            "source_type": row["type"],
            "source_file": row["file"],
            "source_group": row["group"],
        }
        if extra:
            meta["seen_kinds_only"] = V.seen_kinds_only(doc.kinds)
        records.append(_dumps(rec))
        chats.append(json.dumps(chat_row(rec, doc.changes), ensure_ascii=False))
        metas.append(meta)
    return records, chats, metas, stats


def v1c_sample(v1c: Path, n: int):
    """n v1c train rows (seed 5), each line copied exactly."""
    files = {s: (v1c / f"train{s}.jsonl").read_text(encoding="utf-8").splitlines()
             for s in ("", ".chat", ".meta")}  # fmt: skip
    ids = [json.loads(x)["id"] for x in files[""]]
    for lines in files.values():
        if [json.loads(x)["id"] for x in lines] != ids:
            raise ValueError("v1c train files do not line up")
    if n > len(ids):
        raise ValueError(f"v1c has {len(ids)} train rows; {n} needed")
    keep = sorted(random.Random(SEED).sample(range(len(ids)), n))  # noqa: S311
    metas = []
    for i in keep:
        meta = json.loads(files[".meta"][i])
        metas.append({"id": ids[i], "origin": "v1c", "error_kinds": meta["error_kinds"]})
    return [files[""][i] for i in keep], [files[".chat"][i] for i in keep], metas


def mix_stats(records: Sequence[str], metas: Sequence[dict]) -> dict:
    kinds = Counter(k for m in metas for k in m["error_kinds"])
    total = sum(kinds.values())
    empty = sum(not json.loads(x)["reference"]["changes"] for x in records)
    return {
        "docs": len(records),
        "errors": total,
        "empty_docs": empty,
        "empty_share": round(empty / len(records), 4),
        "kind_counts": dict(kinds.most_common()),
        "kind_share": {k: round(n / total, 4) for k, n in kinds.most_common()},
    }


def _source_mix(rows: Sequence[dict]) -> dict:
    return {
        "paragraphs": len(rows),
        "files": len({r["file"] for r in rows}),
        "packages": len({r["group"] for r in rows}),
        "by_type": dict(sorted(Counter(r["type"] for r in rows).items())),
    }


def _lines(path: Path, lines: Sequence[str]) -> None:
    path.write_text("".join(x + "\n" for x in lines), encoding="utf-8")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_review_sheet(path: Path, records: Sequence[str], n: int) -> None:
    picked = random.Random(SEED).sample(list(records), min(n, len(records)))  # noqa: S311
    with path.open("w", newline="", encoding="utf-8") as f:
        sheet = csv.writer(f)
        sheet.writerow(["document", "gold", "note"])
        for line in picked:
            rec = json.loads(line)
            gold = json.dumps(rec["reference"]["changes"], ensure_ascii=False)
            sheet.writerow([rec["input"]["document"], gold, ""])


def build(
    *,
    pool: Sequence[dict],
    v1c: Path,
    out: Path,
    hash_file: Path,
    n_train_human: int = N_TRAIN_HUMAN,
) -> dict:
    out, v1c = out.resolve(), v1c.resolve()
    if hash_file.exists() or (out / "eval2.jsonl").exists():
        raise Refused("eval2 already exists (hash file or eval2.jsonl); it is never rebuilt")
    if out == v1c or v1c in out.parents:
        raise Refused("the output folder must not be v1c or inside it")
    vocab = F.load_vocab()
    eval_rows, dev_rows, train_rows, dropped = P.split_pool(
        pool, n_eval=N_EVAL, n_dev=N_DEV, cap=HELD_CAP, seed=SEED
    )
    available = len(train_rows)
    wanted = min(n_train_human, available)
    chosen = sorted(random.Random(SEED).sample(range(available), wanted))  # noqa: S311
    rows = {"eval2": eval_rows, "dev": dev_rows, "train": [train_rows[i] for i in chosen]}
    parts = {name: human_part(name, rows[name], vocab) for name in PARTS}

    n_v1c = round(wanted * (1 - HUMAN_SHARE) / HUMAN_SHARE)
    old_records, old_chats, old_metas = v1c_sample(v1c, n_v1c)
    records, chats, metas, train_stats = parts["train"]
    mixed = list(zip(records + old_records, chats + old_chats, metas + old_metas, strict=True))
    random.Random(SEED).shuffle(mixed)  # noqa: S311

    shared = {}
    for a, b in (("eval2", "train"), ("eval2", "dev"), ("dev", "train")):
        shared[f"{a}/{b}"] = {
            key: len({r[key] for r in rows[a]} & {r[key] for r in rows[b]})
            for key in ("file", "group")
        }
    if any(n for pair in shared.values() for n in pair.values()):
        raise ValueError("a source file or package is in two parts")

    out.mkdir(parents=True, exist_ok=True)
    for name in ("train", "dev", "eval2"):
        if name == "train":
            recs, talk, info = (list(x) for x in zip(*mixed, strict=True))
        else:
            recs, talk, info, _ = parts[name]
        _lines(out / f"{name}.jsonl", recs)
        _lines(out / f"{name}.chat.jsonl", talk)
        _lines(out / f"{name}.meta.jsonl", [_dumps(m) for m in info])

    eval_records, _, eval_metas, eval_stats = parts["eval2"]
    unseen = [m for m in eval_metas if not m["seen_kinds_only"]]
    eval_empty = sum(not json.loads(x)["reference"]["changes"] for x in eval_records)
    report = {
        "split_seed": SEED,
        "held_out_cap_per_package": HELD_CAP,
        "source_mix": {
            "eval2": _source_mix(eval_rows),
            "dev2": _source_mix(dev_rows),
            "train2_available": _source_mix(train_rows),
            "train2_used": _source_mix(rows["train"]),
            "dropped_leftovers_of_held_out_packages": len(dropped),
        },
        "shared_between_parts": shared,
        "train2_human": train_stats,
        "dev2": parts["dev"][3],
        "eval2": eval_stats
        | {
            "docs_seen_kinds_only_true": len(eval_metas) - len(unseen),
            "of_which_empty": eval_empty,
            "docs_seen_kinds_only_false": len(unseen),
        },
        "train2_combined": mix_stats([m[0] for m in mixed], [m[2] for m in mixed]),
        "train2_origin": {"human": wanted, "v1c": n_v1c, "v1c_seed": SEED},
        "train2_human_mix": mix_stats(records, metas),
        "train2_v1c_mix": mix_stats(old_records, old_metas),
    }
    (out / "BUILD_REPORT.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    write_review_sheet(out / "eval2_review.csv", eval_records, REVIEW_ROWS)

    frozen = [out / f"eval2{s}.jsonl" for s in ("", ".meta", ".chat")]
    hash_file.parent.mkdir(parents=True, exist_ok=True)
    hash_file.write_text(
        "".join(f"{_sha(p)}  {p.name}\n" for p in frozen) + "frozen: eval2 of build v2\n",
        encoding="utf-8",
    )
    for path in frozen:
        os.chmod(path, 0o444)
    sums = "".join(
        f"{_sha(p)}  {p.name}\n" for p in sorted(out.glob("*.jsonl")) if p.name != "pool.jsonl"
    )
    (out / "SHA256SUMS").write_text(sums, encoding="utf-8")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--pool", type=Path, required=True)
    ap.add_argument("--v1c", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--hash-file", type=Path, required=True)
    ap.add_argument("--n-train-human", type=int, default=N_TRAIN_HUMAN)
    args = ap.parse_args(argv)
    pool = [json.loads(x) for x in args.pool.expanduser().read_text().splitlines()]
    try:
        report = build(
            pool=pool,
            v1c=args.v1c.expanduser(),
            out=args.out.expanduser(),
            hash_file=args.hash_file.expanduser(),
            n_train_human=args.n_train_human,
        )
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
