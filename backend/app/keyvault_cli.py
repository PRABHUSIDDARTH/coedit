"""Operator commands for the provider-key vault: `python -m app.keyvault_cli rewrap`."""

import asyncio
import sys

from app.db import SessionLocal
from app.services import keyvault


async def _rewrap() -> int:
    async with SessionLocal() as db:
        done, bad = await keyvault.rewrap_all(db)
    print(f"rewrapped {done} key(s); {bad} could not be opened")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    if argv != ["rewrap"]:
        print("usage: python -m app.keyvault_cli rewrap", file=sys.stderr)
        return 2
    return asyncio.run(_rewrap())


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
