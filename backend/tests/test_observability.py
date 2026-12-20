import json
import logging

import pytest
from httpx import ASGITransport, AsyncClient

from app import observability
from app.main import app


async def _get(path: str, **kw):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        return await c.get(path, **kw)


def _sample(text: str, prefix: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.startswith(prefix)]


async def test_metrics_label_the_route_template_not_the_raw_path():
    await _get("/api/files/00000000-0000-0000-0000-00000000dead/scene")
    body = (await _get("/metrics")).text
    lines = _sample(body, "coedit_http_requests_total")
    assert any('route="/api/files/{file_id}/scene"' in ln for ln in lines), lines
    assert "dead" not in body  # an id never becomes a label value


async def test_unknown_paths_share_one_label():
    await _get("/api/no-such-thing-1")
    await _get("/api/no-such-thing-2")
    body = (await _get("/metrics")).text
    assert "no-such-thing" not in body
    assert any('route="unmatched"' in ln for ln in _sample(body, "coedit_http_requests_total"))


async def test_pool_and_run_gauges_are_exposed():
    body = (await _get("/metrics")).text
    for name in (
        "coedit_db_pool_checked_out",
        "coedit_db_pool_size",
        "coedit_council_runs_active",
        "coedit_http_requests_in_flight",
    ):
        assert name in body


async def test_metrics_do_not_count_themselves():
    await _get("/metrics")
    assert not any('route="/metrics"' in ln for ln in (await _get("/metrics")).text.splitlines())


async def test_token_protects_metrics(monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("METRICS_TOKEN", "s3cret-token-value")
    get_settings.cache_clear()
    try:
        assert (await _get("/metrics")).status_code == 401
        assert (
            await _get("/metrics", headers={"Authorization": "Bearer wrong"})
        ).status_code == 401
        ok = await _get("/metrics", headers={"Authorization": "Bearer s3cret-token-value"})
        assert ok.status_code == 200
    finally:
        monkeypatch.delenv("METRICS_TOKEN")
        get_settings.cache_clear()


async def test_metrics_is_not_under_the_proxied_api_prefix():
    # the web app forwards only /api/*; /api/metrics must not be a second way in
    assert (await _get("/api/metrics")).status_code == 404


def test_json_logs_are_one_object_and_scrub_nothing_extra():
    rec = logging.LogRecord("x", logging.ERROR, __file__, 1, "hello %s", ("w",), None)
    out = json.loads(observability.JsonFormatter().format(rec))
    assert out["msg"] == "hello w" and out["level"] == "ERROR" and out["ts"].endswith("Z")


def test_json_logs_keep_only_the_exception_type():
    try:
        raise ValueError("sk-abcdefghijklmnop")
    except ValueError:
        import sys

        rec = logging.LogRecord("x", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    line = observability.JsonFormatter().format(rec)
    assert "sk-abcdef" not in line and json.loads(line)["exc_type"] == "ValueError"


def test_tracing_is_off_without_an_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert observability.setup_tracing("t") is False


@pytest.mark.parametrize("status", ["done", "failed"])
def test_finished_runs_are_counted(status):
    before = observability.COUNCIL_RUNS_FINISHED.labels(status)._value.get()
    observability.COUNCIL_RUNS_FINISHED.labels(status).inc()
    assert observability.COUNCIL_RUNS_FINISHED.labels(status)._value.get() == before + 1


async def test_a_span_has_the_route_and_status_and_never_the_url(monkeypatch):
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", lambda *_a, **_k: provider.get_tracer("t"))
    monkeypatch.setattr(observability, "_tracing_on", True)
    parent = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
    await _get(
        "/api/files/00000000-0000-0000-0000-00000000dead/scene?token=SECRETTOKEN",
        headers={"traceparent": parent, "Authorization": "Bearer hunter2"},
    )
    (span,) = exporter.get_finished_spans()
    assert span.name == "GET /api/files/{file_id}/scene"
    assert dict(span.attributes) == {
        "http.request.method": "GET",
        "http.route": "/api/files/{file_id}/scene",
        "http.response.status_code": span.attributes["http.response.status_code"],
    }
    assert format(span.context.trace_id, "032x") == "0af7651916cd43dd8448eb211c80319c"
    assert "SECRETTOKEN" not in repr(span.to_json()) and "hunter2" not in repr(span.to_json())


def test_importing_the_council_pipeline_first_does_not_hit_a_circular_import() -> None:
    """Registering the runs collector used to call collect() at import time, which read
    pipeline._tasks while pipeline was still importing observability. It only broke when
    pipeline was the first app module imported, so the shared pytest process hid it."""
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, "-c", "import app.council.pipeline"],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr[-800:]
