"""deploy/inference/smoke_test.py sends the proxy's token: only to this machine, and no
proxy variable may route it elsewhere."""

import http.server
import importlib.util
import threading
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[2] / "deploy" / "inference" / "smoke_test.py"
_SPEC = importlib.util.spec_from_file_location("inference_smoke", _PATH)
inference = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(inference)
TOKEN = "placeholder-token-value"


def run(monkeypatch, tmp_path, url: str):
    token_file = tmp_path / "token"
    token_file.write_text(TOKEN)
    monkeypatch.setattr(
        "sys.argv",
        ["smoke_test.py", "--url", url, "--token-file", str(token_file), "--model", "m"],
    )
    return inference.main()


@pytest.mark.parametrize(
    "url",
    [
        "http://elsewhere.invalid:8011",
        "http://10.0.0.5:8011",
        "http://127.0.0.1.elsewhere.invalid",
        "http://localhost@elsewhere.invalid",
        "https://127.0.0.1:8011",
        "127.0.0.1:8011",
        "http://0.0.0.0:8011",
    ],
)
def test_a_url_that_is_not_this_machine_is_refused_before_anything_is_sent(
    monkeypatch, tmp_path, capsys, url: str
) -> None:
    sent = []
    monkeypatch.setattr(inference, "send", lambda *a, **k: sent.append(a) or (0, b""))
    assert run(monkeypatch, tmp_path, url) == 2
    out, err = capsys.readouterr()
    assert not sent and TOKEN not in out + err


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8011", "http://localhost:8011", "http://[::1]:8011"]
)
def test_loopback_urls_are_accepted(url: str) -> None:
    assert inference.is_loopback(url)


def test_proxy_variables_do_not_reroute_the_request(monkeypatch) -> None:
    hits: dict[str, int] = {"server": 0, "proxy": 0}

    def serve(label: str) -> http.server.ThreadingHTTPServer:
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_GET(self) -> None:
                hits[label] += 1
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    server, proxy = serve("server"), serve("proxy")
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.server_port}")
    status, _ = inference.send(
        f"http://127.0.0.1:{server.server_port}", "GET", "/health", auth=f"Bearer {TOKEN}"
    )
    server.shutdown()
    proxy.shutdown()
    assert status == 200 and hits == {"server": 1, "proxy": 0}
