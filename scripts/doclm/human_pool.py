#!/usr/bin/env python3
"""A pool of plain English paragraphs from documentation already installed on this machine.

Sources: Python package METADATA long descriptions, README and text files under /usr/share/doc,
English man pages and info manuals. Nothing from user project folders is read, because they cannot
be shown to be written by people. "Human-written" rests on the kind of source; no code can verify
it. No network, no model.

A paragraph is kept only if it is 50-130 words of plain prose AND passes the same spelling and
formatting filters the v1 passages passed, so that injected errors are the only known ones.

    python3 scripts/doclm/human_pool.py --out ~/doclm-data/v2

Writes pool.jsonl and POOL_REPORT.json. Exit 3 if fewer than --min-pool paragraphs survive.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import random
import re
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import data_filters as F
from check_overlap import ngrams
from clean_v1 import article_slips

MIN_WORDS, MAX_WORDS = 50, 130
DEDUPE_ABOVE = 0.5  # share of the SHORTER paragraph's word 5-grams found in an earlier one
MIN_POOL = 600
# a group bigger than this stays in train: holding it out would throw most of it away
MAX_HELD_GROUP = 40
SITE_PACKAGES = Path.home() / "doclm-env" / "lib"
DIST_PACKAGES = Path("/usr/lib/python3/dist-packages")
DOC_ROOT = Path("/usr/share/doc")
MAN_ROOT = Path("/usr/share/man")  # only man1..man8 directly below: the English pages
INFO_ROOT = Path("/usr/share/info")
DPKG = Path("/var/lib/dpkg")

_LICENCE = re.compile(
    r"warrant|permission is (?:hereby )?granted|permission to (?:use|copy)|redistribut|licen[sc]"
    r"|copyright|trademark|liabilit|public domain|free software",
    re.IGNORECASE,
)
_NOT_PROSE = (
    ("url", re.compile(r"://|\bwww\.|\.(?:com|org|net|io)\b")),
    ("symbols", re.compile(r"[#*`_|<>\[\]{}=\\~^$@]")),
    ("path", re.compile(r"(?<!\band)(?<!\bI)/")),
    ("option", re.compile(r"(?:^|[\s(\"'])--?[A-Za-z0-9]|--")),
    ("call", re.compile(r"\w\(")),
    ("dotted_name", re.compile(r"[A-Za-z0-9]\.[a-z]{2,}\b")),
    ("quoting", re.compile(r"''|::")),
)
_ENDS = re.compile(r"[.!?][\"')]?$")
_EXCLUDED = re.compile(
    r"^(?:copyright|copying|licen[cs]e|notice|changelog|changes|news|authors|thanks|credits"
    r"|history)",
    re.IGNORECASE,
)
_DOC_NAME = re.compile(r"(?:^readme|\.(?:md|txt|rst)$)", re.IGNORECASE)
_MARKUP_START = re.compile(r"^(?:[#>|:]|[-+*] |\d+[.)] |\.\. |[=\-~^]{3,})")


# ---------------------------------------------------------------- one paragraph


def reject_reason(text: str, vocab: frozenset[str]) -> str | None:
    """Why `text` is not usable gold-clean prose, or None. The user-requested filters come first
    (length, plain prose, ASCII, no URLs); `unclean:`/`article` are the extra cleanliness ones."""
    if not MIN_WORDS <= len(text.split()) <= MAX_WORDS:
        return "length"
    if any(ord(c) > 126 for c in text):
        return "non_ascii"
    if _LICENCE.search(text):
        return "licence"
    for name, pattern in _NOT_PROSE:
        if pattern.search(text):
            return name
    if not text[0].isupper() or not _ENDS.search(text):
        return "fragment"
    tokens = text.split()
    wordy = sum(bool(re.fullmatch(r"[\"'(]*[A-Za-z]+(?:['-][A-Za-z]+)*[\"').,;:!?]*", t))
                for t in tokens)  # fmt: skip
    if wordy / len(tokens) < 0.9:
        return "not_mostly_words"
    if problems := F.clean_text_problems(text, vocab):
        return f"unclean:{problems[0]}"
    if article_slips(text):
        return "article"
    return None


USER_FILTERS = ("length", "non_ascii", "licence", "url", "symbols", "path", "option", "call",
                "dotted_name", "quoting", "fragment", "not_mostly_words")  # fmt: skip


# ---------------------------------------------------------------- blocks per format


def _flat(text: str) -> str:
    return " ".join(text.split())


def doc_blocks(text: str) -> list[str]:
    """Blank-line separated blocks that look like wrapped prose: one indent level (the first line
    may be indented a little more, as in info files), nothing indented 4+, no list/table/heading."""
    out = []
    for block in re.split(r"\n[ \t]*\n", text.replace("\r", "").expandtabs()):
        lines = [x for x in block.split("\n") if x.strip()]
        if not lines:
            continue
        indents = [len(x) - len(x.lstrip()) for x in lines]
        rest = set(indents[1:] or indents)
        if len(rest) != 1:
            continue
        base = rest.pop()
        if base > 3 or not 0 <= indents[0] - base <= 5:
            continue
        stripped = [x.strip() for x in lines]
        if any(_MARKUP_START.match(x) for x in stripped):
            continue
        out.append(_flat(" ".join(stripped)))
    return out


def man_blocks(rendered: str) -> list[str]:
    """Rendered with a very wide MANWIDTH, so each paragraph is exactly one line."""
    return [_flat(x) for x in rendered.split("\n") if x.strip()]


def metadata_body(raw: str) -> str:
    """The long description: everything after the first blank line of METADATA / PKG-INFO."""
    parts = raw.split("\n\n", 1)
    return parts[1] if len(parts) == 2 else ""


# ---------------------------------------------------------------- sources


def group_name(package: str) -> str:
    """One name per project, so a wheel, its Debian package and its -doc package stay together."""
    name = package.lower().replace("_", "-")
    name = re.sub(r"^python(?:3(?:\.\d+)?)?-", "", name)
    return re.sub(r"(?:-(?:doc|docs|man|common|data|dev))+$", "", name)


def excluded_file(name: str) -> bool:
    return bool(_EXCLUDED.match(name))


def _read(path: Path) -> str:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        return f.read()


def _dpkg_owners() -> dict[str, str]:
    """installed file path -> Debian SOURCE package name."""
    source: dict[str, str] = {}
    for stanza in (DPKG / "status").read_text(errors="replace").split("\n\n"):
        fields = dict(re.findall(r"^(Package|Source): (\S+)", stanza, re.MULTILINE))
        if "Package" in fields:
            source[fields["Package"]] = fields.get("Source", fields["Package"])
    owners = {}
    for listing in (DPKG / "info").glob("*.list"):
        package = listing.stem.split(":")[0]
        for line in listing.read_text(errors="replace").splitlines():
            owners[line] = source.get(package, package)
    return owners


def _render_man(path: Path) -> str:
    env = os.environ | {"LC_ALL": "C", "MANWIDTH": "10000", "MANPAGER": "cat"}
    man = subprocess.run(  # noqa: S603 - fixed command on a system man page
        ["/usr/bin/man", "--nh", "--nj", "-l", str(path)],
        capture_output=True,
        env=env,
        timeout=60,
        check=False,
    )
    plain = subprocess.run(
        ["/usr/bin/col", "-b"], input=man.stdout, capture_output=True, timeout=60, check=False
    )
    return plain.stdout.decode("utf-8", errors="replace")


def list_sources() -> list[tuple[str, Path, str]]:
    """(type, path, group), one entry per real file, in a fixed order."""
    owners = _dpkg_owners()
    found: list[tuple[str, Path, str]] = []
    for pattern in ("python*/site-packages/*.dist-info/METADATA",):
        for p in sorted(SITE_PACKAGES.glob(pattern)):
            found.append(("metadata", p, p.parent.name.split("-")[0]))
    for pattern in ("*.dist-info/METADATA", "*.egg-info/PKG-INFO", "*.egg-info"):
        for p in sorted(DIST_PACKAGES.glob(pattern)):
            if p.is_file():
                name = p.parent.name if p.parent != DIST_PACKAGES else p.name
                found.append(("metadata", p, name.split("-")[0].removesuffix(".egg")))
    for p in sorted(DOC_ROOT.rglob("*")):
        name = p.name.removesuffix(".gz")
        if p.is_file() and _DOC_NAME.search(name) and not excluded_file(name):
            fallback = p.relative_to(DOC_ROOT).parts[0]
            found.append(("doc", p, owners.get(str(p), fallback)))
    for section in range(1, 9):
        for p in sorted((MAN_ROOT / f"man{section}").glob("*.gz")):
            found.append(("man", p, owners.get(str(p), p.name.split(".")[0])))
    for p in sorted(INFO_ROOT.glob("*.info*.gz")):
        found.append(("info", p, owners.get(str(p), p.name.split(".info")[0])))
    seen: set[Path] = set()
    out = []
    for kind, path, package in found:
        real = path.resolve()
        if real not in seen:
            seen.add(real)
            out.append((kind, real, group_name(package)))
    return out


def blocks_of(kind: str, path: Path) -> list[str]:
    if kind == "man":
        return man_blocks(_render_man(path))
    text = _read(path)
    return doc_blocks(metadata_body(text) if kind == "metadata" else text)


# ---------------------------------------------------------------- dedupe and split


def dedupe(rows: Iterable[dict]) -> list[dict]:
    """Keep the first of any pair where more than DEDUPE_ABOVE of the shorter paragraph's word
    5-grams also occur in the other one."""
    kept: list[dict] = []
    sizes: list[int] = []
    index: defaultdict[tuple, list[int]] = defaultdict(list)
    for row in rows:
        grams = ngrams(row["text"])
        shared: Counter[int] = Counter(i for g in grams for i in index.get(g, ()))
        if any(n > DEDUPE_ABOVE * min(len(grams), sizes[i]) for i, n in shared.items()):
            continue
        for g in grams:
            index[g].append(len(kept))
        kept.append(row)
        sizes.append(len(grams))
    return kept


def _quotas(rows: Sequence[dict], n: int) -> dict[str, int]:
    """n split over the source types in proportion to the pool (largest remainder)."""
    counts = Counter(r["type"] for r in rows)
    exact = {t: n * c / len(rows) for t, c in counts.items()}
    out = {t: int(v) for t, v in exact.items()}
    for t in sorted(exact, key=lambda t: (out[t] - exact[t], t))[: n - sum(out.values())]:
        out[t] += 1
    return out


def split_pool(
    rows: Sequence[dict], *, n_eval: int, n_dev: int, cap: int, seed: int
) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """(eval, dev, train, dropped). Whole GROUPS go to one part, so no file is in two parts. A
    held-out group gives at most `cap` paragraphs; its other paragraphs are dropped."""
    rng = random.Random(seed)  # noqa: S311 - reproducible split
    groups: defaultdict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["group"]].append(r)
    order = sorted(groups)
    rng.shuffle(order)
    used: set[str] = set()
    parts, dropped = [], []
    for n in (n_eval, n_dev):
        quota = _quotas(rows, n)
        part: list[dict] = []
        # first by source-type quota, then any type if a quota cannot be filled
        for strict in (True, False):
            for name in order:
                if len(part) >= n:
                    break
                if name in used or len(groups[name]) > MAX_HELD_GROUP:
                    continue
                members = list(groups[name])
                rng.shuffle(members)
                take: list[dict] = []
                for r in members:
                    if len(take) == cap or len(part) + len(take) == n:
                        break
                    if strict and quota.get(r["type"], 0) <= 0:
                        continue
                    take.append(r)
                    quota[r["type"]] -= 1
                if take:
                    used.add(name)
                    part += take
                    dropped += [r for r in groups[name] if r not in take]
        if len(part) < n:
            raise ValueError(f"only {len(part)} paragraphs could be held out, {n} needed")
        parts.append(part)
    train = [r for r in rows if r["group"] not in used]
    return parts[0], parts[1], train, dropped


# ---------------------------------------------------------------- main


def collect(vocab: frozenset[str]) -> tuple[list[dict], dict]:
    sources = list_sources()

    def one(source: tuple[str, Path, str]):
        kind, path, group = source
        try:
            blocks = blocks_of(kind, path)
        except (OSError, EOFError, subprocess.SubprocessError):
            return source, [], Counter({"unreadable_file": 1})
        rows, why = [], Counter()
        for text in blocks:
            reason = reject_reason(text, vocab)
            if reason is None:
                rows.append({"text": text, "file": str(path), "group": group, "type": kind})
            elif reason != "length":
                why[reason] += 1
        return source, rows, why

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(one, sources))
    rows = [r for _, found, _ in results for r in found]
    rejected: Counter[str] = sum((why for _, _, why in results), Counter())
    unique = dedupe(rows)
    passed_user = len(unique) + len(rows) - len(unique)
    extra = sum(n for k, n in rejected.items() if k == "article" or k.startswith("unclean:"))
    stats = {
        "files_scanned": dict(Counter(k for k, _, _ in sources)),
        "length_ok_rejected_by_reason": dict(sorted(rejected.items())),
        "passed_requested_filters_before_extra_cleaning_and_dedupe": passed_user + extra,
        "removed_by_extra_cleanliness_filters": extra,
        "removed_as_duplicates": len(rows) - len(unique),
        "pool": len(unique),
        "pool_by_type": dict(sorted(Counter(r["type"] for r in unique).items())),
        "pool_files_by_type": {
            t: len({r["file"] for r in unique if r["type"] == t})
            for t in sorted({r["type"] for r in unique})
        },
        "pool_files": len({r["file"] for r in unique}),
        "pool_groups": len({r["group"] for r in unique}),
        "largest_groups": Counter(r["group"] for r in unique).most_common(10),
    }
    return unique, stats


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--min-pool", type=int, default=MIN_POOL)
    args = ap.parse_args(argv)
    out = args.out.expanduser()
    if (out / "pool.jsonl").exists():
        print(f"refused: {out}/pool.jsonl exists", file=sys.stderr)
        return 2
    rows, stats = collect(F.load_vocab())
    out.mkdir(parents=True, exist_ok=True)
    (out / "pool.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (out / "POOL_REPORT.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(stats, indent=2))
    if len(rows) < args.min_pool:
        print(f"STOP: pool has {len(rows)} < {args.min_pool}; add sources", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
