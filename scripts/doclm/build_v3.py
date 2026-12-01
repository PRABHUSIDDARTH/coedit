#!/usr/bin/env python3
"""Build v3 as registered in docs/doclm/V3_PLAN.md: eval3, train3 and dev3. Counts only.

`stage` writes everything to a staging folder, where it may be rebuilt after finder fixes.
`freeze` copies the staged files to the final folder, hashes eval3, writes the hash file and makes
eval3 read-only. A frozen build is never rebuilt or overwritten. The one place that holds
document text outside the data files is eval3_review.csv, for the label spot check.

    python3 scripts/doclm/build_v3.py stage --data ~/doclm-data --staging ~/doclm-data/v3-staging
    python3 scripts/doclm/build_v3.py freeze --staging ~/doclm-data/v3-staging \
        --out ~/doclm-data/v3 --hash-file docs/doclm/EVAL3_HASH.txt
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import shutil
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path

import build_v2
import data_filters as F
import error_injector_v2 as V2
import error_injector_v3 as V3
import human_pool as P
from check_overlap import find_overlaps, ngrams
from schema import Example, read_jsonl

SEED = 11
GROUP_SHARE = {"eval3": 0.35, "dev": 0.10, "train": 0.55}  # of the fresh source packages
PACKAGE_CAP = {"eval3": 5, "dev": 5, "train": 12}
EVAL_CLEAN, EVAL_PER_GROUP = 45, 35
EVAL_GROUPS = {  # rarest first, so that it gets the documents it needs
    "truly_unseen": V3.TRULY_UNSEEN,
    "newly_seen": V3.NEWLY_SEEN,
    "old": V2.TRAIN_KINDS,
}
SECOND_ERROR_SHARE = 0.2
TRAIN_NEW, TRAIN_VARIANT, TRAIN_PLAIN = 500, 200, 100
DEV_NEW, DEV_VARIANT, DEV_PLAIN = 50, 20, 10
REVIEW_ROWS = 40
EVAL_FILES = ("eval3.jsonl", "eval3.meta.jsonl", "eval3.chat.jsonl")
PARTS = ("train", "dev", "eval3")
ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------- hard negatives

_CONTRACTIONS = (
    ("do not", "don't"), ("does not", "doesn't"), ("is not", "isn't"), ("are not", "aren't"),
    ("will not", "won't"), ("cannot", "can't"), ("did not", "didn't"),
)  # fmt: skip
_BRITISH = (
    ("color", "colour"), ("behavior", "behaviour"), ("initialize", "initialise"),
    ("optimize", "optimise"), ("organize", "organise"), ("customize", "customise"),
    ("recognize", "recognise"), ("favor", "favour"), ("neighbor", "neighbour"),
)  # fmt: skip
_SWAPPED = (
    (r"\b[Ii]n order to\b", {"In order to": "To", "in order to": "to"}),
    (r"\btoward\b", {"toward": "towards"}),
    (r"\btowards\b", {"towards": "toward"}),
    (r"\bamong\b", {"among": "amongst"}),
    (r"(?<!\ba )\bwhile\b", {"while": "whilst"}),
    (r"\bbecause\b(?! of\b)", {"because": "due to the fact that"}),
)


def _first(text: str, m: re.Match, new: str) -> str:
    return text[: m.start()] + new + text[m.end() :]


def variants(text: str) -> list[tuple[str, str]]:
    """(name, rewritten text): each is `text` with one acceptable change of style."""
    out = []
    for long, short in _CONTRACTIONS:
        if m := re.search(rf"\b{long}\b", text):
            out.append(("contract", _first(text, m, short)))
        if m := re.search(rf"\b{short}\b", text):
            out.append(("expand", _first(text, m, long)))
    if m := re.search(r"\b(\w+, \w+), (and|or) (?=\w+[.;])", text):
        out.append(("serial_comma", _first(text, m, f"{m.group(1)} {m.group(2)} ")))
    for pattern, table in _SWAPPED:
        if (m := re.search(pattern, text)) and m.group(0) in table:
            out.append(("wording", _first(text, m, table[m.group(0)])))
    british = text
    for us, uk in _BRITISH:
        # "color" -> "colour" with its endings; "initialize" -> "initialise" loses the "e" too
        stem_us, stem_uk = us.removesuffix("e"), uk.removesuffix("e")
        british = re.sub(rf"\b{stem_us}(?=(?:e|es|ed|ing|s)?\b)", stem_uk, british)
    if british != text:
        out.append(("british", british))
    return [(name, new) for name, new in out if new != text]


def hard_negatives(rows: list[dict], n_variant: int, n_plain: int, rng: random.Random):
    """[(row, document, variant name)]: gold is the empty list. Rows are used once."""
    pool = list(rows)
    rng.shuffle(pool)
    out, rest = [], []
    for row in pool:
        options = variants(row["text"]) if len(out) < n_variant else []
        if options:
            name, text = rng.choice(options)
            out.append((row, text, name))
        else:
            rest.append(row)
    want = n_variant + n_plain - len(out)
    if len(rest) < want:
        raise ValueError(f"only {len(rest) + len(out)} paragraphs for hard negatives")
    return out + [(row, row["text"], "plain") for row in rest[:want]]


# ---------------------------------------------------------------- picking paragraphs


def split_groups(rows: Sequence[dict], seed: int) -> dict[str, list[dict]]:
    """Whole source packages go to one part; each part then keeps its cap per package."""
    by_group: defaultdict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_group[r["group"]].append(r)
    order = sorted(by_group)
    rng = random.Random(seed)  # noqa: S311 - reproducible split
    rng.shuffle(order)
    a = round(GROUP_SHARE["eval3"] * len(order))
    b = a + round(GROUP_SHARE["dev"] * len(order))
    parts = {}
    for name, groups in (("eval3", order[:a]), ("dev", order[a:b]), ("train", order[b:])):
        kept = []
        for g in groups:
            members = by_group[g]
            kept += rng.sample(members, min(PACKAGE_CAP[name], len(members)))
        rng.shuffle(kept)
        parts[name] = kept
    return parts


def _found(row: dict, kinds: Sequence[str], vocab: frozenset[str], rng: random.Random) -> dict:
    return V3.sites_of(row["text"], kinds, rng, vocab)


def errored(
    rows: list[dict],
    kinds: Sequence[str],
    n: int,
    counts: Sequence[int],
    vocab: frozenset[str],
    rng: random.Random,
) -> list[tuple[dict, V2.Doc]]:
    """`n` rows that can take an error of `kinds`, removed from `rows`, each with its document."""
    picked = []
    for row in list(rows):
        if len(picked) == n:
            break
        if found := _found(row, kinds, vocab, rng):
            picked.append((row, found))
            rows.remove(row)
    # fewest options first, so that the rare kinds are used where they are the only choice
    picked.sort(key=lambda p: len(p[1]))
    used: dict[str, int] = {}
    return [
        (row, V3.draw_doc(row["text"], found, used, rng.choice(counts), rng))
        for row, found in picked
    ]


def one_or_two(rng_share: float = SECOND_ERROR_SHARE) -> list[int]:
    twos = round(rng_share * 100)
    return [2] * twos + [1] * (100 - twos)


def make_eval(rows: list[dict], vocab: frozenset[str]) -> list[tuple[dict, V2.Doc, str]]:
    rng = random.Random(SEED + 1)  # noqa: S311
    rows = list(rows)
    # the clean documents are drawn first, from everything: not just what no finder could touch
    clean = [rows.pop() for _ in range(EVAL_CLEAN)]
    out = [(row, V2.Doc(row["text"], [], []), "clean") for row in clean]
    for group, kinds in EVAL_GROUPS.items():
        made = errored(rows, kinds, EVAL_PER_GROUP, one_or_two(), vocab, rng)
        if len(made) < EVAL_PER_GROUP:
            raise ValueError(f"eval3 group {group}: only {len(made)} documents")
        out += [(row, doc, group) for row, doc in made]
    rng.shuffle(out)
    return out


def make_additions(
    rows: list[dict],
    top_up: list[dict],
    sizes: tuple[int, int, int],
    vocab: frozenset[str],
    seed: int,
) -> tuple[list[tuple[dict, V2.Doc, str]], dict]:
    """Newly-seen documents plus hard negatives. `top_up` is used only if `rows` runs short."""
    n_new, n_variant, n_plain = sizes
    rng = random.Random(seed)  # noqa: S311
    rows, top_up = list(rows), list(top_up)
    counts = (1, 2, 3)
    made = errored(rows, V3.NEWLY_SEEN, n_new, counts, vocab, rng)
    from_top_up = 0
    if len(made) < n_new:
        extra = errored(top_up, V3.NEWLY_SEEN, n_new - len(made), counts, vocab, rng)
        from_top_up = len(extra)
        made += extra
    out = [(row, doc, "newly_seen") for row, doc in made]
    negatives = hard_negatives(rows, n_variant, n_plain, rng)
    out += [(row, V2.Doc(text, [], []), f"hard_negative_{name}") for row, text, name in negatives]
    stats = {
        "newly_seen_docs": len(made),
        "newly_seen_from_v2_leftovers": from_top_up,
        "hard_negatives": dict(sorted(Counter(n for _, _, n in negatives).items())),
    }
    return out, stats


# ---------------------------------------------------------------- files


def serialise(items, prefix: str, split: str, *, with_group: bool):
    """(record lines, chat lines, meta dicts)."""
    records, chats, metas = [], [], []
    for n, (row, doc, group) in enumerate(items, 1):
        rec = V3.to_record(f"{prefix}-{n:04d}", split, f"human-{row['type']}", doc)
        Example.from_dict(rec)
        meta = {
            "id": rec["id"],
            "origin": "human",
            "error_kinds": doc.kinds,
            "kind_group": group,
            "source_type": row["type"],
            "source_file": row["file"],
            "source_group": row["group"],
        }
        if with_group:  # the field eval2_run's grouping reads: true when no new-to-v3 kind
            meta["seen_kinds_only"] = group != "truly_unseen"
        records.append(json.dumps(rec, ensure_ascii=False, sort_keys=True))
        chats.append(json.dumps(build_v2.chat_row(rec, doc.changes), ensure_ascii=False))
        metas.append(meta)
    return records, chats, metas


def write_set(folder: Path, name: str, records, chats, metas) -> None:
    build_v2._lines(folder / f"{name}.jsonl", records)
    build_v2._lines(folder / f"{name}.chat.jsonl", chats)
    build_v2._lines(folder / f"{name}.meta.jsonl", [json.dumps(m, sort_keys=True) for m in metas])


def write_review(path: Path, records: Sequence[str], metas: Sequence[dict]) -> None:
    """40 eval3 rows: 10 of each kind group and 10 clean."""
    rng = random.Random(build_v2.SEED)  # noqa: S311
    picked = []
    for group in ("truly_unseen", "newly_seen", "old", "clean"):
        where = [i for i, m in enumerate(metas) if m["kind_group"] == group]
        picked += rng.sample(where, REVIEW_ROWS // 4)
    with path.open("w", newline="", encoding="utf-8") as f:
        sheet = csv.writer(f)
        sheet.writerow(["row", "kind_group", "kinds", "document", "gold", "note"])
        for n, i in enumerate(picked, 1):
            rec = json.loads(records[i])
            gold = json.dumps(rec["reference"]["changes"], ensure_ascii=False)
            kinds = " ".join(metas[i]["error_kinds"])
            sheet.writerow([n, metas[i]["kind_group"], kinds, rec["input"]["document"], gold, ""])


def v2_leftovers(pool: Sequence[dict]) -> tuple[list[dict], list[dict]]:
    """(unused paragraphs of v2's training packages, dropped paragraphs of dev2's packages)."""
    _, dev, train, dropped = P.split_pool(
        pool, n_eval=build_v2.N_EVAL, n_dev=build_v2.N_DEV, cap=build_v2.HELD_CAP,
        seed=build_v2.SEED,
    )  # fmt: skip
    wanted = min(build_v2.N_TRAIN_HUMAN, len(train))
    chosen = set(random.Random(build_v2.SEED).sample(range(len(train)), wanted))  # noqa: S311
    dev_groups = {r["group"] for r in dev}
    left = [r for i, r in enumerate(train) if i not in chosen]
    return left, [r for r in dropped if r["group"] in dev_groups]


def doc_overlap(train_records: Sequence[str], held_path: Path) -> dict:
    """Counts from the project's overlap checker, plus the highest share of one held document's
    word 5-grams found in one training document. No text or id is returned."""
    train = [Example.from_dict(json.loads(x)) for x in train_records]
    held = read_jsonl(held_path)
    hits = find_overlaps(train, held)
    train_grams = [ngrams(str(e.input.get("document", ""))) for e in train]
    highest = 0.0
    for e in held:
        grams = ngrams(str(next(iter(e.input.get(k) for k in ("document", "passage", "brief")
                                      if e.input.get(k)), "")))  # fmt: skip
        if grams:
            highest = max(highest, max(len(grams & g) for g in train_grams) / len(grams))
    return {
        "hits": len(hits),
        "hits_by_field": dict(sorted(Counter(h.field for h in hits).items())),
        "highest_document_5gram_share": round(highest, 4),
    }


def stage(data: Path, staging: Path) -> dict:
    vocab = F.load_vocab()
    v2 = data / "v2"
    pool = [json.loads(x) for x in (v2 / "pool.jsonl").read_text().splitlines()]
    fresh = [json.loads(x) for x in (staging / "fresh_pool.jsonl").read_text().splitlines()]
    shared = {r["group"] for r in fresh} & {P.group_name(r["group"]) for r in pool}
    if shared:
        raise ValueError(f"{len(shared)} fresh packages are also in the v2 pool")
    parts = split_groups(fresh, SEED)
    train_left, dev_left = v2_leftovers(pool)

    evals = make_eval(parts["eval3"], vocab)
    e_records, e_chats, e_metas = serialise(evals, "docllm-eval3", "heldout", with_group=True)

    stats = {}
    sets = {}
    for name, sizes, spare, seed in (
        ("train", (TRAIN_NEW, TRAIN_VARIANT, TRAIN_PLAIN), train_left, SEED + 2),
        ("dev", (DEV_NEW, DEV_VARIANT, DEV_PLAIN), dev_left, SEED + 3),
    ):
        items, stats[name] = make_additions(parts[name], spare, sizes, vocab, seed)
        new = serialise(items, f"docllm-{name}3-new", "train", with_group=False)
        old = [
            (v2 / f"{name}{s}.jsonl").read_text(encoding="utf-8").splitlines()
            for s in ("", ".chat", ".meta")
        ]
        # v2's lines are copied exactly; only the order of the training set is shuffled
        mixed = list(
            zip(old[0] + new[0], old[1] + new[1],
                [json.loads(x) for x in old[2]] + new[2], strict=True)
        )  # fmt: skip
        if name == "train":
            random.Random(build_v2.SEED).shuffle(mixed)  # noqa: S311
        sets[name] = tuple(list(x) for x in zip(*mixed, strict=True))
        stats[name]["combined"] = build_v2.mix_stats(sets[name][0], sets[name][2])
        stats[name]["new_packages"] = len({m["source_group"] for m in new[2]})
        stats[name]["new_mix"] = build_v2.mix_stats(new[0], new[2])
    sets["eval3"] = (e_records, e_chats, e_metas)

    new_groups = {
        name: sorted(
            {m["source_group"] for m in sets[name][2]
             if m["id"].startswith(("docllm-eval3", f"docllm-{name}3-new"))}
        )
        for name in PARTS
    }  # fmt: skip
    for a, b in (("eval3", "train"), ("eval3", "dev"), ("dev", "train")):
        # train3/dev3 may only share a package when both took it from v2's own leftovers
        if set(new_groups[a]) & set(new_groups[b]):
            raise ValueError(f"a new source package is in both {a} and {b}")
    v2_groups = {P.group_name(r["group"]) for r in pool}
    if set(new_groups["eval3"]) & v2_groups:
        raise ValueError("an eval3 package is also in the v2 pool")

    for name in PARTS:
        write_set(staging, name, *sets[name])
    write_review(staging / "eval3_review.csv", e_records, e_metas)
    held = ROOT / "scripts" / "doclm" / "data"
    report = {
        "seed": SEED,
        "group_share": GROUP_SHARE,
        "package_cap": PACKAGE_CAP,
        "fresh_pool_paragraphs": len(fresh),
        "capped_paragraphs": {k: len(v) for k, v in parts.items()},
        "eval3": {
            "docs": len(e_records),
            "by_group": dict(Counter(m["kind_group"] for m in e_metas)),
            "kind_counts": dict(Counter(k for m in e_metas for k in m["error_kinds"])),
            "errors_per_doc": dict(sorted(Counter(len(m["error_kinds"]) for m in e_metas).items())),
            "packages": len({m["source_group"] for m in e_metas}),
            "by_source_type": dict(Counter(m["source_type"] for m in e_metas)),
        },
        "train3": stats["train"],
        "dev3": stats["dev"],
        "new_packages_per_part": {k: len(v) for k, v in new_groups.items()},
        "overlap_train3_vs_eval3": doc_overlap(sets["train"][0], staging / "eval3.jsonl"),
        "overlap_train3_vs_eval2": doc_overlap(sets["train"][0], v2 / "eval2.jsonl"),
        "overlap_train3_vs_heldout": doc_overlap(sets["train"][0], held / "heldout.v1.jsonl"),
    }
    (staging / "BUILD_REPORT.json").write_text(json.dumps(report, indent=2) + "\n")
    (staging / "NEW_PACKAGES.json").write_text(json.dumps(new_groups, indent=2) + "\n")
    return report


def package_doc(new_groups: dict[str, list[str]]) -> str:
    out = [
        "# docLM v3: source packages of the new paragraphs",
        "",
        "Ubuntu source packages. None of these gave a paragraph to the v2 pool, and no package is",
        "in two lists. train3 also holds v2's 2,000 rows, and dev3 the 100 dev2 rows, unchanged.",
    ]
    for name, title in (("eval3", "eval3"), ("train", "train3 (new rows)"),
                        ("dev", "dev3 (new rows)")):  # fmt: skip
        out += ["", f"## {title}: {len(new_groups[name])} packages", "",
                ", ".join(new_groups[name])]  # fmt: skip
    return "\n".join(out) + "\n"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze(staging: Path, out: Path, hash_file: Path, package_file: Path) -> None:
    if hash_file.exists() or (out / "eval3.jsonl").exists():
        raise build_v2.Refused("eval3 is already frozen; it is never rebuilt")
    out.mkdir(parents=True, exist_ok=True)
    names = [f"{p}{s}.jsonl" for p in PARTS for s in ("", ".chat", ".meta")]
    for name in (*names, "BUILD_REPORT.json", "NEW_PACKAGES.json", "eval3_review.csv"):
        shutil.copyfile(staging / name, out / name)
    (out / "SHA256SUMS").write_text("".join(f"{_sha(out / n)}  {n}\n" for n in sorted(names)))
    hash_file.write_text(
        "".join(f"{_sha(out / n)}  {n}\n" for n in EVAL_FILES) + "frozen: eval3 of build v3\n",
        encoding="utf-8",
    )
    package_file.write_text(
        package_doc(json.loads((out / "NEW_PACKAGES.json").read_text())), encoding="utf-8"
    )
    for name in EVAL_FILES:
        os.chmod(out / name, 0o444)
    # the staged copies of eval3 are removed so that only the frozen files remain
    for name in EVAL_FILES:
        (staging / name).unlink()


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("stage")
    s.add_argument("--data", type=Path, required=True)
    s.add_argument("--staging", type=Path, required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--staging", type=Path, required=True)
    f.add_argument("--out", type=Path, required=True)
    f.add_argument("--hash-file", type=Path, required=True)
    f.add_argument("--package-file", type=Path, default=ROOT / "docs/doclm/V3_PACKAGES.md")
    args = ap.parse_args(argv)
    if (ROOT / "docs/doclm/EVAL3_HASH.txt").exists():
        print("refused: eval3 is frozen", file=sys.stderr)
        return 2
    try:
        if args.command == "stage":
            report = stage(args.data.expanduser(), args.staging.expanduser())
            print(json.dumps(report, indent=2))
        else:
            freeze(
                args.staging.expanduser(), args.out.expanduser(), args.hash_file,
                args.package_file,
            )  # fmt: skip
            print("frozen")
    except build_v2.Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
