#!/usr/bin/env python3
"""Make the inference proxy's bearer token. The token is written to files and never printed.

Writes, in a directory outside the repository, readable by its owner only:
  token      the token alone (llama-server --api-key-file, and smoke_test.py --token-file)
  token.map  the same token as an nginx map line, included by the proxy

    python3 deploy/inference/make_token.py ~/.config/coedit-inference

It refuses to overwrite: delete both files to make a new token, then restart the proxy and
llama-server.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def write_new(path: Path, text: str) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(text)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: make_token.py DIRECTORY", file=sys.stderr)
        return 2
    folder = Path(argv[0]).expanduser().resolve()
    if folder == REPO or REPO in folder.parents:
        print("refused: choose a directory outside the repository", file=sys.stderr)
        return 2
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (folder / "token").exists() or (folder / "token.map").exists():
        print(f"refused: a token already exists in {folder}", file=sys.stderr)
        return 2
    token = secrets.token_hex(32)  # hex only, so it needs no escaping in the pattern below
    write_new(folder / "token", token + "\n")
    # "~" is a case-SENSITIVE pattern. A plain nginx map key ignores letter case.
    write_new(folder / "token.map", f'"~^Bearer {token}$" 1;\n')
    print(f"wrote {folder / 'token'} and {folder / 'token.map'} (mode 600; value not shown)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
