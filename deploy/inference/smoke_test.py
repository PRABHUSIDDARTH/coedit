#!/usr/bin/env python3
"""Check a running inference proxy: token, size cap, paths, IP allow-list and rate limit.

Stdlib only. The token is read from a file and is never printed, nor is any reply text. It is
sent over plain HTTP, so --url must be this machine (a loopback address); proxy variables are
not used (http.client ignores them).
Run it on the proxy's own machine, with the proxy allowing 127.0.0.1 and not 127.0.0.2 (the
default allow.conf): the "denied address" check connects from 127.0.0.2. The rate-limit check
runs last and leaves this address limited for a while.

    python3 deploy/inference/smoke_test.py --token-file ~/.config/coedit-inference/token \
        --model docLM-v3-Q8_0
"""

from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

CHAT = "/v1/chat/completions"
#: llama-server routes that must not be reachable through the proxy, and the proxy's own
HIDDEN = ("/", "/props", "/slots", "/metrics", "/v1/models", "/tokenize", "/completion", "/_token")
TINY = {"messages": [{"role": "user", "content": "Say hi."}], "max_tokens": 1, "temperature": 0}
failures: list[str] = []


def is_loopback(url: str) -> bool:
    """A plain http URL whose host is this machine, with no user name in it."""
    parts = urlsplit(url)
    if parts.scheme != "http" or "@" in parts.netloc or parts.hostname is None:
        return False
    if parts.hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(parts.hostname).is_loopback
    except ValueError:
        return False


def send(
    base: str,
    method: str,
    path: str,
    *,
    auth: str | None = None,
    body: bytes | None = None,
    chunked: bool = False,
    source: str | None = None,
    timeout: float = 120,
) -> tuple[int, bytes]:
    """(status, body). Status 0: the connection failed or was cut."""
    parts = urlsplit(base)
    conn = http.client.HTTPConnection(
        parts.hostname,
        parts.port,
        timeout=timeout,
        source_address=(source, 0) if source else None,
    )
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if auth is not None:
        headers["Authorization"] = auth
    try:
        try:
            if chunked and body is not None:
                pieces = (body[i : i + 4096] for i in range(0, len(body), 4096))
                conn.request(method, path, body=pieces, headers=headers, encode_chunked=True)
            else:
                conn.request(method, path, body=body, headers=headers)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the server may answer and close before the whole body is sent
        response = conn.getresponse()
        return response.status, response.read()
    except (OSError, http.client.HTTPException):
        return 0, b""
    finally:
        conn.close()


def check(name: str, got: object, want: object) -> None:
    ok = got == want
    print(f"{'PASS' if ok else 'FAIL'}  {name}: got {got}, want {want}")
    if not ok:
        failures.append(name)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8011")
    ap.add_argument("--token-file", type=Path, required=True)
    ap.add_argument("--model", required=True, help="the model name a good reply must carry")
    ap.add_argument(
        "--pause",
        type=float,
        default=2.5,
        help="seconds between chat requests that must not be rate limited (30r/m refills in 2 s)",
    )
    ap.add_argument("--max-body", type=int, default=64 * 1024, help="the proxy's body cap, bytes")
    ap.add_argument("--flood", type=int, default=30, help="requests in the rate-limit check")
    args = ap.parse_args()
    if not is_loopback(args.url):  # before the token is read
        print("--url must be a plain http address of this machine (loopback).", file=sys.stderr)
        return 2
    token = args.token_file.expanduser().read_text().strip()
    good = f"Bearer {token}"
    tiny = json.dumps(TINY).encode()

    def chat(auth: str | None, body: bytes = tiny, **kw) -> tuple[int, bytes]:
        time.sleep(args.pause)
        return send(args.url, "POST", CHAT, auth=auth, body=body, **kw)

    status, data = send(args.url, "GET", "/health")
    check("health is reachable without a token", status, 200)
    check("health says only ok", data.strip(), b'{"status":"ok"}')

    check("no token is rejected", chat(None)[0], 401)
    check("wrong token is rejected", chat("Bearer " + "0" * len(token))[0], 401)
    check("token in another letter case is rejected", chat(f"Bearer {token.upper()}")[0], 401)
    check("token with extra text is rejected", chat(good + "x")[0], 401)
    check("token without its last character is rejected", chat(good[:-1])[0], 401)
    check("token under another scheme is rejected", chat(f"Basic {token}")[0], 401)

    status, data = chat(good)
    check("correct token is accepted", status, 200)
    try:
        model = json.loads(data)["model"]
    except (ValueError, KeyError, TypeError):
        model = None
    check("the reply carries the expected model name", model, args.model)

    big = json.dumps(TINY | {"padding": "x" * args.max_body}).encode()
    check("oversize body is refused (Content-Length)", chat(good, big)[0], 413)
    check("oversize body is refused (chunked)", chat(good, big, chunked=True)[0], 413)

    seen = {path: send(args.url, "GET", path, auth=good)[0] for path in HIDDEN}
    check("other llama-server routes are not reachable", seen, dict.fromkeys(HIDDEN, 404))
    check("POST to health is refused", send(args.url, "POST", "/health", body=b"{}")[0], 403)

    denied = "127.0.0.2"
    check(
        "an address outside the allow-list is refused on health",
        send(args.url, "GET", "/health", source=denied)[0],
        403,
    )
    check(
        "an address outside the allow-list is refused on chat, even with the token",
        send(args.url, "POST", CHAT, auth=good, body=tiny, source=denied)[0],
        403,
    )

    time.sleep(args.pause * 6)  # let the allowance refill
    started = time.monotonic()
    wrong = "Bearer " + "0" * len(token)
    codes = [send(args.url, "POST", CHAT, auth=wrong, body=tiny)[0] for _ in range(args.flood)]
    seconds = time.monotonic() - started
    counts = {str(c): codes.count(c) for c in sorted(set(codes))}
    print(f"      {args.flood} back-to-back wrong-token requests in {seconds:.2f} s: {counts}")
    check("the rate limit is hit", 429 in codes, True)
    check("only 401 and 429 come back", set(codes) <= {401, 429}, True)
    check(
        "the correct token is limited too",
        send(args.url, "POST", CHAT, auth=good, body=tiny)[0],
        429,
    )
    check("health stays open while chat is limited", send(args.url, "GET", "/health")[0], 200)

    print(f"{len(failures)} failed" if failures else "all checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
