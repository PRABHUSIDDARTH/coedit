#!/usr/bin/env python3
"""Static check that the lockfiles offer linux/arm64 and linux/amd64 builds of every native
package. It reads files only. It is NOT a build: see docs/DEPLOY.md ("Architectures").

    python3 deploy/prod/tests/check_arch.py [NEXUSCLOUD_CHECKOUT_OR_ITS_uv.lock]
"""

import json
import re
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ARCHES = {"amd64": ("x86_64", "x64"), "arm64": ("aarch64", "arm64")}


def python_lock(path: Path) -> list[str]:
    """Packages with compiled wheels but none for CPython 3.12 on Debian (glibc) per arch."""
    problems, native = [], 0
    for package in tomllib.loads(path.read_text())["package"]:
        wheels = [w["url"].rsplit("/", 1)[-1] for w in package.get("wheels", [])]
        if not wheels:
            if "sdist" in package:
                problems.append(f"{package['name']}: source only (compiled or built in the image)")
            continue
        if all(w.endswith("-none-any.whl") for w in wheels):
            continue
        linux = [w for w in wheels if "manylinux" in w]
        if not linux:  # e.g. a Windows- or macOS-only dependency, never installed on Linux
            continue
        native += 1
        for arch, (machine, _) in ARCHES.items():
            usable = [
                w for w in linux
                if re.search(rf"manylinux[^-]*_{machine}\b|manylinux[^-]*_{machine}\.", w)
                and re.search(r"-cp312-cp312-|-abi3-|-py3-none-|-py2\.py3-none-", w)
            ]
            if not usable:
                problems.append(f"{package['name']}: no {arch} wheel for Python 3.12")
    print(f"  {path.name}: {native} packages with Linux binary wheels checked")
    return problems


def pnpm_lock(path: Path) -> list[str]:
    """For every linux-x64-musl binary package there must be a linux-arm64-musl one."""
    names = set(re.findall(r"^  '?((?:@[^@'\s]+/)?[^@'\s]+)@[^:]*'?:", path.read_text(), re.M))
    x64 = sorted(n for n in names if re.search(r"linux-?x64-musl|linuxmusl-x64", n))
    missing = [
        n for n in x64
        if n.replace("x64", "arm64") not in names
    ]
    print(f"  {path.relative_to(REPO)}: {len(x64)} musl binary packages checked")
    return [f"{n}: no arm64 counterpart" for n in missing] + (
        [] if x64 else ["no native packages found: the pattern no longer matches"]
    )


def npm_lock(path: Path) -> list[str]:
    packages = json.loads(path.read_text())["packages"]
    names = {p.rsplit("node_modules/", 1)[-1] for p in packages}
    x64 = sorted(n for n in names if re.search(r"linux-x64", n))
    print(f"  {path.relative_to(REPO)}: {len(x64)} linux binary packages checked")
    return [f"{n}: no arm64 counterpart" for n in x64 if n.replace("x64", "arm64") not in names]


def main(argv: list[str]) -> int:
    problems = python_lock(REPO / "backend/uv.lock")
    if argv:
        other = Path(argv[0])
        problems += python_lock(other / "uv.lock" if other.is_dir() else other)
    problems += pnpm_lock(REPO / "frontend/pnpm-lock.yaml")
    problems += npm_lock(REPO / "sync/package-lock.json")
    for problem in problems:
        print(f"  CHECK {problem}")
    print("static architecture check:", "nothing missing" if not problems else f"{len(problems)} to look at")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
