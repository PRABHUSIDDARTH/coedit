#!/usr/bin/env python3
"""Set up the NexusCloud beside Coedit. It publishes no port, so run this inside its container:

    dc cp deploy/prod/scripts/nexus_admin.py nexus-api:/tmp/nexus_admin.py
    dc exec nexus-api python /tmp/nexus_admin.py COMMAND

register   make the one NexusCloud account that Coedit's key will belong to
whoami     show its user id (for NEXUS_ADMIN_USER_IDS)
guard      show the free-tier guard's limits and usage (needs NEXUS_ADMIN_USER_IDS)
connect-r2, connect-b2   connect one bucket
key        make an API key with the three storage scopes; shown ONCE
keys       list keys (names, prefixes, expiry; never the keys)
revoke     revoke a key by id

Everything secret is asked for without echo and is never an argument, so none reaches the shell
history or the process list. Standard library only. docs/DEPLOY.md, "Connect the storage pool".
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
import urllib.error
import urllib.request
from collections.abc import Callable

SCOPES = ["storage:read", "storage:write", "storage:delete"]
KEY_DAYS = 365  # NexusCloud's longest
COMMANDS = ("register", "whoami", "guard", "connect-r2", "connect-b2", "key", "keys", "revoke")
Ask = Callable[[str], str]


class Nexus:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/") + "/api/v1"
        self.token = ""

    def call(self, method: str, path: str, body: dict | None = None) -> object:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(  # noqa: S310  (the base is the operator's own service)
            self.base + path, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as reply:  # noqa: S310
                text = reply.read()
        except urllib.error.HTTPError as error:
            # only the status: a reply body is not known to be free of what was sent
            sys.exit(f"{method} {path} was refused: HTTP {error.code}")
        except urllib.error.URLError:
            sys.exit(f"{method} {path}: NexusCloud did not answer")
        return json.loads(text) if text else None


def main(argv: list[str], *, ask: Ask = input, ask_secret: Ask = getpass.getpass) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("--base", default="http://127.0.0.1:7575")
    args = parser.parse_args(argv)
    nexus = Nexus(args.base)

    email = ask("NexusCloud account e-mail: ").strip()
    password = ask_secret("NexusCloud account password: ")
    if args.command == "register":
        names = {"first_name": ask("First name: "), "last_name": ask("Last name: ")}
        made = nexus.call("POST", "/auth/register", {**names, "email": email, "password": password})
        print(f"registered; user id {made['id']}")
        return
    nexus.token = nexus.call("POST", "/auth/login", {"email": email, "password": password})[
        "access_token"
    ]

    if args.command == "whoami":
        me = nexus.call("GET", "/auth/me")
        print(f"user id {me['id']}, plan {me.get('plan')}")
    elif args.command == "guard":
        print(json.dumps(nexus.call("GET", "/admin/backends"), indent=2))
    elif args.command in ("connect-r2", "connect-b2"):
        provider = args.command.removeprefix("connect-")
        bucket = ask("Bucket name: ").strip()
        body: dict = {"provider": provider, "bucket_name": bucket, "display_name": provider.upper()}
        credentials = {}
        if provider == "r2":
            credentials["account_id"] = ask("R2 account id (32 hex characters): ").strip()
        else:
            body["region"] = ask(
                "B2 region, e.g. the middle of s3.<region>.backblazeb2.com: "
            ).strip()
        credentials["aws_access_key_id"] = ask("Bucket-scoped access key id: ").strip()
        credentials["aws_secret_access_key"] = ask_secret("Its secret key: ").strip()
        made = nexus.call("POST", "/connections", {**body, "credentials": credentials})
        print(f"connected; connection id {made['id']}")
    elif args.command == "key":
        made = nexus.call(
            "POST",
            "/api-keys",
            {"name": "coedit", "scopes": SCOPES, "expires_in_days": KEY_DAYS},
        )
        print(f"key id {made['id']}, expires {made['expires_at']}")
        print("Put this in deploy/prod/.env as NEXUSCLOUD_TOKEN. It is not shown again:")
        print(made["key"])
    elif args.command == "keys":
        print(json.dumps(nexus.call("GET", "/api-keys"), indent=2))
    elif args.command == "revoke":
        key_id = ask("Key id to revoke: ").strip()
        if not key_id.replace("-", "").isalnum():
            sys.exit("that is not a key id")
        nexus.call("DELETE", f"/api-keys/{key_id}")
        print("revoked")


if __name__ == "__main__":
    main(sys.argv[1:])
