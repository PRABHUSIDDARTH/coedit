#!/usr/bin/env python3
"""A throwaway mail server for the browser end-to-end run, standard library only.

SMTP on :2525 accepts every message and keeps it in memory (it advertises no STARTTLS, so the
API runs with SMTP_STARTTLS=0, which production refuses). HTTP on :2526 serves what it holds:
    GET /messages?to=<address>  ->  [{"to": ..., "subject": ..., "text": ...}, ...]  (oldest first)
Nothing is written to disk and nothing is ever delivered anywhere.
"""

import asyncio
import json
from email import message_from_bytes, policy
from email.message import EmailMessage
from urllib.parse import parse_qs, urlsplit

MESSAGES: list[dict[str, str]] = []


def _store(raw: bytes, recipients: list[str]) -> None:
    msg = message_from_bytes(raw, policy=policy.default)
    body = msg.get_body(preferencelist=("plain",)) if isinstance(msg, EmailMessage) else None
    text = body.get_content() if body is not None else ""
    for to in recipients:
        MESSAGES.append({"to": to.lower(), "subject": str(msg["Subject"] or ""), "text": text})


async def smtp(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    async def say(line: str) -> None:
        writer.write(line.encode() + b"\r\n")
        await writer.drain()

    recipients: list[str] = []
    try:
        await say("220 mailsink ready")
        while line := (await reader.readline()).decode(errors="replace").strip():
            cmd = line.upper()
            if cmd.startswith(("EHLO", "HELO")):
                await say("250 mailsink")
            elif cmd.startswith("MAIL FROM"):
                recipients = []
                await say("250 ok")
            elif cmd.startswith("RCPT TO"):
                recipients.append(line.split(":", 1)[1].strip().strip("<>"))
                await say("250 ok")
            elif cmd == "DATA":
                await say("354 end with <CRLF>.<CRLF>")
                chunks: list[bytes] = []
                while (part := await reader.readline()) not in (b".\r\n", b".\n", b""):
                    chunks.append(part[1:] if part.startswith(b"..") else part)
                _store(b"".join(chunks), recipients)
                await say("250 queued")
            elif cmd == "RSET":
                recipients = []
                await say("250 ok")
            elif cmd == "NOOP":
                await say("250 ok")
            elif cmd == "QUIT":
                await say("221 bye")
                break
            else:
                await say("502 not supported")
    finally:
        writer.close()


async def http(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        request = (await reader.readline()).decode(errors="replace").split()
        while (await reader.readline()).strip():
            pass  # skip the headers
        url = urlsplit(request[1]) if len(request) >= 2 else urlsplit("/")
        if url.path == "/messages":
            to = parse_qs(url.query).get("to", [""])[0].lower()
            payload = json.dumps([m for m in MESSAGES if not to or m["to"] == to]).encode()
            head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        else:
            payload, head = b"not found", b"HTTP/1.1 404 Not Found\r\n"
        writer.write(head + f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n".encode() + payload)
        await writer.drain()
    finally:
        writer.close()


async def main() -> None:
    servers = [await asyncio.start_server(smtp, "0.0.0.0", 2525), await asyncio.start_server(http, "0.0.0.0", 2526)]  # noqa: S104
    await asyncio.gather(*(s.serve_forever() for s in servers))


if __name__ == "__main__":
    asyncio.run(main())
