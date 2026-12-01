"""A stand-in for an S3-compatible bucket, on loopback, for tests only. It checks each
request's signature and payload hash, and keeps objects in memory.

    python3 mock_s3.py PORT_FILE      # runs until killed; writes its port to PORT_FILE
"""

from __future__ import annotations

import hashlib
import sys
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import offsite  # noqa: E402

BUCKET, KEY_ID, SECRET, REGION = "test-bucket", "TESTKEYID", "test-s3-secret-SENTINEL-77", "auto"


class MockS3(ThreadingHTTPServer):
    def __init__(self, page_size: int = 1000) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.objects: dict[str, bytes] = {}
        self.log: list[tuple[str, str]] = []
        self.fail: dict[str, int] = {}  # method -> status to answer with
        self.page_size = page_size
        self.stuck_listing = False  # answer every page with the first one, "more to come"

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def start(self) -> MockS3:
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: MockS3

    def log_message(self, *args: object) -> None:
        pass

    def _reply(self, status: int, body: bytes = b"", length: int | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Length", str(len(body) if length is None else length))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status: int, code: str) -> None:
        # like a real service, the body can quote the request: a client must not print it
        auth = escape(self.headers.get("Authorization", ""))
        self._reply(
            status, f"<Error><Code>{code}</Code><Detail>{auth}</Detail></Error>".encode()
        )

    def _signed(self, body: bytes) -> bool:
        parts = urlsplit(self.path)
        payload = hashlib.sha256(body).hexdigest()
        if self.headers.get("x-amz-content-sha256") != payload:
            return False
        when = datetime.strptime(self.headers["x-amz-date"], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        wanted = offsite.sign(
            self.command, self.headers["Host"], unquote(parts.path),
            dict(parse_qsl(parts.query, keep_blank_values=True)), {}, payload, when,
            REGION, KEY_ID, SECRET,
        )["Authorization"]
        return wanted == self.headers.get("Authorization")

    def _handle(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        parts = urlsplit(self.path)
        path = unquote(parts.path)
        self.server.log.append((self.command, path))
        if not self._signed(body):
            return self._error(403, "SignatureDoesNotMatch")
        if self.command in self.server.fail:
            return self._error(self.server.fail[self.command], "InternalError")
        bucket, _, key = path.lstrip("/").partition("/")
        if bucket != BUCKET:
            return self._error(404, "NoSuchBucket")
        if not key:
            return self._list(dict(parse_qsl(parts.query)))
        if self.command == "PUT":
            self.server.objects[key] = body
            return self._reply(200)
        if self.command == "DELETE":
            self.server.objects.pop(key, None)
            return self._reply(204)
        if key not in self.server.objects:
            return self._error(404, "NoSuchKey")
        data = self.server.objects[key]
        return self._reply(200, data, len(data))

    def _list(self, query: dict[str, str]) -> None:
        keys = sorted(k for k in self.server.objects if k.startswith(query.get("prefix", "")))
        after = "" if self.server.stuck_listing else query.get("continuation-token", "")
        if self.server.stuck_listing and len(self.server.log) > 50:
            return self._error(400, "TestGaveUp")  # lets a looping client end the test
        keys = [k for k in keys if k > after]
        page, rest = keys[: self.server.page_size], keys[self.server.page_size :]
        items = "".join(
            f"<Contents><Key>{escape(k)}</Key><Size>{len(self.server.objects[k])}</Size></Contents>"
            for k in page
        )
        more = (
            f"<IsTruncated>true</IsTruncated>"
            f"<NextContinuationToken>{escape(page[-1])}</NextContinuationToken>"
            if rest else "<IsTruncated>false</IsTruncated>"
        )
        self._reply(
            200,
            f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">{items}{more}'
            f"</ListBucketResult>".encode(),
        )

    do_GET = do_PUT = do_DELETE = do_HEAD = _handle


if __name__ == "__main__":
    server = MockS3()
    Path(sys.argv[1]).write_text(str(server.server_port))
    server.serve_forever()
