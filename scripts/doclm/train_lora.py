#!/usr/bin/env python3
"""LoRA / QLoRA training of Phi-4-mini-instruct on the v1c suggest_edits set.

The loss is on the assistant answer only (TRL prompt/completion rows, completion_only_loss).
A rerun of the same command resumes from the newest complete checkpoint in --out.

    ~/doclm-env/bin/python scripts/doclm/train_lora.py --data ~/doclm-data/v1c \
        --model ~/doclm-models/Phi-4-mini-instruct --out ~/doclm-runs/v1c-lora

--verify-only prints the tokenized text and loss mask of 3 examples and stops.
--smoke N runs N steps (use a separate --out) and prints peak VRAM, speed and a time estimate.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from schema import Example
from scoring import build_messages

SEED = 5
EVAL_STEPS = 50
QLORA_BELOW_FREE_GIB = 20
TARGET_MODULES = ("qkv_proj", "o_proj", "gate_up_proj", "down_proj")


def to_prompt_completion(chat: dict, record: dict) -> dict:
    """One chat row as TRL prompt/completion. The prompt must be what evaluation will send."""
    *prompt, answer = chat["messages"]
    if chat["id"] != record["id"] or answer["role"] != "assistant":
        raise ValueError(f"{chat['id']}: chat row does not match its record")
    if prompt != build_messages(Example.from_dict(record)):
        raise ValueError(f"{chat['id']}: training prompt differs from the evaluation prompt")
    return {"prompt": prompt, "completion": [answer]}


def load_rows(data: Path, split: str) -> list[dict]:
    recs = [json.loads(x) for x in (data / f"{split}.jsonl").read_text().splitlines()]
    chats = [json.loads(x) for x in (data / f"{split}.chat.jsonl").read_text().splitlines()]
    return [to_prompt_completion(c, r) for c, r in zip(chats, recs, strict=True)]


def step_plan(rows: int, batch: int, accum: int, epochs: int) -> tuple[int, int]:
    """(optimizer steps, warmup steps at 5%), counted the way transformers' Trainer counts."""
    total = math.ceil(math.ceil(rows / batch) / accum) * epochs
    return total, math.ceil(0.05 * total)


def eval_points(total: int, every: int) -> list[int]:
    return sorted({*range(every, total + 1, every), total})


def estimate_seconds(steps: int, per_step: float, evals: int, per_eval: float) -> float:
    return steps * per_step + evals * per_eval


def last_checkpoint(out: Path) -> Path | None:
    """Newest checkpoint that was fully written (trainer_state.json is saved with it)."""
    found = [
        (int(p.name.split("-")[1]), p)
        for p in out.glob("checkpoint-*")
        if (p / "trainer_state.json").exists()
    ]
    return max(found)[1] if found else None


def _print_mask_check(trainer, tok, count: int = 3) -> None:
    """Uses the trainer's own dataset and collator, so this is what the loss really sees."""
    end = tok.convert_tokens_to_ids("<|end|>")
    rows = load_rows(trainer.data_path, "train")
    for i in range(count):
        batch = trainer.data_collator([trainer.train_dataset[i]])
        ids, labels = batch["input_ids"][0].tolist(), batch["labels"][0].tolist()
        mask = [int(x != -100) for x in labels]
        start = mask.index(1)
        loss_ids = [t for t, m in zip(ids, mask, strict=True) if m]
        loss_text = tok.decode(loss_ids)
        want = rows[i]["completion"][0]["content"] + "<|end|>" + tok.eos_token
        prompt_ids = tok.apply_chat_template(
            rows[i]["prompt"], add_generation_prompt=True, return_dict=True
        )["input_ids"]
        print(f"\n===== mask check, train row {i}: {len(ids)} tokens, {sum(mask)} in the loss")
        print("--- tokenized text (decoded input_ids):")
        print(tok.decode(ids))
        print("--- loss mask, one digit per token (1 = counted):")
        print("".join(map(str, mask)))
        print("--- tokens around the boundary (token, mask):")
        for j in range(max(0, start - 4), min(len(ids), start + 5)):
            print(f"  {j:4d} {tok.decode([ids[j]])!r:>16} {mask[j]}")
        print(f"  last two: {[(tok.decode([ids[j]]), mask[j]) for j in (-2, -1)]}")
        print("--- text counted in the loss:")
        print(loss_text)
        checks = {
            "loss text is exactly the answer + <|end|> + eos": loss_text == want,
            "mask is one contiguous block to the end": all(mask[start:]),
            "unmasked prefix equals the inference prompt": ids[:start] == prompt_ids,
            "<|end|> is counted": end in loss_ids,
            "labels equal input ids where counted": all(
                lab == t for t, lab in zip(ids, labels, strict=True) if lab != -100
            ),
        }
        for name, ok in checks.items():
            print(f"  {'PASS' if ok else 'FAIL'}: {name}")
        if not all(checks.values()):
            raise SystemExit("loss mask check failed; not training")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--max-len", type=int, default=1024)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--accum", type=int, default=2)
    ap.add_argument("--smoke", type=int, default=0)
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args(argv)
    data, out = args.data.expanduser(), args.out.expanduser()
    if (out / "adapter" / "adapter_config.json").exists():
        print(f"refused: {out}/adapter already exists", file=sys.stderr)
        return 2

    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    from datasets import Dataset
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
        BitsAndBytesConfig,
        TrainerCallback,
    )
    from trl import SFTConfig, SFTTrainer

    if not torch.cuda.is_available():
        print("ERROR: no CUDA device; refusing to train on CPU", file=sys.stderr)
        return 4
    free, total_vram = torch.cuda.mem_get_info()
    use_4bit = free / 2**30 < QLORA_BELOW_FREE_GIB
    print(
        f"GPU {torch.cuda.get_device_name(0)}: {free / 2**30:.1f} GiB free of "
        f"{total_vram / 2**30:.1f} -> {'4-bit QLoRA' if use_4bit else 'bf16 LoRA'}",
        flush=True,
    )

    train_rows, dev_rows = load_rows(data, "train"), load_rows(data, "dev")
    tok = AutoTokenizer.from_pretrained(args.model.expanduser())
    quant = (
        BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.bfloat16,
        )
        if use_4bit
        else None
    )
    model = AutoModelForCausalLM.from_pretrained(
        args.model.expanduser(),
        dtype=torch.bfloat16,
        quantization_config=quant,
        device_map={"": 0},
    )
    linear = sorted(
        {
            name.rsplit(".", 1)[-1]
            for name, mod in model.named_modules()
            if isinstance(mod, torch.nn.Linear)
        }
    )
    print(f"linear module names in the model: {linear}")
    if set(TARGET_MODULES) != set(linear) - {"lm_head"}:
        raise SystemExit(f"target modules {TARGET_MODULES} are not all linear modules but lm_head")
    if use_4bit:
        model = prepare_model_for_kbit_training(
            model,
            use_gradient_checkpointing=True,
            gradient_checkpointing_kwargs={"use_reentrant": False},
        )
    model.config.use_cache = False
    model = get_peft_model(
        model,
        LoraConfig(
            r=16,
            lora_alpha=32,
            lora_dropout=0.05,
            bias="none",
            task_type="CAUSAL_LM",
            target_modules=list(TARGET_MODULES),
        ),
    )
    model.print_trainable_parameters()

    total, warmup = step_plan(len(train_rows), args.batch, args.accum, args.epochs)
    every = EVAL_STEPS
    print(
        f"train {len(train_rows)}, dev {len(dev_rows)}; per-device batch {args.batch} x accum "
        f"{args.accum} = {args.batch * args.accum}; {total} steps, {warmup} warmup; "
        f"evals at {eval_points(total, every)}",
        flush=True,
    )
    config = SFTConfig(
        output_dir=str(out),
        learning_rate=2e-4,
        lr_scheduler_type="cosine",
        warmup_steps=warmup,
        num_train_epochs=args.epochs,
        max_steps=-1,
        per_device_train_batch_size=args.batch,
        per_device_eval_batch_size=args.batch,
        gradient_accumulation_steps=args.accum,
        max_length=args.max_len,
        completion_only_loss=True,
        bf16=True,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        seed=SEED,
        data_seed=SEED,
        eval_strategy="steps",
        eval_steps=every,
        save_strategy="steps",
        save_steps=every,
        # with load_best_model_at_end the best one is protected inside this limit
        save_total_limit=4,
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        greater_is_better=False,
        logging_steps=5,
        report_to=[],
        disable_tqdm=True,
    )

    class FinalStep(TrainerCallback):
        """Evaluate and save the last step too, so the final weights can be chosen as best."""

        def on_step_end(self, a, state, control, **kw):
            if state.global_step >= state.max_steps:
                control.should_evaluate = control.should_save = True
            return control

    class Timing(TrainerCallback):
        """Per-step wall time without evaluation; prints each log line for train.log."""

        def __init__(self):
            self.steps: list[float] = []
            self.evals: list[float] = []

        def on_step_begin(self, a, state, control, **kw):
            self.t0 = time.perf_counter()

        def on_step_end(self, a, state, control, **kw):
            torch.cuda.synchronize()
            self.steps.append(time.perf_counter() - self.t0)
            self.t_end = time.perf_counter()

        def on_evaluate(self, a, state, control, **kw):
            self.evals.append(time.perf_counter() - self.t_end)

        def on_log(self, a, state, control, logs=None, **kw):
            print(f"step {state.global_step}/{state.max_steps} {json.dumps(logs)}", flush=True)

    timing = Timing()
    callbacks = [FinalStep(), timing]
    if args.smoke:

        class Stop(TrainerCallback):
            def on_step_end(self, a, state, control, **kw):
                if state.global_step >= args.smoke:
                    control.should_evaluate = control.should_training_stop = True
                return control

        callbacks.append(Stop())
    trainer = SFTTrainer(
        model=model,
        args=config,
        train_dataset=Dataset.from_list(train_rows),
        eval_dataset=Dataset.from_list(dev_rows),
        processing_class=tok,
        callbacks=callbacks,
    )
    trainer.data_path = data
    lengths = [
        len(x) for ds in (trainer.train_dataset, trainer.eval_dataset) for x in ds["input_ids"]
    ]
    print(
        f"rows after tokenization: {len(lengths)}; longest {max(lengths)} tokens "
        f"(max_length {args.max_len})"
    )
    if len(lengths) != len(train_rows) + len(dev_rows) or max(lengths) >= args.max_len:
        raise SystemExit("a row was dropped or reaches max_length")
    _print_mask_check(trainer, tok)
    if args.verify_only:
        return 0

    resume = last_checkpoint(out)
    print(f"resuming from {resume}" if resume else "starting from scratch", flush=True)
    torch.cuda.reset_peak_memory_stats()
    t0 = time.perf_counter()
    result = trainer.train(resume_from_checkpoint=str(resume) if resume else None)
    wall = time.perf_counter() - t0
    vram = {
        "peak_allocated_mib": torch.cuda.max_memory_allocated() // 2**20,
        "peak_reserved_mib": torch.cuda.max_memory_reserved() // 2**20,
    }
    if args.smoke:
        per_step = sum(timing.steps[1:]) / max(1, len(timing.steps) - 1)
        per_eval = timing.evals[-1] if timing.evals else 0.0
        n_evals = len(eval_points(total, every))
        guess = estimate_seconds(total, per_step, n_evals, per_eval)
        print(
            f"SMOKE ok: {len(timing.steps)} steps, {per_step:.2f} s/step (first step "
            f"{timing.steps[0]:.2f} s left out), one eval {per_eval:.1f} s, {json.dumps(vram)}; "
            f"estimate for {total} steps and {n_evals} evals: {guess / 60:.1f} min plus loading "
            "and checkpoint writes"
        )
        return 0

    trainer.save_model(str(out / "adapter"))  # the best checkpoint's weights are loaded by now
    state = trainer.state
    summary = {
        "mode": "4-bit QLoRA" if use_4bit else "bf16 LoRA",
        "train_rows": len(train_rows),
        "dev_rows": len(dev_rows),
        "epochs": args.epochs,
        "max_length": args.max_len,
        "per_device_batch": args.batch,
        "grad_accum": args.accum,
        "total_steps": state.global_step,
        "warmup_steps": warmup,
        "resumed_from": str(resume) if resume else None,
        "train_wall_seconds_this_session": round(wall, 1),
        "train_runtime_reported": result.metrics.get("train_runtime"),
        "best_checkpoint": state.best_model_checkpoint,
        "best_eval_loss": state.best_metric,
        "best_step": state.best_global_step,
        **vram,
        "log_history": state.log_history,
    }
    (out / "train_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(
        f"DONE: best step {state.best_global_step}, eval_loss {state.best_metric}; "
        f"{wall / 60:.1f} min; adapter in {out / 'adapter'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
