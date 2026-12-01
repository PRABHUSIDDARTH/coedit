#!/usr/bin/env python3
"""docLM data build, phase 1: summarize + suggest_edits. Design: docs/doclm/DATA_BUILD.md.

Generator: ONLY the local base model (Phi-4-mini-instruct) behind scripts/doclm/serve_hf.py, for
(a) source passages and (b) candidate summaries. suggest_edits labels are programmatic (no model).
No training happens here. Output goes OUTSIDE the repo (--out). Training prompts are never built
here: they come from scoring.build_messages, the same function the evaluation uses.

  python3 scripts/doclm/build_data.py --out ~/doclm-data-dryrun --run-id dryrun-20261117-s1 \
      --seed 1 --n-per-type 30 --base-url http://127.0.0.1:8008/v1 --model phi4-mini-base
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
import urllib.request
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_overlap
import data_filters as F
import data_topics as T
import error_injector as E
from schema import STRICT_JSON_TASKS, Example, write_jsonl
from scoring import _apply, _find_span, build_messages, score_example

NAMES = frozenset(n.lower() for n in (*T.FIRST_NAMES, *T.LAST_NAMES))
GEN_NAME = "Phi-4-mini-instruct"
PASSAGE_MAX_TOKENS = 450
SUMMARY_MAX_TOKENS = 200
SUMMARY_TEMPERATURE = 0.8
SUMMARY_TOP_P = 0.95
SAMPLES_PER_PASSAGE = 4
MAX_WINDOW_ATTEMPTS = 10
NO_ANTECEDENT_RE = re.compile(r"^[\"'(]*(?:He|She|They|It|This|That|These|Those|There)\b")
MAX_WORDS_CHOICES = (50, 60, 70)

# --------------------------------------------------------------------------- model client


@dataclass
class Reply:
    text: str
    completion_tokens: int
    seconds: float


class Client:
    """Minimal OpenAI-compatible client for the local serve_hf.py server (loopback only)."""

    def __init__(self, base_url: str, model: str, timeout: float = 300.0) -> None:
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.timeout = timeout

    def chat(self, messages: list[dict[str, str]], max_tokens: int, **sampling: Any) -> Reply:
        body = json.dumps(
            {"model": self.model, "messages": messages, "max_tokens": max_tokens, **sampling}
        ).encode()
        req = urllib.request.Request(  # noqa: S310 (loopback http URL given on the command line)
            self.url, data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=self.timeout) as r:  # noqa: S310
            data = json.loads(r.read())
        dt = time.perf_counter() - t0
        return Reply(
            data["choices"][0]["message"]["content"], int(data["usage"]["completion_tokens"]), dt
        )


# --------------------------------------------------------------------------- training format


def target_text(ex: Example) -> str:
    """The assistant turn: strict JSON for JSON tasks (no fences), plain text otherwise."""
    if ex.task in STRICT_JSON_TASKS:
        return json.dumps(ex.reference, ensure_ascii=False)
    return str((ex.reference or {})["text"])


def training_messages(ex: Example) -> list[dict[str, str]]:
    """EXACTLY the evaluation prompt (scoring.build_messages) plus the gold reply."""
    return [*build_messages(ex), {"role": "assistant", "content": target_text(ex)}]


# --------------------------------------------------------------------------- passages


def generate_passage(
    client: Client,
    passage_id: str,
    topic: str,
    genre: str,
    spec: T.FactSpec,
    vocab: frozenset[str],
    common: frozenset[str],
    names: frozenset[str],
) -> dict[str, Any]:
    """One source passage (greedy, so deterministic given the weights) with its filter verdict."""
    reply = client.chat(T.passage_prompt(topic, genre, spec), PASSAGE_MAX_TOKENS, temperature=0)
    text = F.normalize_quotes(reply.text)
    problems = F.passage_problems(text, spec.phrases(), vocab, common, names)
    if reply.completion_tokens >= PASSAGE_MAX_TOKENS:
        problems.append("truncated")
    return {
        "passage_id": passage_id,
        "topic": topic,
        "genre": genre,
        "requested_facts": spec.phrases(),
        "tense_anchor_requested": spec.anchor,
        "text": text,
        "problems": problems,
        "generation": {
            "model": GEN_NAME,
            "decoding": "greedy",
            "max_new_tokens": PASSAGE_MAX_TOKENS,
            "seconds": round(reply.seconds, 2),
            "completion_tokens": reply.completion_tokens,
        },
    }


def generate_passages(
    client: Client,
    n: int,
    seed: int,
    run_id: str,
    vocab: frozenset[str],
    common: frozenset[str],
    names: frozenset[str],
) -> list[dict[str, Any]]:
    """Every passage is logged with its filter verdict, kept or not."""
    return [
        generate_passage(client, f"{run_id}-p{i:03d}", topic, genre, spec, vocab, common, names)
        for i, (topic, genre, spec) in enumerate(T.passage_plan(n, seed))
    ]


def anchor_stats(passages: list[dict[str, Any]], vocab: frozenset[str]) -> dict[str, int]:
    """How often the past-time anchor was requested and what came of it."""
    asked = [p for p in passages if p["tense_anchor_requested"]]
    kept = [p for p in asked if not p["problems"]]
    return {
        "requested": len(asked),
        "requested_and_kept": len(kept),
        "kept_with_a_tense_site": sum(
            bool(E.find_tense(p["text"], random.Random(0), vocab))  # noqa: S311
            for p in passages
            if not p["problems"]
        ),
    }


# --------------------------------------------------------------------------- suggest_edits


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'])", text.strip()) if s]


def window_order(text: str, rng: random.Random) -> list[str]:
    """Candidate 'documents' for suggest_edits, best first: 3 to 6 consecutive sentences, 40 to
    150 words. A window may not open with a pronoun or deictic word (its antecedent is cut off).
    Windows that start at the passage's first sentence come before all others."""
    sents = sentences(text)
    lead: list[str] = []
    later: list[str] = []
    for a in range(len(sents)):
        if NO_ANTECEDENT_RE.match(sents[a]):
            continue
        for b in range(a + 3, min(len(sents), a + 6) + 1):
            window = " ".join(sents[a:b])
            if 40 <= len(window.split()) <= 150:
                (later if a else lead).append(window)
    rng.shuffle(lead)
    rng.shuffle(later)
    return lead + later


def edit_categories(n: int, rng: random.Random) -> list[str]:
    """~30% none (gold = empty), ~33% of the rest errors+one optional style edit, the rest errors."""
    n_none = round(0.3 * n)
    n_opt = round(0.33 * (n - n_none))
    cats = ["none"] * n_none + ["optional"] * n_opt + ["errors"] * (n - n_none - n_opt)
    rng.shuffle(cats)
    return cats


def build_edit_example(
    passage: dict[str, Any],
    category: str,
    index: int,
    rng: random.Random,
    vocab: frozenset[str],
    run_id: str,
    error_counts: Counter[str] | None = None,
    drops: Counter[str] | None = None,
) -> tuple[Example, dict[str, Any]] | None:
    """`error_counts` is the build's error kinds so far; when given, the typo cap applies.
    `drops`, when given, counts every window attempt that was given up, by reason."""
    drops = Counter() if drops is None else drops
    windows = window_order(passage["text"], rng)[:MAX_WINDOW_ATTEMPTS]
    if not windows:
        drops["no_window"] += 1
    for attempt, clean in enumerate(windows):
        if F.clean_text_problems(clean, vocab, NAMES):
            drops["window_not_clean"] += 1
            continue
        if category == "none":
            build = E.EditBuild(clean, [], [], [])
        else:
            n_err = rng.choice((1, 2, 2, 3))
            kinds = E.weighted_kinds(rng)[:n_err]
            if category == "optional":
                kinds.append("style")
            limit = None if error_counts is None else E.max_typos(error_counts, n_err)
            sites = E.plan_sites(clean, kinds, rng, vocab, limit)
            if not sites:
                drops["no_error_or_style_sites"] += 1
                continue
            build = E.build_edit(clean, sites)
            if build is None:
                drops["original_not_unique_or_overlapping"] += 1
                continue
        ex = Example(
            id=f"docllm-train-edit-{index:04d}",
            task="suggest_edits",
            split="train",
            source="programmatic",
            input={"document": build.document},
            reference={"changes": build.changes},
            checks={"optional_edits": build.optional} if build.optional else {},
        )
        verdict = verify_edit(ex, clean)
        if not verdict["ok"]:
            drops.update(gate for gate, passed in gate_results(verdict).items() if not passed)
            continue
        meta = {
            "id": ex.id,
            "task": ex.task,
            "run_id": run_id,
            "labels": "programmatic (error injection; no model)",
            "category": category,
            "error_kinds": build.kinds,
            "attempts": attempt + 1,
            "input_text_origin": {
                "passage_id": passage["passage_id"],
                "topic": passage["topic"],
                "generator": GEN_NAME,
                "generation": passage["generation"],
            },
            "filters": verdict,
        }
        return ex, meta
    return None


def build_edits(
    pool: list[dict[str, Any]],
    n: int,
    rng: random.Random,
    vocab: frozenset[str],
    run_id: str,
) -> tuple[list[tuple[Example, dict[str, Any]]], int]:
    """Up to `n` suggest_edits examples and the number of passages tried. A passage is tried for
    the next planned category first, then for any other category still needed, so a passage that
    cannot host (say) an optional style edit is not thrown away. The typo cap spans the build."""
    remaining = Counter(edit_categories(n, rng))
    plan = [c for c, k in remaining.items() for _ in range(k)]
    rng.shuffle(plan)
    edits: list[tuple[Example, dict[str, Any]]] = []
    error_counts: Counter[str] = Counter()
    tried = 0
    for passage in pool:
        if len(edits) >= n:
            break
        tried += 1
        first = plan[len(edits)]
        for cat in [first, *(c for c in sorted(remaining) if c != first)]:
            if remaining[cat] <= 0:
                continue
            built = build_edit_example(
                passage, cat, len(edits) + 1, rng, vocab, run_id, error_counts
            )
            if built:
                edits.append(built)
                error_counts.update(built[1]["error_kinds"])
                remaining[cat] -= 1
                break
    return edits, tried


def error_mix(metas: list[dict[str, Any]]) -> dict[str, Any]:
    """Achieved mix of injected errors. Optional style edits are not errors and are counted
    apart."""
    seen = Counter(k for m in metas for k in m["error_kinds"])
    counts = {k: seen[k] for k in E.ERROR_KINDS}
    total = sum(counts.values())
    share = {k: round(v / total, 3) if total else 0.0 for k, v in counts.items()}
    return {
        "injected_errors": total,
        "counts": counts,
        "share": share,
        "typo_cap": E.TYPO_CAP,
        "typo_within_cap": counts["typo"] <= E.TYPO_CAP * total,
        "optional_style_edits": seen["style"],
    }


def gate_results(verdict: dict[str, Any]) -> dict[str, bool]:
    """Each gate of verify_edit by its reject-count name."""
    return {
        "gate_grounded": verdict["grounded"],
        "gate_original_unique": verdict["original_unique"],
        "gate_round_trip": verdict["round_trip_equals_clean"],
        "gate_scorer_self_score": verdict["self_score"] == 1.0,
        "gate_empty_answer": verdict["empty_answer_ok"],
    }


def verify_edit(ex: Example, clean: str) -> dict[str, Any]:
    """Gold-label gates for suggest_edits. All must hold for the example to be kept."""
    doc = ex.input["document"]
    changes = ex.reference["changes"]
    spans = [_find_span(doc, c["original"]) for c in changes]
    grounded = all(sp is not None for sp in spans)
    unique = all(doc.count(c["original"]) == 1 for c in changes)
    round_trip = False
    if grounded:
        items = [(sp, c["replacement"]) for sp, c in zip(spans, changes, strict=True) if sp]
        round_trip = _apply(doc, items) == clean
    self_score = score_example(ex, json.dumps(ex.reference)).total
    required = [i for i in range(len(changes)) if i not in ex.checks.get("optional_edits", [])]
    empty_score = score_example(ex, '{"changes": []}').total
    # empty answer must fail when a required edit exists, and pass when none is needed
    empty_ok = (empty_score == 0.0) if required else (empty_score == 1.0)
    ok = grounded and unique and round_trip and self_score == 1.0 and empty_ok
    return {
        "grounded": grounded,
        "original_unique": unique,
        "round_trip_equals_clean": round_trip,
        "self_score": round(self_score, 4),
        "empty_answer_score": round(empty_score, 4),
        "empty_answer_ok": empty_ok,
        "ok": ok,
    }


# --------------------------------------------------------------------------- summarize


def summarize_example(
    client: Client,
    passage: dict[str, Any],
    index: int,
    seed_index: int,
    seed: int,
    run_id: str,
    rng: random.Random,
    common: frozenset[str],
) -> tuple[Example | None, dict[str, Any]]:
    text = passage["text"]
    facts = F.extract_facts(text, common)
    limits = [m for m in MAX_WORDS_CHOICES if m < 0.75 * len(text.split())]
    max_words = rng.choice(limits or [MAX_WORDS_CHOICES[0]])
    probe = Example(
        id=f"docllm-train-sum-{index:04d}",
        task="summarize",
        split="train",
        source=f"rejection-sampled from {GEN_NAME}, run {run_id}",
        input={"document": text, "max_words": max_words},
        reference=None,
        checks={"must_include": list(facts.all())},
    )
    messages = build_messages(probe)  # the evaluation prompt itself, used to sample candidates
    cands = []
    for k in range(SAMPLES_PER_PASSAGE):
        cseed = seed * 1_000_003 + seed_index * 16 + k
        reply = client.chat(
            messages,
            SUMMARY_MAX_TOKENS,
            temperature=SUMMARY_TEMPERATURE,
            top_p=SUMMARY_TOP_P,
            seed=cseed,
        )
        v = F.candidate_problems(
            reply.text,
            text,
            max_words,
            facts,
            completion_tokens=reply.completion_tokens,
            max_tokens=SUMMARY_MAX_TOKENS,
        )
        cands.append(
            {
                "k": k,
                "seed": cseed,
                "text": reply.text.strip(),
                "words": len(reply.text.split()),
                "completion_tokens": reply.completion_tokens,
                "seconds": round(reply.seconds, 2),
                "problems": v.problems,
                "missing_facts": v.missing,
                "ungrounded_numbers": v.ungrounded,
                # the evaluation's own scorer, asked about every candidate (kept one needs 1.0)
                "scorer_pass": score_example(probe, reply.text.strip()).total == 1.0,
            }
        )
    eligible = [c for c in cands if not c["problems"] and c["scorer_pass"]]
    log = {
        "passage_id": passage["passage_id"],
        "max_words": max_words,
        "key_facts": list(facts.all()),
        "candidates": cands,
    }
    if not eligible:
        log["dropped"] = "no_candidate_passes_filters_and_scorer"
        return None, log
    chosen = rng.choice(eligible)  # deterministic given --seed; not "first" so k=0 is not favoured
    ex = Example(
        id=probe.id,
        task="summarize",
        split="train",
        source=probe.source,
        input=probe.input,
        reference={"text": chosen["text"]},
        checks=probe.checks,
    )
    log["chosen_k"] = chosen["k"]
    log["scorer_total"] = round(score_example(ex, chosen["text"]).total, 4)
    return ex, log


def summarize_filters(log: dict[str, Any]) -> dict[str, Any]:
    """The `filters` block of a kept summarize example's meta line."""
    keys = ("k", "seed", "words", "problems", "missing_facts", "ungrounded_numbers", "scorer_pass")
    return {
        "chosen_k": log["chosen_k"],
        "candidates": [{k: c[k] for k in keys} for c in log["candidates"]],
        "scorer_total": log["scorer_total"],
    }


# --------------------------------------------------------------------------- reporting


def reject_table(logs: list[dict[str, Any]]) -> dict[str, Any]:
    first, total = Counter(), 0
    anyfail = Counter(dict.fromkeys(F.CANDIDATE_FILTERS, 0))  # list filters that never fired
    for log in logs:
        for c in log["candidates"]:
            total += 1
            for p in c["problems"]:
                anyfail[p] += 1
            if c["problems"]:
                first[c["problems"][0]] += 1
    rejected = sum(first.values())
    return {
        "candidates": total,
        "rejected": rejected,
        "reject_rate": round(rejected / total, 3) if total else None,
        "primary_reason": dict(first),
        "any_reason_(non-exclusive)": dict(anyfail),
        "passages_with_no_passing_candidate": sum(
            all(c["problems"] for c in log["candidates"]) for log in logs
        ),
        # a candidate passed every filter, but no filter-passing candidate scored 1.0
        "passages_dropped_only_by_scorer_gate": sum(
            any(not c["problems"] for c in log["candidates"])
            and not any(not c["problems"] and c["scorer_pass"] for c in log["candidates"])
            for log in logs
        ),
        "passages": len(logs),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", required=True, help="output directory, OUTSIDE the repo")
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--n-per-type", type=int, default=30)
    ap.add_argument("--passages", type=int, default=140, help="passages to generate")
    ap.add_argument("--base-url", default="http://127.0.0.1:8008/v1")
    ap.add_argument("--model", default="phi4-mini-base")
    args = ap.parse_args()
    if args.n_per_type > 30 and "dryrun" in args.run_id:
        print("error: a dry run is capped at 30 examples per type", file=sys.stderr)
        return 2
    out = Path(args.out).expanduser()
    repo = Path(__file__).resolve().parents[2]
    if repo in out.resolve().parents or out.resolve() == repo:
        print("error: --out must be outside the repository", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    vocab, common = F.load_vocab(), F.common_words()
    client = Client(args.base_url, args.model)
    t_start = time.perf_counter()

    passages = generate_passages(
        client, args.passages, args.seed, args.run_id, vocab, common, NAMES
    )
    with (out / "passages.jsonl").open("w", encoding="utf-8") as f:
        for p in passages:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    good = [p for p in passages if not p["problems"]]
    passage_rejects = Counter(r for p in passages for r in p["problems"])

    rng = random.Random(args.seed)  # noqa: S311 (seeded sampling of data, not security)
    n = args.n_per_type
    # one passage feeds one example; the good passages alternate between the two tasks
    sum_pool, edit_pool = good[1::2], good[0::2]  # alternate, so both tasks get a full pool

    # --- suggest_edits (programmatic; no model call)
    edits, edit_tried = build_edits(edit_pool, n, rng, vocab, args.run_id)

    # --- summarize (rejection sampling from the base model)
    sums: list[tuple[Example, dict[str, Any]]] = []
    sum_logs: list[dict[str, Any]] = []
    for passage in sum_pool:
        if len(sums) >= n:
            break
        facts = F.extract_facts(passage["text"], common)
        ex, log = summarize_example(
            client, passage, len(sums) + 1, len(sum_logs), args.seed, args.run_id, rng, common
        )
        log["topic"] = passage["topic"]
        sum_logs.append(log)
        if ex is not None:
            ex_meta = {
                "id": ex.id,
                "task": ex.task,
                "run_id": args.run_id,
                "labels": f"rejection-sampled from {GEN_NAME}",
                "generator": {
                    "model": GEN_NAME,
                    "decoding": "sampling",
                    "temperature": SUMMARY_TEMPERATURE,
                    "top_p": SUMMARY_TOP_P,
                    "max_new_tokens": SUMMARY_MAX_TOKENS,
                    "samples_per_passage": SAMPLES_PER_PASSAGE,
                    "seed": log["candidates"][log["chosen_k"]]["seed"],
                    "base_seed": args.seed,
                },
                "input_text_origin": {
                    "passage_id": passage["passage_id"],
                    "topic": passage["topic"],
                    "generator": GEN_NAME,
                    "generation": passage["generation"],
                },
                "key_facts": list(facts.all()),
                "filters": summarize_filters(log),
            }
            sums.append((ex, ex_meta))
    gen_seconds = time.perf_counter() - t_start

    examples = [e for e, _ in sums] + [e for e, _ in edits]
    metas = [m for _, m in sums] + [m for _, m in edits]
    check_overlap.assert_no_overlap(examples)  # raises before anything is written to train.*
    write_jsonl(out / "train.dryrun.jsonl", examples)
    with (out / "train.dryrun.meta.jsonl").open("w", encoding="utf-8") as f:
        for m in metas:
            f.write(json.dumps(m, ensure_ascii=False, sort_keys=True) + "\n")
    with (out / "train.dryrun.chat.jsonl").open("w", encoding="utf-8") as f:
        for e in examples:
            f.write(json.dumps({"id": e.id, "messages": training_messages(e)}, ensure_ascii=False))
            f.write("\n")
    with (out / "summarize.candidates.jsonl").open("w", encoding="utf-8") as f:
        for log in sum_logs:
            f.write(json.dumps(log, ensure_ascii=False) + "\n")
    calls = [p["generation"]["seconds"] for p in passages] + [
        c["seconds"] for log in sum_logs for c in log["candidates"]
    ]
    report = {
        "run_id": args.run_id,
        "seed": args.seed,
        "kept": {"summarize": len(sums), "suggest_edits": len(edits)},
        "passages": {
            "generated": len(passages),
            "kept": len(good),
            "reject_reasons_(non-exclusive)": dict(passage_rejects),
            "used_for_summarize": len(sum_logs),
            "pool_for_suggest_edits": len(edit_pool),
            "tense_anchor": anchor_stats(passages, vocab),
        },
        "summarize_rejects": reject_table(sum_logs),
        "suggest_edits": {
            "categories": dict(Counter(m["category"] for _, m in edits)),
            "error_kinds": dict(Counter(k for _, m in edits for k in m["error_kinds"])),
            "error_mix": error_mix([m for _, m in edits]),
            "passages_tried": edit_tried,
            "pool_passages_used_or_skipped": len(edit_pool),
        },
        "timing_seconds": {
            "total_generation_wall": round(gen_seconds, 1),
            "model_calls": len(calls),
            "mean_per_call": round(sum(calls) / len(calls), 2) if calls else None,
            "per_kept_example": round(gen_seconds / max(1, len(examples)), 2),
        },
    }
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
