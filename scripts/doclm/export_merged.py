#!/usr/bin/env python3
"""Merge the LoRA adapter into the bf16 base, save it, and check the merged model against the
adapter on dev examples (same greedy decoding and token limit as dev_check.py).

    ~/doclm-env/bin/python scripts/doclm/export_merged.py \
        --model ~/doclm-models/Phi-4-mini-instruct --adapter ~/doclm-runs/v2-lora/adapter \
        --out ~/doclm-models/docLM-v2-merged --dev ~/doclm-data/v2/dev.jsonl \
        --check-file ~/doclm-runs/v2-lora/MERGE_CHECK.json

The dev set chose the checkpoint, so its scores here show that the two models match. They are
not a performance figure. Prints counts and means only.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

import dev_check
from schema import Example, read_jsonl
from scoring import score_example

LICENCE_FILES = ("LICENSE", "NOTICE.md")  # MIT: the notice travels with the weights


def compare(examples: Sequence[Example], adapter: Sequence[str], merged: Sequence[str]) -> dict:
    a = [score_example(e, r).total for e, r in zip(examples, adapter, strict=True)]
    m = [score_example(e, r).total for e, r in zip(examples, merged, strict=True)]
    n = len(examples)
    same = sum(x == y for x, y in zip(adapter, merged, strict=True))
    return {
        "n": n,
        "exact_match": same,
        "exact_match_rate": round(same / n, 4),
        "mean_score_adapter": round(sum(a) / n, 4),
        "mean_score_merged": round(sum(m) / n, 4),
        "examples_with_a_different_score": sum(x != y for x, y in zip(a, m, strict=True)),
        "mean_abs_score_diff": round(sum(abs(x - y) for x, y in zip(a, m, strict=True)) / n, 4),
    }


def refusal(out: Path, check_file: Path) -> str | None:
    for path in (out, check_file):
        if path.exists():
            return f"{path} exists; nothing is overwritten"
    return None


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    for name in ("model", "adapter", "out", "dev", "check-file"):
        ap.add_argument(f"--{name}", type=Path, required=True)
    args = ap.parse_args(argv)
    model_path, adapter, out, dev, check_file = (
        getattr(args, n).expanduser() for n in ("model", "adapter", "out", "dev", "check_file")
    )
    if why := refusal(out, check_file):
        print(f"refused: {why}", file=sys.stderr)
        return 2
    if "heldout" in str(dev).lower() or "eval2" in str(dev).lower():
        print("refused: the equivalence check is for dev files only", file=sys.stderr)
        return 2

    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    if not torch.cuda.is_available():
        print("ERROR: no CUDA device", file=sys.stderr)
        return 4
    examples = read_jsonl(dev)

    # 1. adapter replies, then merge the same loaded weights and save them
    model, tok = dev_check.load_models(model_path, adapter)
    adapter_replies = [dev_check.generate(model, tok, e)[0] for e in examples]
    merged = model.merge_and_unload()
    merged.save_pretrained(out, safe_serialization=True)
    tok.save_pretrained(out)
    for name in LICENCE_FILES:
        shutil.copyfile(model_path / name, out / name)
    del model, merged
    gc.collect()
    torch.cuda.empty_cache()

    # 2. load what was written to disk, with its own tokenizer
    tok2 = AutoTokenizer.from_pretrained(out)
    fresh = AutoModelForCausalLM.from_pretrained(out, dtype=torch.bfloat16).cuda().eval()
    merged_replies = [dev_check.generate(fresh, tok2, e)[0] for e in examples]

    result = compare(examples, adapter_replies, merged_replies) | {
        "dev_file": str(dev),
        "adapter": str(adapter),
        "merged_model": str(out),
        "settings": f"greedy, max_new_tokens {dev_check.MAX_NEW_TOKENS}, bf16",
        "note": "dev2 chose the checkpoint: these scores show equivalence, not performance",
    }
    check_file.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
