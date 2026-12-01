#!/usr/bin/env python3
"""Write fresh scratch secrets for the integration stack. Values are never printed.

    python3 deploy/nexus-integration/make_env.py ~/.local/state/nexus-integration

Writes DIRECTORY/stack.env, readable by its owner only. Refuses to overwrite, and refuses a
directory inside the repository. These secrets are for a throwaway local stack: delete the
directory when the stack is removed.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NAMES = (
    "NC_POSTGRES_PASSWORD",
    "NC_SECRET_KEY",
    "NC_ENCRYPTION_KEY",
    "MINIO_ROOT_PASSWORD",
    "COEDIT_POSTGRES_PASSWORD",
)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: make_env.py DIRECTORY", file=sys.stderr)
        return 2
    folder = Path(argv[0]).expanduser().resolve()
    if folder == REPO or REPO in folder.parents:
        print("refused: choose a directory outside the repository", file=sys.stderr)
        return 2
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = folder / "stack.env"
    lines = [f"{name}={secrets.token_hex(24)}" for name in NAMES]  # hex: safe inside a URL
    lines.append(f"MINIO_ROOT_USER=scratch{secrets.token_hex(4)}")
    generated = dict(line.split("=", 1) for line in lines)
    # The API's database URL is built here, so that the Compose file holds no URL with a login.
    login = ":".join(("nexuscloud", generated["NC_POSTGRES_PASSWORD"]))
    lines.append("NC_DATABASE_URL=postgresql+asyncpg://" + login + "@127.0.0.1:18432/nexuscloud")
    try:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print(f"refused: {target} already exists", file=sys.stderr)
        return 2
    with os.fdopen(descriptor, "w") as handle:
        handle.write("\n".join(lines) + "\n")
    print(f"wrote {target} (mode 600; values not shown)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
