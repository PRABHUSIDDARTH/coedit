#!/usr/bin/env python3
"""Smoke test of a deployment, from the outside. Standard library only; creates nothing.

    python3 deploy/prod/smoke_test.py https://coedit.example.com

Run it from a machine OTHER than the VM, so that the closed-port check passes through the
cloud firewall. (Its one login attempt, for an address that does not exist, counts against the
login rate limit.) It does not sign in, so it does not test editing, uploads or Fix mistakes.
Exit code 0 = every check passed.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import secrets
import socket
import ssl
import sys
from urllib.parse import urlsplit

#: nothing may answer on these from outside: web, Postgres (both usual ports), Redis,
#: NexusCloud, the API, sync, Caddy's admin API, and the usual model-server ports
INTERNAL_PORTS = "3000,5173,5432,5433,6379,7575,8000,1234,2019,8009,8010,11434"
TIMEOUT = 15


class Failed(Exception):
    pass


def websocket_accept(key: str) -> str:
    magic = key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
    return base64.b64encode(hashlib.sha1(magic.encode()).digest()).decode()  # noqa: S324


class Target:
    def __init__(self, base: str, ca_file: str | None) -> None:
        parts = urlsplit(base)
        self.secure = parts.scheme == "https"
        self.host = parts.hostname or ""
        self.port = parts.port or (443 if self.secure else 80)
        self.netloc = parts.netloc
        self.context = ssl.create_default_context(cafile=ca_file) if self.secure else None

    def request(
        self, method: str, path: str, headers: dict | None = None, body: bytes | None = None,
        *, plain_port: int | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        if self.secure and plain_port is None:
            conn: http.client.HTTPConnection = http.client.HTTPSConnection(
                self.host, self.port, timeout=TIMEOUT, context=self.context
            )
        else:
            conn = http.client.HTTPConnection(self.host, plain_port or self.port, timeout=TIMEOUT)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            found = {k.lower(): v for k, v in response.getheaders()}
            # a 101 reply has no body to read
            data = b"" if response.status == 101 else response.read(100_000)
            return response.status, found, data
        finally:
            conn.close()


def expect(condition: bool, why: str) -> None:
    if not condition:
        raise Failed(why)


def check_health(t: Target) -> None:
    status, _, body = t.request("GET", "/api/health")
    expect(status == 200, f"status {status}")
    expect(json.loads(body) == {"status": "ok"}, "unexpected body")


def check_login_page(t: Target) -> None:
    status, _, _ = t.request("GET", "/login")
    expect(status == 200, f"status {status}")


def check_hsts(t: Target) -> None:
    _, headers, _ = t.request("GET", "/login")
    expect("max-age=" in headers.get("strict-transport-security", ""), "no header")


def check_csp(t: Target) -> None:
    _, headers, _ = t.request("GET", "/login")
    wanted = f"{'wss' if t.secure else 'ws'}://{t.netloc}"
    parts = headers.get("content-security-policy", "").split(";")
    connect = next((p.split() for p in parts if p.split()[:1] == ["connect-src"]), [])
    expect(wanted in connect, f"connect-src lacks {wanted}: rebuild web for this host name")


def check_auth_required(t: Target) -> None:
    status, _, _ = t.request("GET", "/api/auth/me")
    expect(status == 401, f"status {status}")


def check_login_query(t: Target) -> None:
    """A login for an address that cannot exist: it reads the database and writes nothing."""
    body = json.dumps(
        {"email": f"smoke-{secrets.token_hex(8)}@example.com", "password": secrets.token_hex(16)}
    ).encode()
    headers = {"Content-Type": "application/json", "X-Requested-With": "smoke-test"}
    status, _, _ = t.request("POST", "/api/auth/login", headers, body)
    expect(status in (401, 429), f"status {status} (401 expected; 429 = rate limited)")


def check_registration(t: Target) -> None:
    status, _, body = t.request("GET", "/api/auth/config")
    expect(status == 200, f"status {status}")
    mode = json.loads(body).get("registration")
    expect(mode in ("invite", "closed"), f"registration is {mode!r}")


def check_no_admin(t: Target) -> None:
    for path in ("/admin", "/admin/keys"):
        status, _, _ = t.request("GET", path)
        expect(status == 404, f"{path} answered {status}")


def check_no_docs(t: Target) -> None:
    for path in ("/docs", "/openapi.json"):
        status, _, _ = t.request("GET", path)
        expect(status == 404, f"{path} answered {status}")


def check_websocket(t: Target) -> None:
    key = base64.b64encode(secrets.token_bytes(16)).decode()
    headers = {
        "Connection": "Upgrade",
        "Upgrade": "websocket",
        "Sec-WebSocket-Version": "13",
        "Sec-WebSocket-Key": key,
        "Origin": f"{'https' if t.secure else 'http'}://{t.netloc}",
    }
    status, found, _ = t.request("GET", "/sync", headers)
    expect(status == 101, f"status {status}")
    expect(found.get("sec-websocket-accept") == websocket_accept(key), "bad handshake reply")


def check_redirect(t: Target, port: int) -> None:
    status, headers, _ = t.request("GET", "/login", plain_port=port)
    location = headers.get("location", "")
    expect(status in (301, 308) and location.startswith("https://"), f"status {status}")


def check_closed(host: str, ports: list[int]) -> None:
    open_ports = []
    for port in ports:
        try:
            with socket.create_connection((host, port), timeout=4):
                open_ports.append(port)
        except OSError:
            pass  # refused or dropped: both are closed
    expect(not open_ports, f"reachable: {open_ports}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url", help="https://your.host.name")
    parser.add_argument("--expect-open-registration", action="store_true",
                        help="skip the check that sign-up needs an invitation")
    parser.add_argument("--allow-http", action="store_true", help="local tests only")
    parser.add_argument("--ca-file", help="trust this CA (a staging or local certificate)")
    parser.add_argument("--http-port", type=int, default=80)
    parser.add_argument("--closed-ports", default=INTERNAL_PORTS, help="must not be reachable")
    args = parser.parse_args(argv)
    target = Target(args.base_url, args.ca_file)
    if not target.host or not (target.secure or args.allow_http):
        parser.error("give an https:// address")
    ports = [int(p) for p in args.closed_ports.split(",") if p.strip()]

    checks = [
        ("api health", lambda: check_health(target)),
        ("login page", lambda: check_login_page(target)),
        ("HSTS", lambda: check_hsts(target)),
        ("CSP allows the sync WebSocket", lambda: check_csp(target)),
        ("signed-out requests are refused", lambda: check_auth_required(target)),
        ("login query", lambda: check_login_query(target)),
        ("API docs are not public", lambda: check_no_docs(target)),
        ("admin console is off", lambda: check_no_admin(target)),
        ("sync WebSocket upgrade", lambda: check_websocket(target)),
        ("internal ports closed", lambda: check_closed(target.host, ports)),
    ]
    if not args.expect_open_registration:
        checks.append(("registration is closed", lambda: check_registration(target)))
    if target.secure:
        checks.append(("HTTP redirects to HTTPS", lambda: check_redirect(target, args.http_port)))

    failures = 0
    for name, run in checks:
        try:
            run()
            print(f"ok   {name}")
        except (Failed, OSError, ValueError, http.client.HTTPException) as exc:
            failures += 1
            print(f"FAIL {name}: {exc}")
    print(f"{len(checks) - failures}/{len(checks)} checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
