"""eval_runner must not hand the API key to anyone but the server it was pointed at: no redirect
is followed, proxy settings are ignored, and plain HTTP goes to this machine only. Model-free and
offline: every server here is a stub on a loopback address."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import eval_runner

KEY_ENV = "EVAL_RUNNER_TEST_KEY"
KEY = "not-a-real-key-sentinel"
MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
REPLY = json.dumps({"choices": [{"message": {"content": "answered"}}]}).encode()
PROXY_VARIABLES = ("http_proxy", "https_proxy", "all_proxy", "no_proxy")


class Recorder(ThreadingHTTPServer):
    """Answers every request, and remembers what each one carried. With `redirect` set, it
    answers (status, Location) instead."""

    daemon_threads = True

    def __init__(self, host: str = "127.0.0.1") -> None:
        super().__init__((host, 0), _Handler)
        self.seen: list[tuple[str, str, str | None]] = []  # (method, path, Authorization)
        self.redirect: tuple[int, str] | None = None
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def base_url(self) -> str:
        return f"http://{self.server_address[0]}:{self.server_address[1]}/v1"

    def stop(self) -> None:
        self.shutdown()
        self.server_close()


class _Handler(BaseHTTPRequestHandler):
    server: Recorder

    def _answer(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.seen.append((self.command, self.path, self.headers.get("Authorization")))
        if self.server.redirect:
            status, location = self.server.redirect
            self.send_response(status)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(REPLY)))
        self.end_headers()
        self.wfile.write(REPLY)

    # a followed 301/302/303 arrives as GET; a proxied HTTPS request arrives as CONNECT
    do_GET = do_POST = do_CONNECT = _answer

    def log_message(self, *_args: object) -> None:
        pass


class Case(unittest.TestCase):
    def setUp(self) -> None:
        patch = mock.patch.dict(os.environ, {KEY_ENV: KEY})
        patch.start()
        self.addCleanup(patch.stop)
        # the proxy settings of the machine running the tests must not decide the outcome
        for name in PROXY_VARIABLES:
            os.environ.pop(name, None)
            os.environ.pop(name.upper(), None)
        # urlopen() keeps one opener, built from the proxy settings of its first call
        cached = mock.patch.object(urllib.request, "_opener", None)
        cached.start()
        self.addCleanup(cached.stop)

    def server(self, host: str = "127.0.0.1") -> Recorder:
        try:
            made = Recorder(host)
        except OSError:
            self.skipTest(f"cannot listen on {host}")
        self.addCleanup(made.stop)
        return made

    def ask(self, base_url: str) -> tuple[str, str | None]:
        return eval_runner.Endpoint(base_url, "m", KEY_ENV, 5).chat(MESSAGES, 8)


class Redirects(Case):
    def test_the_key_does_not_follow_a_redirect_to_another_host(self) -> None:
        for status in (301, 302, 303):  # the ones urllib follows for a POST
            with self.subTest(status=status):
                endpoint, elsewhere = self.server(), self.server("127.0.0.2")
                endpoint.redirect = (status, elsewhere.base_url + "/chat/completions")
                reply, error = self.ask(endpoint.base_url)
                self.assertEqual(elsewhere.seen, [], "the other host was contacted")
                self.assertEqual((reply, error), ("", f"http_{status}"))
                self.assertEqual([s[2] for s in endpoint.seen], [f"Bearer {KEY}"])

    def test_no_redirect_is_followed_even_to_the_same_server(self) -> None:
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                endpoint = self.server()
                endpoint.redirect = (status, "/elsewhere")
                self.assertEqual(self.ask(endpoint.base_url), ("", f"http_{status}"))
                self.assertEqual([s[1] for s in endpoint.seen], ["/v1/chat/completions"])


class Proxies(Case):
    def set_proxy(self, url: str, *names: str) -> None:
        for name in names:
            os.environ[name] = url
            os.environ[name.upper()] = url

    def test_the_key_does_not_go_to_an_http_proxy(self) -> None:
        endpoint, proxy = self.server(), self.server()
        self.set_proxy(f"http://127.0.0.1:{proxy.server_address[1]}", "http_proxy", "all_proxy")
        result = self.ask(endpoint.base_url)
        self.assertEqual(proxy.seen, [], "the proxy received the request")
        self.assertEqual(result, ("answered", None))
        self.assertEqual([s[2] for s in endpoint.seen], [f"Bearer {KEY}"])

    def test_an_https_request_does_not_go_through_a_proxy_either(self) -> None:
        proxy = self.server()
        self.set_proxy(f"http://127.0.0.1:{proxy.server_address[1]}", "https_proxy")
        closed = self.server()
        port = closed.server_address[1]
        closed.stop()
        _, error = self.ask(f"https://127.0.0.1:{port}/v1")
        self.assertEqual(proxy.seen, [], "the proxy was asked to connect")
        self.assertEqual(error, "unreachable")


class Addresses(Case):
    ALLOWED = (
        "https://api.example.com/v1",
        "HTTPS://api.example.com:8443/v1",
        "http://localhost:11434/v1",
        "http://LOCALHOST/v1",
        "http://127.0.0.1:8009/v1",
        "http://127.200.0.9/v1",
        "http://[::1]:8009/v1",
    )
    REFUSED = (
        "http://api.example.com/v1",
        "http://192.168.1.20:11434/v1",
        "http://10.0.0.5/v1",
        "http://0.0.0.0:8009/v1",
        "http://host.docker.internal:8009/v1",
        "http://localhost.example.com/v1",
        "http://127.0.0.1.example.com/v1",
        "http://127.0.0.1@example.com/v1",
        "http://user:password@127.0.0.1/v1",
        "https://user:password@api.example.com/v1",
        "http://example.com\\@127.0.0.1/v1",
        "http://[2001:db8::1]/v1",
        "ftp://127.0.0.1/v1",
        "file:///etc/hostname",
        "127.0.0.1:8009/v1",
        "http:///v1",
        "http://[::1/v1",
        "http://127.0.0.1:port/v1",
        "",
    )

    def test_https_anywhere_and_plain_http_to_this_machine(self) -> None:
        for url in self.ALLOWED:
            with self.subTest(url=url):
                eval_runner.Endpoint(url, "m", KEY_ENV, 5)

    def test_everything_else_is_refused_without_repeating_the_address(self) -> None:
        for url in self.REFUSED:
            with self.subTest(url=url):
                with self.assertRaises(eval_runner.EndpointError) as raised:
                    eval_runner.Endpoint(url, "m", KEY_ENV, 5)
                message = str(raised.exception)
                self.assertIn("HTTPS", message)
                for part in (KEY, "password", "example.com"):
                    self.assertNotIn(part, message)

    def test_the_rule_holds_without_a_key(self) -> None:
        with self.assertRaises(eval_runner.EndpointError):
            eval_runner.Endpoint("http://api.example.com/v1", "m", None, 5)

    def test_the_command_exits_2_before_writing_anything(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            data, out = Path(directory, "one.jsonl"), Path(directory, "out")
            data.write_text("", encoding="utf-8")
            argv = [
                "eval_runner.py",
                "--data",
                str(data),
                "--base-url",
                "http://api.example.com/v1",
                "--model",
                "m",
                "--label",
                "t",
                "--api-key-env",
                KEY_ENV,
                "--out-dir",
                str(out),
            ]
            printed = io.StringIO()
            with (
                mock.patch.object(sys, "argv", argv),
                contextlib.redirect_stdout(printed),
                contextlib.redirect_stderr(printed),
            ):
                code = eval_runner.main()
            self.assertEqual(code, 2, printed.getvalue())
            self.assertFalse(out.exists())
            self.assertIn("HTTPS", printed.getvalue())
            self.assertNotIn(KEY, printed.getvalue())


if __name__ == "__main__":
    unittest.main()
