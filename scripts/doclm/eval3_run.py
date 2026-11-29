#!/usr/bin/env python3
"""v3 evaluation: base, v1c, v2 and v3 on one frozen set, v3 on held-out, and the adoption rule.

Everything printed or written to a report is an aggregate: no document, gold or reply text and no
example ids. Raw replies go only to the *_outputs.*.jsonl files in --out-dir. Prompts, scorer,
generation settings and bootstrap are the existing scripts'. A finished report is never
overwritten; a rerun skips ids that already have a saved reply.

  eval3_run.py set --name eval3 --data .../eval3.jsonl --hash-file docs/doclm/EVAL3_HASH.txt ...
  eval3_run.py set --name eval2 --data .../eval2.jsonl --hash-file docs/doclm/EVAL2_HASH.txt ...
  eval3_run.py heldout --data scripts/doclm/data/heldout.v1.jsonl --v2-outputs ... --out-dir ...
  eval3_run.py verdict --eval3 DIR --eval2 DIR --heldout DIR --out FILE
  eval3_run.py smoke --data .../dev.jsonl ... --out-dir NEW_DIR   (dev3 only)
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
from eval2_run import load_three, model_metrics
from heldout_eval import (
    _git,
    aggregate,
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
MODELS = ("base", "v1c", "v2", "v3")
REPORT, RESULTS = "REPORT.txt", "results.json"
# the numbers docs/doclm/MODEL_CARD.md records; regenerated outputs must give them again
EVAL2_RECORDED = {"base": 0.1067, "v1c": 0.5501, "v2": 0.7583}
EVAL2_MARGIN = 0.02
HELDOUT_V2 = {"overall": 0.5908, "suggest_edits": 0.5938}


def groups_of(examples: Sequence[Example], meta: Sequence[dict]) -> dict[str, list[int]]:
    """Named subsets, as positions. eval3 has kind_group; eval2 has seen_kinds_only."""
    by_id = {m["id"]: m for m in meta}
    every = range(len(examples))
    clean = [i for i in every if not examples[i].reference["changes"]]
    out = {"all": list(every), "clean": clean, "with errors": sorted(set(every) - set(clean))}
    if all("kind_group" in by_id[e.id] for e in examples):
        for name in ("old", "newly_seen", "truly_unseen"):
            out[name] = [i for i in every if by_id[examples[i].id]["kind_group"] == name]
    elif all("seen_kinds_only" in by_id[e.id] for e in examples):
        seen = [by_id[e.id]["seen_kinds_only"] for e in examples]
        out["seen_kinds_only=true"] = [i for i in every if seen[i]]
        out["seen_kinds_only=false"] = [i for i in every if not seen[i]]
    return out


def kinds_of(examples: Sequence[Example], meta: Sequence[dict]) -> dict[str, list[int]]:
    """Positions of the documents that contain each error kind."""
    by_id = {m["id"]: m for m in meta}
    out: dict[str, list[int]] = {}
    for i, e in enumerate(examples):
        for kind in set(by_id[e.id]["error_kinds"]):
            out.setdefault(kind, []).append(i)
    return dict(sorted(out.items()))


def stat(values: Sequence[float]) -> dict:
    if not values:
        return {"n": 0, "mean": None, "ci": None}
    return {
        "n": len(values),
        "mean": round(sum(values) / len(values), 4),
        "ci": list(bootstrap_ci(values)),
    }


def summarise(examples: Sequence[Example], meta: Sequence[dict], outputs: dict) -> dict:
    """outputs: model -> id -> saved row. Every number that goes in a report."""
    groups, kinds = groups_of(examples, meta), kinds_of(examples, meta)
    # eval2_run's metrics need a seen flag per id; only its model-wide rates are used here
    seen = {e.id: True for e in examples}
    out: dict = {"models": {}, "paired_v3_minus": {}}
    scores = {}
    for m in outputs:
        rows = [
            (e, outputs[m][e.id]["reply"], outputs[m][e.id]["hit_max_new_tokens"]) for e in examples
        ]
        scores[m] = [score_example(e, reply).total for e, reply, _ in rows]
        rates = model_metrics(rows, seen)
        out["models"][m] = {
            "valid_json_pct": rates["valid_json_pct"],
            "schema_valid_pct": rates["schema_valid_pct"],
            "spurious_pct": rates["spurious_pct_when_none_needed"],
            "hit_max_new_tokens": rates["hit_max_new_tokens"],
            "groups": {g: stat([scores[m][i] for i in w]) for g, w in groups.items()},
            "kinds": {k: stat([scores[m][i] for i in w]) for k, w in kinds.items()},
            "failures": count_failures(rows),
        }
    for other in outputs:
        if other != "v3":
            diffs = [a - b for a, b in zip(scores["v3"], scores[other], strict=True)]
            out["paired_v3_minus"][other] = {
                g: stat([diffs[i] for i in w]) for g, w in groups.items()
            }
    return out


def _show(s: dict) -> str:
    return "-" if not s["n"] else f"{s['mean']} [{s['ci'][0]}, {s['ci'][1]}]"


def render(name: str, header: dict, summary: dict) -> str:
    models = list(summary["models"])
    first = summary["models"][models[0]]
    out = [f"docLM {name}: {', '.join(models)} (aggregates only)", ""]
    out += [f"{k}: {v}" for k, v in header.items()]
    out += ["", f"{'metric':34}" + "".join(f"{m:>26}" for m in models)]
    for key in ("valid_json_pct", "schema_valid_pct", "spurious_pct", "hit_max_new_tokens"):
        out.append(f"{key:34}" + "".join(f"{summary['models'][m][key]!s:>26}" for m in models))
    for section in ("groups", "kinds"):
        out += ["", f"== mean score [95% CI] by {section[:-1]}"]
        for g, s in first[section].items():
            cells = "".join(f"{_show(summary['models'][m][section][g]):>26}" for m in models)
            out.append(f"{f'{g} ({s["n"]})':34}{cells}")
    others = list(summary["paired_v3_minus"])
    out += ["", "== paired bootstrap, mean of per-document differences [95% CI]"]
    out.append(f"{'group (n)':34}" + "".join(f"{f'v3 - {o}':>28}" for o in others))
    for g, s in summary["paired_v3_minus"][others[0]].items():
        cells = "".join(f"{_show(summary['paired_v3_minus'][o][g]):>28}" for o in others)
        out.append(f"{f'{g} ({s["n"]})':34}{cells}")
    out += ["", "== failure categories: replies scoring below 1.0 (counts, not exclusive)"]
    for key in first["failures"]:
        row = "".join(f"{summary['models'][m]['failures'][key]!s:>26}" for m in models)
        out.append(f"{key:34}{row}")
    out += [
        "",
        "CIs: percentile bootstrap, 1000 resamples, seed 5. Documents are resampled one by one,",
        "so shared source packages are ignored. Subset and per-kind CIs are not corrected for the",
        "number of comparisons; per-kind groups are very small. spurious % = non-empty change",
        "list, out of the documents that need none.",
    ]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the rule


def verdict(eval3: dict, eval2: dict, heldout: dict) -> tuple[list[tuple[str, bool, str]], bool]:
    """[(criterion, passed, evidence)], adopt. The tests are the ones registered in V3_PLAN.md."""
    a = eval3["paired_v3_minus"]["v2"]["all"]
    spur3, spur2 = (eval3["models"][m]["spurious_pct"] for m in ("v3", "v2"))
    json3, json2 = (s["models"]["v3"]["valid_json_pct"] for s in (eval3, eval2))
    e2 = eval2["models"]["v3"]["groups"]["all"]["mean"]
    floor = round(EVAL2_RECORDED["v2"] - EVAL2_MARGIN, 4)
    held = {k: heldout["v3"][k]["mean_score"] for k in HELDOUT_V2}
    checks = [
        ("a: eval3 paired CI of v3 - v2 above 0", a["ci"][0] > 0, _show(a)),
        ("b: eval3 spurious v3 <= v2", spur3 <= spur2, f"v3 {spur3}%, v2 {spur2}%"),
        ("c: v3 valid JSON 100%", json3 == 100.0 and json2 == 100.0,
         f"eval3 {json3}%, eval2 {json2}%"),
        (f"d: eval2 v3 >= {floor}", e2 >= floor, f"v3 {e2}"),
        ("e: held-out v3 not below v2", all(held[k] >= HELDOUT_V2[k] for k in HELDOUT_V2),
         ", ".join(f"{k} v3 {held[k]} vs v2 {HELDOUT_V2[k]}" for k in HELDOUT_V2)),
    ]  # fmt: skip
    return checks, all(ok for _, ok, _ in checks)


def render_verdict(eval3: dict, eval2: dict, heldout: dict) -> str:
    checks, adopt = verdict(eval3, eval2, heldout)
    out = [f"{'PASS' if ok else 'FAIL'}  {name}: {why}" for name, ok, why in checks]
    out.append("")
    out.append("ADOPT v3" if adopt else "DO NOT ADOPT v3: v2 stays")
    unseen = eval3["paired_v3_minus"]["v2"]["truly_unseen"]
    claim = "SUPPORTED" if unseen["ci"][0] > 0 else "NOT supported"
    out.append(
        f"generalisation to truly-unseen kinds (separate claim): {claim}; v3 - v2 {_show(unseen)}"
        f" on {unseen['n']} documents"
    )
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- models


def add_v3(three, model, v3: Path):
    """Add the v3 adapter to what load_three returned: select(name) for all four. load_three has
    already fixed which adapter name is v1c, so adding v3 does not change it."""
    model.load_adapter(v3, adapter_name="v3")
    model.eval()

    def select(name: str):
        if name == "v3":
            model.set_adapter("v3")
            return contextlib.nullcontext()
        return three(name)

    return select


def load_four(model_path: Path, v1c: Path, v2: Path, v3: Path):
    """eval2_run.load_three plus the v3 adapter on the same base."""
    three, model, tok = load_three(model_path, v1c, v2)
    return add_v3(three, model, v3), model, tok


def _committed() -> bool:
    return not _git("status", "--porcelain", "--", ":/scripts/doclm/*.py")


def _gpu() -> None:
    os.environ["HF_HUB_OFFLINE"] = os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("no CUDA device")


def run_set(args: argparse.Namespace) -> int:
    data, out = args.data.expanduser(), args.out_dir.expanduser()
    if (out / REPORT).exists():
        print(f"refused: {out / REPORT} exists; this evaluation runs once", file=sys.stderr)
        return 2
    meta_path = data.with_name(data.stem + ".meta.jsonl")
    if not all(hash_matches(p, args.hash_file) for p in (data, meta_path)):
        print(f"MISMATCH: {args.name} differs from {args.hash_file.name}; stopping")
        return 3
    if not _committed():
        print("refused: commit the scripts before an evaluation run", file=sys.stderr)
        return 2
    _gpu()
    adapters = [p.expanduser() for p in (args.v1c_adapter, args.v2_adapter, args.v3_adapter)]
    select, model, tok = load_four(args.model.expanduser(), *adapters)
    examples = read_jsonl(data)
    meta = [json.loads(x) for x in meta_path.read_text().splitlines()]
    out.mkdir(parents=True, exist_ok=True)
    outputs = {}
    for name in MODELS:
        path = out / f"{args.name}_outputs.{name}.jsonl"
        had = len(read_outputs(path))
        with select(name):
            outputs[name] = generate_all(
                examples, path, lambda ex: dev_check.generate(model, tok, ex)
            )
        print(f"{name}: {len(outputs[name])} outputs ({had} were already written)", flush=True)
    summary = summarise(examples, meta, outputs)
    header = {
        "hash check": f"MATCH ({data.name} and {meta_path.name} equal {args.hash_file.name})",
        "scripts commit": _git("rev-parse", "HEAD"),
        "v3 adapter": str(adapters[2]),
        "settings": f"greedy, max_new_tokens {dev_check.MAX_NEW_TOKENS}, bf16 base",
    }
    if args.name == "eval2":
        got = {m: summary["models"][m]["groups"]["all"]["mean"] for m in EVAL2_RECORDED}
        same = "YES" if got == EVAL2_RECORDED else f"NO: {got}"
        header["recorded base, v1c, v2 means reproduced"] = same
        header["note"] = "eval2 is a re-check, not a tuning set"
    text = render(args.name, header, summary)
    (out / RESULTS).write_text(json.dumps(summary, indent=2) + "\n")
    (out / REPORT).write_text(text, encoding="utf-8")
    print(text)
    return 0


# before the fourth adapter, then after it. v3 goes first and v2 between the others, so a switch
# that did not take effect would show
SMOKE_THREE = ("base", "v2", "v1c")
SMOKE_FOUR = ("v3", "base", "v2", "v1c")


def run_smoke(args: argparse.Namespace) -> int:
    """Four-adapter switching on the real model, on dev3 only, with v2's adapter in v3's slot:
    v3 must reply as v2 does, and adding it must not change base, v1c or v2."""
    data, out = args.data.expanduser(), args.out_dir.expanduser()
    sums = data.with_name("SHA256SUMS")
    if data.name != "dev.jsonl" or not (sums.exists() and hash_matches(data, sums)):
        print("refused: the smoke test takes only the dev.jsonl listed in its SHA256SUMS",
              file=sys.stderr)  # fmt: skip
        return 2
    if out.exists() and any(out.iterdir()):
        print(f"refused: {out} is not empty; saved replies would be reused", file=sys.stderr)
        return 2
    _gpu()
    v1c, v2 = (p.expanduser() for p in (args.v1c_adapter, args.v2_adapter))
    examples = read_jsonl(data)
    meta_path = data.with_name(data.stem + ".meta.jsonl")
    meta = [json.loads(x) for x in meta_path.read_text().splitlines()]
    out.mkdir(parents=True, exist_ok=True)

    def replies(select, models, stage: str) -> dict:
        found = {}
        for name in models:
            with select(name):
                found[name] = generate_all(
                    examples,
                    out / f"smoke_outputs.{stage}.{name}.jsonl",
                    lambda ex: dev_check.generate(model, tok, ex),
                )
            print(f"{stage}: {name}: {len(found[name])} replies", flush=True)
        return found

    def differing(a: dict, b: dict) -> int:
        keys = ("reply", "new_tokens", "hit_max_new_tokens")
        return sum(any(a[e.id][k] != b[e.id][k] for k in keys) for e in examples)

    three, model, tok = load_three(args.model.expanduser(), v1c, v2)
    before = replies(three, SMOKE_THREE, "three")
    after = replies(add_v3(three, model, v2), SMOKE_FOUR, "four")

    n = len(examples)
    ok = True
    for name in SMOKE_THREE:
        changed = differing(before[name], after[name])
        print(f"{name}: replies changed by adding the fourth adapter: {changed}/{n}")
        ok &= changed == 0
    twin = differing(after["v3"], after["v2"])
    print(f"v3 (v2's adapter) replies differing from v2's: {twin}/{n}")
    ok &= twin == 0
    for other in ("base", "v1c"):
        apart = differing(after["v2"], after[other])
        print(f"v2 differs from {other} on {apart}/{n} (0 would mean no switch took effect)")
        ok &= apart > 0
    # the report code, on real replies
    summary = summarise(examples, meta, {m: after[m] for m in MODELS})
    header = {"scripts commit": _git("rev-parse", "HEAD"), "note": "v3 IS v2's adapter here"}
    (out / REPORT).write_text(render("dev3 smoke", header, summary), encoding="utf-8")
    print("SMOKE PASS" if ok else "SMOKE FAIL")
    return 0 if ok else 6


def run_heldout(args: argparse.Namespace) -> int:
    """v3 only, adapter on for all six tasks, as heldout_v2.py ran v2."""
    data, out = args.data.expanduser(), args.out_dir.expanduser()
    if (out / REPORT).exists():
        print(f"refused: {out / REPORT} exists; this run happens once", file=sys.stderr)
        return 2
    if not hash_matches(data, HERE.parents[1] / "docs" / "doclm" / "HELDOUT_HASH.txt"):
        print("MISMATCH: the held-out file differs from HELDOUT_HASH.txt; stopping")
        return 3
    if not _committed():
        print("refused: commit the scripts before the held-out run", file=sys.stderr)
        return 2
    _gpu()
    examples = read_jsonl(data)
    model, tok = dev_check.load_models(args.model.expanduser(), args.v3_adapter.expanduser())
    out.mkdir(parents=True, exist_ok=True)
    outputs = {
        "v3": generate_all(
            examples,
            out / "heldout_outputs.v3.jsonl",
            lambda ex: dev_check.generate(model, tok, ex),
        ),
        "v2": read_outputs(args.v2_outputs.expanduser()),
    }
    tasks = [*sorted({e.task for e in examples}), "overall"]
    result: dict = {"v2": {}, "v3": {}, "paired_v3_minus_v2": {}}
    for task in tasks:
        subset = [e for e in examples if task in ("overall", e.task)]
        totals = {}
        for m in ("v2", "v3"):
            rows = [
                (e, outputs[m][e.id]["reply"], outputs[m][e.id]["hit_max_new_tokens"])
                for e in subset
            ]
            result[m][task] = aggregate(rows)
            totals[m] = [score_example(e, r).total for e, r, _ in rows]
        result["paired_v3_minus_v2"][task] = stat(
            [a - b for a, b in zip(totals["v3"], totals["v2"], strict=True)]
        )
    text = [
        "docLM held-out: v3 beside the saved v2 replies (aggregates only)",
        "Adapter ON for all six tasks. 8 or 9 examples per task; frozen, Claude-drafted set.",
        f"scripts commit: {_git('rev-parse', 'HEAD')}",
        "",
        f"{'task (n)':24}{'v2':>26}{'v3':>26}{'paired v3 - v2':>28}",
    ]
    for task in tasks:
        cells = [f"{result[m][task]['mean_score']} {list(result[m][task]['ci95'])}"
                 for m in ("v2", "v3")]  # fmt: skip
        diff = _show(result["paired_v3_minus_v2"][task])
        text.append(
            f"{f'{task} ({result["v3"][task]["n"]})':24}{cells[0]:>26}{cells[1]:>26}{diff:>28}"
        )
    (out / RESULTS).write_text(json.dumps(result, indent=2) + "\n")
    (out / REPORT).write_text("\n".join(text) + "\n", encoding="utf-8")
    print("\n".join(text))
    return 0


def run_verdict(args: argparse.Namespace) -> int:
    loaded = [
        json.loads((p.expanduser() / RESULTS).read_text())
        for p in (args.eval3, args.eval2, args.heldout)
    ]
    text = render_verdict(*loaded)
    args.out.expanduser().write_text(text, encoding="utf-8")
    print(text)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("set")
    s.add_argument("--name", choices=("eval3", "eval2"), required=True)
    s.add_argument("--hash-file", type=Path, required=True)
    s.add_argument("--v1c-adapter", type=Path, required=True)
    s.add_argument("--v2-adapter", type=Path, required=True)
    h = sub.add_parser("heldout")
    h.add_argument("--v2-outputs", type=Path, required=True)
    for p in (s, h):
        p.add_argument("--data", type=Path, required=True)
        p.add_argument("--model", type=Path, required=True)
        p.add_argument("--v3-adapter", type=Path, required=True)
        p.add_argument("--out-dir", type=Path, required=True)
    m = sub.add_parser("smoke")
    for name in ("--data", "--model", "--v1c-adapter", "--v2-adapter", "--out-dir"):
        m.add_argument(name, type=Path, required=True)
    v = sub.add_parser("verdict")
    for name in ("--eval3", "--eval2", "--heldout", "--out"):
        v.add_argument(name, type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        commands = {"set": run_set, "heldout": run_heldout, "verdict": run_verdict,
                    "smoke": run_smoke}  # fmt: skip
        return commands[args.command](args)
    except Exception as e:  # noqa: BLE001 - never let a traceback print data
        print(f"CRASH: {safe_error(e)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
