#!/usr/bin/env python3
"""The CPU gate for a quantized (GGUF) docLM served by llama.cpp's llama-server on loopback.

Only aggregates are printed or written to a report: no document, gold or reply text and no ids.
Prompts, scorer, token limit and bootstrap are the existing scripts'. The gate compares the
quantized model with ITS OWN unquantized replies on the same set (V3_PLAN.md, change 6).

  cpu_gate.py template --data .../dev.jsonl --tokenizer MODEL_DIR     # same prompt tokens?
  cpu_gate.py run --data SET.jsonl --hash-file HASHES --unquantized OUTPUTS.jsonl --out-dir DIR
  cpu_gate.py measure --server-pid PID --out FILE                     # speed, memory, latency

All take --url (default http://127.0.0.1:8010).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.request
from collections.abc import Sequence
from pathlib import Path

import dev_check
from eval2_run import model_metrics
from heldout_eval import _git, bootstrap_ci, generate_all, hash_matches, read_outputs, safe_error
from schema import Example, read_jsonl
from scoring import build_messages, score_example

MARGIN = 0.03
SPURIOUS_CAP_PCT = 15.0  # registered in V3_PLAN.md under C5
STOP = ["<|end|>"]


def post(url: str, path: str, body: dict, timeout: int = 900) -> dict:
    if not url.startswith("http://127.0.0.1:"):
        raise ValueError("the server must be on loopback")
    request = urllib.request.Request(  # noqa: S310 - loopback only, checked above
        url + path, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        return json.loads(response.read())


def chat(url: str, ex: Example) -> dict:
    return post(
        url,
        "/v1/chat/completions",
        {
            "messages": build_messages(ex),
            "temperature": 0,
            "top_k": 1,
            "max_tokens": dev_check.MAX_NEW_TOKENS,
            "stop": STOP,
            "cache_prompt": False,
        },
    )


def generate(url: str, ex: Example) -> tuple[str, int, bool]:
    """(reply, new tokens, whether it ran into the token limit), as dev_check.generate."""
    answer = chat(url, ex)
    choice = answer["choices"][0]
    return (
        choice["message"]["content"] or "",
        answer["usage"]["completion_tokens"],
        choice["finish_reason"] == "length",
    )


def measure_side(examples: Sequence[Example], outputs: dict) -> tuple[dict, list[float]]:
    rows = [(e, outputs[e.id]["reply"], outputs[e.id]["hit_max_new_tokens"]) for e in examples]
    scores = [score_example(e, reply).total for e, reply, _ in rows]
    rates = model_metrics(rows, {e.id: True for e in examples})
    clean = sum(not e.reference["changes"] for e in examples)
    return {
        "mean": round(sum(scores) / len(scores), 4),
        "clean_docs": clean,
        "spurious_docs": round((rates["spurious_pct_when_none_needed"] or 0) * clean / 100),
        "valid_json_pct": rates["valid_json_pct"],
        "hit_max_new_tokens": rates["hit_max_new_tokens"],
    }, scores


def gate(quantized: dict, unquantized: dict) -> tuple[list[tuple[str, bool, str]], bool]:
    """[(criterion, passed, evidence)], go."""
    if quantized["clean_docs"] != unquantized["clean_docs"]:
        raise ValueError("the two sides were not measured on the same clean documents")
    floor = round(unquantized["mean"] - MARGIN, 4)
    spurious, clean = quantized["spurious_docs"], quantized["clean_docs"]
    percent = round(100 * spurious / clean, 1) if clean else 0.0
    checks = [
        (f"mean score >= unquantized - {MARGIN}", quantized["mean"] >= floor,
         f"quantized {quantized['mean']}, unquantized {unquantized['mean']}, floor {floor}"),
        ("spurious on the same clean documents <= unquantized",
         spurious <= unquantized["spurious_docs"],
         f"quantized {spurious}/{clean}, unquantized {unquantized['spurious_docs']}/{clean}"),
        ("valid JSON 100%", quantized["valid_json_pct"] == 100.0,
         f"quantized {quantized['valid_json_pct']}%"),
        (f"spurious <= {SPURIOUS_CAP_PCT}% (registered cap)", percent <= SPURIOUS_CAP_PCT,
         f"quantized {percent}%"),
    ]  # fmt: skip
    return checks, all(ok for _, ok, _ in checks)


def long_document() -> str:
    """An invented 500-word document with a few errors, for the latency measurement."""
    sentences = (
        "The community garden opens at seven each morning for registered members.",
        "Members can recieve a key from the office after a short safety talk.",
        "Each of the spare chairs are stacked by the door of the tool shed.",
        "Please water the the tomatoes before the afternoon heat arrives.",
        "The committee meets on the first Tuesday of every month to review requests.",
        "Volunteers should record every tool they borrow in the blue notebook.",
        "Compost from the north bin is ready when it smells like damp soil.",
        "The list of seeds is on teh wall beside the window.",
    )
    words: list[str] = []
    while len(words) < 500:
        for sentence in sentences:
            words += sentence.split()
    return " ".join(words[:500])


def run_template(args: argparse.Namespace) -> int:
    """llama-server's templated, tokenized prompt against the one the HF path sends."""
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(args.tokenizer.expanduser())
    data = args.data.expanduser()
    if data.name != "dev.jsonl":
        print("refused: the template check uses dev rows only", file=sys.stderr)
        return 2
    examples = read_jsonl(data)[: args.limit]
    same = 0
    for ex in examples:
        messages = build_messages(ex)
        theirs = post(args.url, "/apply-template", {"messages": messages})["prompt"]
        got = post(
            args.url, "/tokenize",
            {"content": theirs, "add_special": True, "parse_special": True},
        )["tokens"]  # fmt: skip
        want = tok.apply_chat_template(messages, add_generation_prompt=True, return_dict=True)[
            "input_ids"
        ]
        same += got == want
    print(f"prompt token ids identical to the HF path: {same}/{len(examples)}")
    return 0 if same == len(examples) else 6


def run_gate(args: argparse.Namespace) -> int:
    data, out = args.data.expanduser(), args.out_dir.expanduser()
    report = out / "GATE.txt"
    if report.exists():
        print(f"refused: {report} exists; the gate runs once", file=sys.stderr)
        return 2
    meta = data.with_name(data.stem + ".meta.jsonl")
    if not all(hash_matches(p, args.hash_file) for p in (data, meta)):
        print("MISMATCH: the set differs from its hash file; stopping")
        return 3
    if _git("status", "--porcelain", "--", ":/scripts/doclm/*.py"):
        print("refused: commit the scripts before the gate run", file=sys.stderr)
        return 2
    examples = read_jsonl(data)
    reference = read_outputs(args.unquantized.expanduser())
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    outputs = generate_all(
        examples, out / "gate_outputs.quantized.jsonl", lambda ex: generate(args.url, ex)
    )
    seconds = time.monotonic() - started
    quantized, q_scores = measure_side(examples, outputs)
    unquantized, u_scores = measure_side(examples, reference)
    checks, go = gate(quantized, unquantized)
    diffs = [q - u for q, u in zip(q_scores, u_scores, strict=True)]
    same = sum(outputs[e.id]["reply"] == reference[e.id]["reply"] for e in examples)
    paired = f"paired quantized - unquantized: mean {statistics.fmean(diffs):.4f}, 95% CI "
    paired += str(bootstrap_ci(diffs))
    text = [
        f"CPU quantization gate on {data.name} ({len(examples)} documents, aggregates only)",
        f"scripts commit: {_git('rev-parse', 'HEAD')}",
        f"unquantized replies: {args.unquantized}",
        f"generation time this session: {seconds:.0f} s",
        "",
        f"quantized:   {quantized}",
        f"unquantized: {unquantized}",
        paired,
        f"replies identical as text: {same}/{len(examples)}",
        "",
        *(f"{'PASS' if ok else 'FAIL'}  {name}: {why}" for name, ok, why in checks),
        "",
        "GATE: GO" if go else "GATE: NO-GO",
    ]
    report.write_text("\n".join(text) + "\n", encoding="utf-8")
    print("\n".join(text))
    return 0


def peak_rss_mib(pid: int) -> int:
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) // 1024
    raise ValueError("no VmHWM")


def run_measure(args: argparse.Namespace) -> int:
    """The 500-word latency case, several times; the server's own token timings."""
    ex = Example.from_dict(
        {"id": "latency", "task": "suggest_edits", "split": "train", "source": "invented",
         "input": {"document": long_document()}, "reference": {"changes": []}}
    )  # fmt: skip
    runs = []
    for _ in range(args.repeats):
        started = time.monotonic()
        answer = chat(args.url, ex)
        timings = answer["timings"]
        runs.append({
            "latency_s": round(time.monotonic() - started, 2),
            "prompt_tokens": timings["prompt_n"],
            "prompt_tok_per_s": round(timings["prompt_per_second"], 1),
            "new_tokens": timings["predicted_n"],
            "gen_tok_per_s": round(timings["predicted_per_second"], 1),
            "finish_reason": answer["choices"][0]["finish_reason"],
        })  # fmt: skip
    result = {
        "document_words": len(long_document().split()),
        "runs": runs,
        "median_latency_s": statistics.median(r["latency_s"] for r in runs),
        "server_peak_rss_mib": peak_rss_mib(args.server_pid),
    }
    args.out.expanduser().write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    t = sub.add_parser("template")
    t.add_argument("--data", type=Path, required=True)
    t.add_argument("--tokenizer", type=Path, required=True)
    t.add_argument("--limit", type=int, default=20)
    g = sub.add_parser("run")
    for name in ("--data", "--hash-file", "--unquantized", "--out-dir"):
        g.add_argument(name, type=Path, required=True)
    m = sub.add_parser("measure")
    m.add_argument("--server-pid", type=int, required=True)
    m.add_argument("--out", type=Path, required=True)
    m.add_argument("--repeats", type=int, default=3)
    for p in (t, g, m):
        p.add_argument("--url", default="http://127.0.0.1:8010")
    args = ap.parse_args(argv)
    try:
        commands = {"template": run_template, "run": run_gate, "measure": run_measure}
        return commands[args.command](args)
    except Exception as e:  # noqa: BLE001 - never let a traceback print data
        print(f"CRASH: {safe_error(e)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
