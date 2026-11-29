#!/usr/bin/env python3
"""Fresh paragraphs for v3 from Ubuntu packages that are NOT installed and gave nothing to v2.

A seeded sample of archive packages is fetched with `apt-get download` (no root, nothing is
installed) and unpacked with `dpkg-deb -x`, each into its own new folder. Man pages and doc text
files are read with human_pool's functions and filters; symbolic links and `.so` include pages are
skipped. A package is left out when its binary or source name matches any package in the v2 pool.
Prints counts only.

    ~/doclm-env/bin/python -B scripts/doclm/pool_v3.py --v2-pool ~/doclm-data/v2/pool.jsonl \
        --work ~/doclm-data/v3-debs --out ~/doclm-data/v3-staging
"""

from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import data_filters as F
import human_pool as P

SEED = 17
SECTIONS = {
    "admin", "comm", "database", "editors", "electronics", "graphics", "hamradio", "mail",
    "math", "misc", "net", "otherosfs", "science", "shells", "sound", "text", "utils", "vcs",
    "video", "web",
}  # fmt: skip
SKIP_NAME = re.compile(
    r"^(?:lib|python|node-|golang|ruby|r-|rust|haskell|ghc|fonts-|texlive|linux-|gir1|php)"
    r"|-(?:dev|dbg|dbgsym|data|l10n|i18n|fonts|icons|themes)$"
)
MAX_SIZE_KB = 6000
BATCH, WORKERS = 20, 8


def stanzas(text: str) -> Iterable[dict[str, str]]:
    for block in text.split("\n\n"):
        fields = dict(re.findall(r"^([A-Za-z-]+): (.+)$", block, re.MULTILINE))
        if "Package" in fields:
            yield fields


def candidates(available: str, installed: set[str], used: set[str]) -> list[tuple[str, str]]:
    """(binary package, source group), one binary per source, in a fixed order."""
    best: dict[str, str] = {}
    for s in stanzas(available):
        name = s["Package"]
        source = s.get("Source", name).split(" ")[0]
        section = s.get("Section", "").rsplit("/", 1)[-1]
        names = {P.group_name(name), P.group_name(source)}
        if section not in SECTIONS or SKIP_NAME.search(name) or names & used:
            continue
        if name in installed or int(s.get("Installed-Size", "0") or 0) > MAX_SIZE_KB:
            continue
        group = P.group_name(source)
        # the binary named like its source usually carries the man pages
        if group not in best or name == source or (best[group] != source and name < best[group]):
            best[group] = name
    return sorted((binary, group) for group, binary in best.items())


def fetch(batch: Sequence[tuple[str, str]], work: Path) -> None:
    """Download one batch into its own folder, then unpack each package into a new folder."""
    for binary, _ in batch:
        target = work / "pkg" / binary
        if target.exists():
            continue
        download = work / "deb" / binary
        download.mkdir(parents=True, exist_ok=True)
        if not list(download.glob("*.deb")):
            subprocess.run(  # noqa: S603 - fixed command; the name comes from the apt index
                ["/usr/bin/apt-get", "download", "--", binary],
                cwd=download,
                capture_output=True,
                timeout=300,
                check=False,
            )
        for deb in download.glob("*.deb"):
            target.mkdir(parents=True, exist_ok=True)
            subprocess.run(  # noqa: S603 - fixed command, paths passed as arguments
                ["/usr/bin/dpkg-deb", "-x", str(deb.resolve()), str(target.resolve())],
                capture_output=True,
                timeout=300,
                check=False,
            )


def text_files(root: Path) -> list[tuple[str, Path]]:
    """(type, path) for English man pages and doc text files. Symbolic links are never followed."""
    top = root.resolve()
    out = []
    for section in range(1, 9):
        folder = root / "usr" / "share" / "man" / f"man{section}"
        out += [("man", p) for p in sorted(folder.glob("*.gz"))]
    for p in sorted((root / "usr" / "share" / "doc").rglob("*")):
        name = p.name.removesuffix(".gz")
        if P._DOC_NAME.search(name) and not P.excluded_file(name):
            out.append(("doc", p))
    return [
        (kind, p)
        for kind, p in out
        if not p.is_symlink() and p.is_file() and top in p.resolve().parents
    ]


def paragraphs(kind: str, path: Path, vocab: frozenset[str]) -> list[str]:
    try:
        if kind == "man" and P._read(path).lstrip().startswith(".so "):
            return []
        found = P.blocks_of(kind, path)
    except (OSError, EOFError, subprocess.SubprocessError):
        return []
    return [t for t in found if P.reject_reason(t, vocab) is None]


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--v2-pool", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--packages", type=int, default=2400)
    args = ap.parse_args(argv)
    out, work = args.out.expanduser(), args.work.expanduser()
    if (out / "fresh_pool.jsonl").exists():
        print(f"refused: {out}/fresh_pool.jsonl exists", file=sys.stderr)
        return 2
    v2 = [json.loads(x) for x in args.v2_pool.expanduser().read_text().splitlines()]
    used = {P.group_name(r["group"]) for r in v2}
    available = subprocess.run(  # a fixed command
        ["/usr/bin/apt-cache", "dumpavail"], capture_output=True, text=True, check=True
    ).stdout
    status = (P.DPKG / "status").read_text(errors="replace")
    installed = {
        s["Package"] for s in stanzas(status) if s.get("Status", "").endswith(" installed")
    }
    found = candidates(available, installed, used)
    picked = random.Random(SEED).sample(found, min(args.packages, len(found)))  # noqa: S311
    batches = [picked[i : i + BATCH] for i in range(0, len(picked), BATCH)]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(lambda b: fetch(b, work), batches))
    vocab = F.load_vocab()
    jobs = [
        (binary, group, kind, path)
        for binary, group in picked
        for kind, path in text_files(work / "pkg" / binary)
    ]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        texts = list(pool.map(lambda j: paragraphs(j[2], j[3], vocab), jobs))
    seen: set[str] = set()
    rows = []
    for (binary, group, kind, path), found_texts in zip(jobs, texts, strict=True):
        for text in found_texts:
            if text not in seen:
                seen.add(text)
                where = f"{binary}:{path.relative_to(work / 'pkg' / binary)}"
                rows.append({"text": text, "file": where, "group": group, "type": kind})
    base = P.dedupe(v2)  # the v2 pool goes first, so what is kept after it is new
    fresh = P.dedupe([*base, *rows])[len(base) :]
    stats = {
        "seed": SEED,
        "candidate_source_packages": len(found),
        "sampled": len(picked),
        "unpacked": sum((work / "pkg" / b).is_dir() for b, _ in picked),
        "text_files": dict(Counter(j[2] for j in jobs)),
        "paragraphs": len(fresh),
        "packages": len({r["group"] for r in fresh}),
        "by_type": dict(sorted(Counter(r["type"] for r in fresh).items())),
        "packages_shared_with_v2_pool": len({r["group"] for r in fresh} & used),
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "fresh_pool.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in fresh), encoding="utf-8"
    )
    (out / "FRESH_POOL_REPORT.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
