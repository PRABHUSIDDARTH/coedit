"""nexus_admin.py against a stub NexusCloud on loopback. No real service, account or credential.

python3 -m unittest discover -s deploy/prod/tests -p 'test_*.py'
"""

import io
import json
import sys
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import nexus_admin  # noqa: E402

PASSWORD = "stub-password-0123456789"
SECRET = "stub-provider-secret-0123456789"
LOGIN_TOKEN = "stub-login-token"
NEW_KEY = "nct_stub_new_key"


class Stub(BaseHTTPRequestHandler):
    seen: list[tuple[str, str, str, dict | None]] = []
    connect_status = 201

    def _handle(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        Stub.seen.append((self.command, self.path, self.headers.get("authorization", ""), body))
        status, reply = 200, {}
        if self.path == "/api/v1/auth/login":
            reply = {"access_token": LOGIN_TOKEN}
        elif self.path == "/api/v1/auth/register":
            status, reply = 201, {"id": "user-1"}
        elif self.path == "/api/v1/auth/me":
            reply = {"id": "user-1", "plan": "free"}
        elif self.path == "/api/v1/api-keys":
            status, reply = (
                201,
                {"id": "key-1", "key": NEW_KEY, "expires_at": "2027-12-01T00:00:00Z"},
            )
        elif self.path == "/api/v1/connections":
            status, reply = Stub.connect_status, {"id": "conn-1"}
        elif self.path == "/api/v1/admin/backends":
            reply = {"guard_enabled": True, "backends": []}
        data = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_DELETE = _handle

    def log_message(self, *args: object) -> None:
        pass


class NexusAdmin(unittest.TestCase):
    def setUp(self) -> None:
        Stub.seen, Stub.connect_status = [], 201
        server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}"

    def run_command(self, command: str, *answers: str) -> str:
        replies = iter(answers)
        asked: list[str] = []

        def ask(prompt: str) -> str:
            asked.append(prompt)
            return next(replies)

        out = io.StringIO()
        with redirect_stdout(out):
            nexus_admin.main([command, "--base", self.base], ask=ask, ask_secret=ask)
        self.assertEqual(next(replies, None), None, f"unused answers; asked {asked}")
        return out.getvalue()

    def sent(self, path: str) -> list[tuple[str, str, dict | None]]:
        return [(method, auth, body) for method, p, auth, body in Stub.seen if p == path]

    def test_the_key_has_exactly_the_three_storage_scopes(self) -> None:
        out = self.run_command("key", "me@example.com", PASSWORD)
        [(method, auth, body)] = self.sent("/api/v1/api-keys")
        self.assertEqual((method, auth), ("POST", f"Bearer {LOGIN_TOKEN}"))
        self.assertEqual(body["scopes"], ["storage:read", "storage:write", "storage:delete"])
        self.assertEqual(body["expires_in_days"], 365)
        self.assertIn(NEW_KEY, out)  # shown once, for the operator to copy
        self.assertNotIn(PASSWORD, out)
        self.assertNotIn(LOGIN_TOKEN, out)

    def test_r2_and_b2_connections_send_what_nexuscloud_expects(self) -> None:
        out = self.run_command(
            "connect-r2", "me@example.com", PASSWORD, "my-bucket", "a" * 32, "key-id", SECRET
        )
        [(_, _, body)] = self.sent("/api/v1/connections")
        self.assertEqual((body["provider"], body["bucket_name"]), ("r2", "my-bucket"))
        self.assertEqual(
            body["credentials"],
            {
                "account_id": "a" * 32,
                "aws_access_key_id": "key-id",
                "aws_secret_access_key": SECRET,
            },
        )
        self.assertNotIn(SECRET, out)

        Stub.seen = []
        out = self.run_command(
            "connect-b2", "me@example.com", PASSWORD, "my-bucket", "us-west-004", "key-id", SECRET
        )
        [(_, _, body)] = self.sent("/api/v1/connections")
        self.assertEqual((body["provider"], body["region"]), ("b2", "us-west-004"))
        self.assertEqual(set(body["credentials"]), {"aws_access_key_id", "aws_secret_access_key"})
        self.assertNotIn(SECRET, out)

    def test_a_refusal_stops_with_the_status_and_no_secret(self) -> None:
        Stub.connect_status = 502
        with self.assertRaises(SystemExit) as caught:
            self.run_command(
                "connect-b2",
                "me@example.com",
                PASSWORD,
                "my-bucket",
                "us-west-004",
                "key-id",
                SECRET,
            )
        message = str(caught.exception)
        self.assertIn("502", message)
        for secret in (SECRET, PASSWORD, LOGIN_TOKEN):
            self.assertNotIn(secret, message)

    def test_the_guard_report_needs_a_login_and_is_printed(self) -> None:
        out = self.run_command("guard", "me@example.com", PASSWORD)
        self.assertIn('"guard_enabled": true', out)
        self.assertEqual(self.sent("/api/v1/admin/backends")[0][1], f"Bearer {LOGIN_TOKEN}")

    def test_register_and_whoami(self) -> None:
        self.run_command("register", "me@example.com", PASSWORD, "Ada", "Lovelace")
        [(_, _, body)] = self.sent("/api/v1/auth/register")
        self.assertEqual((body["email"], body["first_name"]), ("me@example.com", "Ada"))
        self.assertIn("user-1", self.run_command("whoami", "me@example.com", PASSWORD))


if __name__ == "__main__":
    unittest.main()
