#!/usr/bin/env python3
"""Greedy generation on the v1c DEV set for the base model and for base + LoRA adapter.

This is not the held-out evaluation. It reads only the file given as --dev. The base is loaded
once in bf16, as serve_hf.py serves it; base outputs are made with the adapter switched off.

    ~/doclm-env/bin/python scripts/doclm/dev_check.py --dev ~/doclm-data/v1c/dev.jsonl \
        --model ~/doclm-models/Phi-4-mini-instruct --adapter ~/doclm-runs/v1c-lora/adapter \
        --out ~/doclm-runs/v1c-lora
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from schema import Example, read_jsonl
from scoring import build_messages, score_example

MAX_NEW_TOKENS = 512


def parses_as_json(reply: str) -> bool:
    try:
        json.loads(reply.strip())
    except json.JSONDecodeError:
        return False
    return True


def metrics(rows: Sequence[tuple[Example, str, bool]]) -> dict:
    """rows: (example, raw reply, whether the reply hit the token limit)."""
    scores = [(ex, score_example(ex, reply)) for ex, reply, _ in rows]
    empty = [s.total for ex, s in scores if not ex.reference["changes"]]
    edits = [s.total for ex, s in scores if ex.reference["changes"]]

    def mean(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 4) if values else None

    n = len(rows)
    return {
        "n": n,
        "json_parse_rate": mean([float(parses_as_json(reply)) for _, reply, _ in rows]),
        "schema_valid_rate": mean([float(bool(s.json_valid)) for _, s in scores]),
        "mean_score": mean([s.total for _, s in scores]),
        "n_empty_gold": len(empty),
        "mean_score_empty_gold": mean(empty),
        "n_with_changes": len(edits),
        "mean_score_with_changes": mean(edits),
        "hit_max_new_tokens": sum(hit for _, _, hit in rows),
    }


def load_models(model_path: Path, adapter: Path):
    """The base in bf16 plus the adapter on top. Base outputs: use model.disable_adapter()."""
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model_path)
    base = AutoModelForCausalLM.from_pretrained(model_path, dtype=torch.bfloat16).cuda()
    model = PeftModel.from_pretrained(base, adapter)
    model.eval()
    return model, tok


def generate(model, tok, ex: Example) -> tuple[str, int, bool]:
    """Greedy: (reply, new tokens, whether it ran into MAX_NEW_TOKENS without ending)."""
    import torch

    enc = tok.apply_chat_template(
        build_messages(ex), add_generation_prompt=True, return_tensors="pt", return_dict=True
    ).to("cuda")
    with torch.inference_mode():
        gen = model.generate(**enc, max_new_tokens=MAX_NEW_TOKENS, do_sample=False)
    new = gen[0][enc["input_ids"].shape[1] :]
    reply = tok.decode(new, skip_special_tokens=True)
    stopped = int(new[-1]) in (tok.eos_token_id, tok.convert_tokens_to_ids("<|end|>"))
    return reply, len(new), len(new) >= MAX_NEW_TOKENS and not stopped


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--dev", type=Path, required=True)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--adapter", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    if "heldout" in str(args.dev).lower():
        print("refused: dev_check is not the held-out evaluation", file=sys.stderr)
        return 2

    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch

    if not torch.cuda.is_available():
        print("ERROR: no CUDA device", file=sys.stderr)
        return 4
    examples = read_jsonl(args.dev.expanduser())
    out = args.out.expanduser()
    out.mkdir(parents=True, exist_ok=True)
    model, tok = load_models(args.model.expanduser(), args.adapter.expanduser())

    table = {}
    for name in ("base", "lora"):
        context = model.disable_adapter() if name == "base" else contextlib.nullcontext()
        rows, t0 = [], time.perf_counter()
        with context, (out / f"dev_outputs.{name}.jsonl").open("w") as f:
            for ex in examples:
                reply, n_new, hit = generate(model, tok, ex)
                score = score_example(ex, reply)
                rows.append((ex, reply, hit))
                f.write(
                    json.dumps(
                        {
                            "id": ex.id,
                            "reply": reply,
                            "new_tokens": n_new,
                            "hit_max_new_tokens": hit,
                            "score": score.total,
                            "items": score.items,
                            "note": score.note,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        table[name] = metrics(rows) | {"seconds": round(time.perf_counter() - t0, 1)}
        print(f"{name}: {json.dumps(table[name])}", flush=True)

    (out / "dev_check.json").write_text(json.dumps(table, indent=2) + "\n")
    print(f"\n{'metric':28}{'base':>10}{'lora':>10}")
    for key in table["base"]:
        print(f"{key:28}{table['base'][key]!s:>10}{table['lora'][key]!s:>10}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
