"""smoke_test.py against a stub of the public face of the deployment, on loopback.

    python3 -m unittest discover -s deploy/prod/tests -p 'test_*.py'
"""

import contextlib
import io
import socket
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import smoke_test  # noqa: E402

GOOD = {
    "health": (200, b'{"status":"ok"}'),
    "hsts": "max-age=31536000; includeSubDomains",
    "csp": "default-src 'self'; connect-src 'self' {ws}",
    "me": 401,
    "login_api": 401,
    "docs": 404,
    "upgrade": 101,
    "registration": b'{"registration":"invite"}',
    "admin": 404,
}


class Stub(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    state: dict = {}

    def log_message(self, *args: object) -> None:
        pass

    def reply(self, status: int, body: bytes = b"", headers: dict | None = None) -> None:
        self.send_response(status)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        s = self.state
        if self.path == "/api/health":
            self.reply(*s["health"])
        elif self.path == "/login":
            ws = f"ws://127.0.0.1:{self.server.server_port}"
            headers = {"Content-Security-Policy": s["csp"].format(ws=ws)}
            if s["hsts"]:
                headers["Strict-Transport-Security"] = s["hsts"]
            self.reply(200, b"<html></html>", headers)
        elif self.path == "/api/auth/config":
            self.reply(200, s["registration"])
        elif self.path == "/admin" or self.path.startswith("/admin/"):
            self.reply(s["admin"])
        elif self.path == "/api/auth/me":
            self.reply(s["me"])
        elif self.path in ("/docs", "/openapi.json"):
            self.reply(s["docs"])
        elif self.path == "/sync" and self.headers.get("Upgrade") == "websocket":
            if s["upgrade"] == 101:
                accept = smoke_test.websocket_accept(self.headers["Sec-WebSocket-Key"])
                self.reply(101, headers={"Upgrade": "websocket", "Connection": "Upgrade",
                                         "Sec-WebSocket-Accept": accept})
                self.close_connection = True
            else:
                self.reply(s["upgrade"])
        else:
            self.reply(404)

    def do_POST(self) -> None:  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        ok = self.path == "/api/auth/login" and self.headers.get("X-Requested-With")
        self.reply(self.state["login_api"] if ok else 403)


class SmokeTest(unittest.TestCase):
    def setUp(self) -> None:
        Stub.state = dict(GOOD)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        with socket.socket() as probe:  # a port with nothing on it
            probe.bind(("127.0.0.1", 0))
            self.free_port = probe.getsockname()[1]

    def run_smoke(self, *extra: str) -> tuple[int, str]:
        args = [f"http://127.0.0.1:{self.server.server_port}", "--allow-http",
                "--closed-ports", str(self.free_port), *extra]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = smoke_test.main(args)
        return code, out.getvalue()

    def assert_fails(self, check: str) -> None:
        code, out = self.run_smoke()
        self.assertEqual(code, 1, out)
        self.assertEqual([ln for ln in out.splitlines() if ln.startswith("FAIL")].__len__(), 1, out)
        self.assertIn(f"FAIL {check}", out)

    def test_a_good_deployment_passes(self) -> None:
        code, out = self.run_smoke()
        self.assertEqual(code, 0, out)
        self.assertNotIn("FAIL", out)

    def test_unhealthy_api(self) -> None:
        Stub.state["health"] = (502, b"bad gateway")
        self.assert_fails("api health")

    def test_missing_hsts(self) -> None:
        Stub.state["hsts"] = ""
        self.assert_fails("HSTS")

    def test_web_built_without_the_sync_address(self) -> None:
        Stub.state["csp"] = "default-src 'self'; connect-src 'self'"
        self.assert_fails("CSP allows the sync WebSocket")

    def test_broken_database_login(self) -> None:
        Stub.state["login_api"] = 500
        self.assert_fails("login query")

    def test_websocket_not_routed(self) -> None:
        Stub.state["upgrade"] = 404
        self.assert_fails("sync WebSocket upgrade")

    def test_api_docs_exposed(self) -> None:
        Stub.state["docs"] = 200
        self.assert_fails("API docs are not public")

    def test_registration_left_open(self) -> None:
        Stub.state["registration"] = b'{"registration":"open"}'
        self.assert_fails("registration is closed")

    def test_open_registration_can_be_expected(self) -> None:
        Stub.state["registration"] = b'{"registration":"open"}'
        code, out = self.run_smoke("--expect-open-registration")
        self.assertEqual(code, 0, out)

    def test_closed_without_codes_is_closed(self) -> None:
        Stub.state["registration"] = b'{"registration":"closed"}'
        self.assertEqual(self.run_smoke()[0], 0)

    def test_the_admin_preview_is_served(self) -> None:
        Stub.state["admin"] = 200
        self.assert_fails("admin console is off")

    def test_an_open_internal_port(self) -> None:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            code, out = self.run_smoke("--closed-ports", str(listener.getsockname()[1]))
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL internal ports closed", out)

    def test_plain_http_is_refused_without_the_flag(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            smoke_test.main(["http://127.0.0.1:1"])


if __name__ == "__main__":
    unittest.main()
