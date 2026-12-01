#!/usr/bin/env python3
"""v1c: a deterministic clean pass over the v1 suggest_edits build. It only drops whole examples.

Kept lines are copied byte for byte, and the same ids are removed from .jsonl, .meta.jsonl and
.chat.jsonl. The source folder is never written to. Nothing here reads a held-out file.

    python3 scripts/doclm/clean_v1.py --src ~/doclm-data/v1 --out ~/doclm-data/v1c

Exit codes: 0 done, 2 refused, 3 stop (fewer train examples than --min-train).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import error_injector as E

SPLITS = ("train", "dev")
SUFFIXES = (".jsonl", ".meta.jsonl", ".chat.jsonl")
KINDS = ("typo", "agreement", "doubled", "tense", "style")
MIN_TRAIN = 900

# (a) tense labels judged doubtful by hand in the v1 printout
DOUBTFUL_TENSE_IDS = tuple(
    f"docllm-train-edit-{n}"
    for n in (
        "0602", "0541", "0085", "0240", "0248", "0358", "0368",
        "0938", "0423", "0450", "0516", "1096", "0968",
    )
)  # fmt: skip
# slips found in the v1 printout; rule (b) must catch every one of them on the real data
KNOWN_SLIP_IDS = tuple(
    f"docllm-train-edit-{n}"
    for n in ("0179", "0461", "0531", "0731", "0886", "0930", "1047", "1122")
)

# (c) every wordy phrase the injector can produce, plus the two the task names
STYLE_PHRASES = tuple(
    dict.fromkeys([r.wordy for r in E._STYLE_RULES] + ["in order to", "at this point in time"])
)
# other forms of the one-word phrases: counted for the report, never a reason to drop
_INFLECTIONS = re.compile(r"\b(?:commenc(?:es|ed|ing)|utiliz(?:es|ed|ing))\b", re.IGNORECASE)

# the article itself must be "a", "an", "A" or "An", followed by a number or a word
_ARTICLE = re.compile(r"\b([Aa]n?)\s+[\"'(]?(\d[\d,]*|[A-Za-z][A-Za-z0-9'-]*)")
# vowel letter, consonant sound
_CONSONANT_SOUND = re.compile(r"(?:one|once|uni|use|usu|uti|ute|eu|ewe)", re.IGNORECASE)
# "an" before these is wrong. Narrower than the list above: "an uninformed" is correct English
_NEVER_AN = re.compile(
    r"(?:one\b|once\b|unique|univers|unit|union|user|useful|usual|europe|euro\b)", re.IGNORECASE
)
# consonant letter, vowel sound
_VOWEL_SOUND = re.compile(r"(?:hour|honest|heir|honou?r)", re.IGNORECASE)
# after a capital "A" these mean "A" is a name ("Plan A is ready"), not an article
_NOT_AFTER_NAME_A = frozenset({"and", "is", "are", "or", "of", "in", "on", "at", "as"})

_LAST_PERIOD = re.compile(
    r"\blast\s+(?:week|month|year|summer|spring|winter|fall|autumn)\b", re.IGNORECASE
)
_EXACT_DATE = re.compile(
    r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r" \d{1,2}, \d{4}\b"
)


class Refused(Exception):
    pass


def _number_takes_an(num: str) -> bool | None:
    """True: said with a vowel sound (eight, eleven, eighteen). None: ambiguous ("1800")."""
    digits = num.replace(",", "")
    lead = num.split(",")[0]
    if digits.startswith("8"):
        return True
    if lead in ("11", "18") and (len(digits) == 2 or "," in num):
        return True
    if len(digits) == 4 and digits[:2] in ("11", "18"):
        return None  # "eleven hundred" or "one thousand one hundred"
    return False


def article_slips(text: str) -> list[str]:
    out = []
    for m in _ARTICLE.finditer(text):
        article, token = m.group(1), m.group(2).rstrip(",")
        an = article.lower() == "an"
        if token[0].isdigit():
            wants_an = _number_takes_an(token)
            bad = wants_an is not None and wants_an != an
        elif article == "A" and token in _NOT_AFTER_NAME_A:
            bad = False
        elif token[0].lower() in "aeiou":
            bad = bool(_NEVER_AN.match(token)) if an else not _CONSONANT_SOUND.match(token)
        else:
            acronym = token.split("-")[0]
            spelled = acronym.rstrip("0123456789").isupper()  # "an MP3", "an SUV"
            silent = bool(_VOWEL_SOUND.match(token))
            bad = not (silent or spelled) if an else silent
        if bad:
            out.append(m.group(0))
    return out


def apply_gold(document: str, changes: Sequence[dict]) -> str:
    """Apply gold changes by their positions in the ORIGINAL document, right to left."""
    spans = []
    for c in changes:
        at = document.find(c["original"])
        if at < 0 or document.find(c["original"], at + 1) >= 0:
            raise ValueError("a gold original is not found exactly once")
        spans.append((at, at + len(c["original"]), c["replacement"]))
    spans.sort(reverse=True)
    out, floor = document, len(document)
    for start, end, replacement in spans:
        if end > floor:
            raise ValueError("gold originals overlap")
        out, floor = out[:start] + replacement + out[end:], start
    return out


def style_leftovers(text: str) -> list[str]:
    return [p for p in STYLE_PHRASES if re.search(rf"\b{re.escape(p)}\b", text, re.IGNORECASE)]


def style_inflections(text: str) -> list[str]:
    return [m.group(0).lower() for m in _INFLECTIONS.finditer(text)]


def rule_hits(rec: dict) -> dict[str, list[str]]:
    """{rule: what matched} for one example; empty means keep. Rules b and c read the gold text."""
    clean = apply_gold(rec["input"]["document"], rec["reference"]["changes"])
    hits: dict[str, list[str]] = {}
    if rec["id"] in DOUBTFUL_TENSE_IDS:
        hits["a_doubtful_tense_id"] = [rec["id"]]
    if slips := article_slips(clean):
        hits["b_article_slip"] = slips
    if left := style_leftovers(clean):
        hits["c_style_phrase_left"] = left
    return hits


def rule_d_candidate(rec: dict, kinds: Sequence[str]) -> bool:
    """The mechanical half of rule (d): an is/are tense label after "Last <period>", with an exact
    date in the document. Whether the sentence is a general statement is NOT judged here."""
    if "tense" not in kinds:
        return False
    doc = rec["input"]["document"]
    if not _EXACT_DATE.search(doc):
        return False
    for c in rec["reference"]["changes"]:
        old, new = c["original"].split(), c["replacement"].split()
        if (
            not old
            or not new
            or (old[0].lower(), new[0].lower())
            not in (
                ("is", "was"),
                ("are", "were"),
            )
        ):
            continue
        before = doc[: doc.find(c["original"])]
        sentence = re.split(r"[.!?]\s+", before)[-1]
        if _LAST_PERIOD.search(sentence):
            return True
    return False


def _read_lines(path: Path) -> list[bytes]:
    return path.read_bytes().splitlines(keepends=True)


def _split_stats(recs: list[dict], metas: list[dict]) -> dict:
    n = len(recs)
    kinds = Counter(k for m in metas for k in m["error_kinds"])
    total = sum(kinds.values())
    errors = total - kinds["style"]

    def share(count: int, of: int) -> float:
        return round(count / of, 3) if of else 0.0

    return {
        "examples": n,
        "error_kind_counts": {k: kinds[k] for k in KINDS},
        "error_kind_share": {k: share(kinds[k], total) for k in KINDS},
        "error_kind_share_without_style": {k: share(kinds[k], errors) for k in KINDS[:-1]},
        "empty_changes_share": share(sum(not r["reference"]["changes"] for r in recs), n),
        "residents_opener_share": share(
            sum(r["input"]["document"].startswith(("Residents", "Dear Residents")) for r in recs), n
        ),
    }


def run_clean(
    src: Path,
    out: Path,
    *,
    min_train: int = MIN_TRAIN,
    required_ids: Sequence[str] = DOUBTFUL_TENSE_IDS + KNOWN_SLIP_IDS,
) -> dict:
    src, out = src.resolve(), out.resolve()
    if out == src or src in out.parents:
        raise Refused("the output folder must not be the source folder or inside it")
    if (out / "SHA256SUMS").exists():
        raise Refused(f"{out} is finished (it has SHA256SUMS); it is never changed")

    dropped: dict[str, dict[str, list[str]]] = {}
    inflections: Counter[str] = Counter()
    rule_d: list[str] = []
    kept_lines: dict[str, bytes] = {}
    stats, left, all_recs, all_metas, kind_of = {}, {}, [], [], {}
    for split in SPLITS:
        lines = {s: _read_lines(src / (split + s)) for s in SUFFIXES}
        rows = {s: [json.loads(x) for x in lines[s]] for s in SUFFIXES}
        ids = [r["id"] for r in rows[".jsonl"]]
        for s in SUFFIXES:
            if [r["id"] for r in rows[s]] != ids:
                raise ValueError(f"{split}{s}: ids do not line up with {split}.jsonl")
        keep = []
        for i, (rec, meta) in enumerate(zip(rows[".jsonl"], rows[".meta.jsonl"], strict=True)):
            kind_of[rec["id"]] = meta["error_kinds"]
            if rule_d_candidate(rec, meta["error_kinds"]):
                rule_d.append(rec["id"])
            if hits := rule_hits(rec):
                dropped[rec["id"]] = hits
            else:
                keep.append(i)
                clean = apply_gold(rec["input"]["document"], rec["reference"]["changes"])
                inflections.update(style_inflections(clean))
        for s in SUFFIXES:
            kept_lines[split + s] = b"".join(lines[s][i] for i in keep)
        recs = [rows[".jsonl"][i] for i in keep]
        metas = [rows[".meta.jsonl"][i] for i in keep]
        stats[split], left[split] = _split_stats(recs, metas), len(keep)
        all_recs += recs
        all_metas += metas

    missing = [i for i in required_ids if i not in dropped]
    if missing:
        raise ValueError(f"ids that must be dropped were not: {missing}")
    not_tense = [i for i in required_ids if i in DOUBTFUL_TENSE_IDS and "tense" not in kind_of[i]]
    if not_tense:
        raise ValueError(f"listed doubtful-tense ids without a tense label: {not_tense}")

    rules = ("a_doubtful_tense_id", "b_article_slip", "c_style_phrase_left")
    by_rule = {r: {i: h[r] for i, h in dropped.items() if r in h} for r in rules}
    first = Counter(next(r for r in rules if r in h) for h in dropped.values())
    report = {
        "status": "ok" if left["train"] >= min_train else "stop_train_below_minimum",
        "source": str(src),
        "min_train": min_train,
        "dropped": {
            "total": len(dropped),
            "by_split": {s: sum(f"-{s}-" in i for i in dropped) for s in SPLITS},
            "by_rule_non_exclusive": {r: len(by_rule[r]) for r in rules},
            "by_first_rule_hit": {r: first[r] for r in rules},
            "matches": by_rule,
        },
        "rule_d": {
            "applied": False,
            "reason": "a script cannot reliably tell whether a sentence is a general statement",
            "mechanical_candidates_not_dropped_for_this": len(rule_d),
            "candidates_still_kept": [i for i in rule_d if i not in dropped],
        },
        "style_phrases_checked": list(STYLE_PHRASES),
        "inflected_forms_left_in_kept_examples": dict(sorted(inflections.items())),
        "left": left,
        "splits": stats,
        "all": _split_stats(all_recs, all_metas),
    }
    out.mkdir(parents=True, exist_ok=True)
    for name, data in kept_lines.items():
        (out / name).write_bytes(data)
    (out / "CLEAN_REPORT.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    sums = "".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
        for p in sorted(out.iterdir())
        if p.name != "SHA256SUMS"
    )
    (out / "SHA256SUMS").write_text(sums, encoding="utf-8")
    return report


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--min-train", type=int, default=MIN_TRAIN)
    args = ap.parse_args(argv)
    try:
        report = run_clean(args.src.expanduser(), args.out.expanduser(), min_train=args.min_train)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    if report["status"] != "ok":
        print(f"STOP: train has {report['left']['train']} < {args.min_train}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
