"""Metrics (Prometheus), tracing (OpenTelemetry) and JSON logs. All vendor-neutral.

- `/metrics` on the API is outside `/api`, which is the only prefix the web app forwards, so
  it is reachable on the internal network only. METRICS_TOKEN adds a bearer check on top.
- Labels are bounded: HTTP metrics use the route template (`/api/files/{file_id}`), never the
  raw path, so ids and share-link tokens never become label values.
- Tracing is off unless OTEL_EXPORTER_OTLP_ENDPOINT is set. A span carries the method, the route
  template and the status code, and nothing else (no URL, query, header or body).
- Nothing here logs or labels a header, a body or a key.
"""

import contextlib
import hmac
import json
import logging
import os
import time
from typing import Any

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

REGISTRY = CollectorRegistry(auto_describe=True)

HTTP_REQUESTS = Counter(
    "coedit_http_requests_total",
    "HTTP requests by method, route template and status class.",
    ["method", "route", "status"],
    registry=REGISTRY,
)
HTTP_SECONDS = Histogram(
    "coedit_http_request_duration_seconds",
    "Time to produce the response head, by method and route template.",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
    registry=REGISTRY,
)
HTTP_INFLIGHT = Gauge(
    "coedit_http_requests_in_flight", "Requests being handled now.", registry=REGISTRY
)
RATELIMIT_FALLBACKS = Counter(
    "coedit_ratelimit_redis_errors_total",
    "Rate-limit checks that fell back to per-process counts because Redis failed.",
    registry=REGISTRY,
)
COUNCIL_RUNS_FINISHED = Counter(
    "coedit_council_runs_finished_total",
    "Council runs that reached a final status in this process.",
    ["status"],
    registry=REGISTRY,
)
WORKER_CLAIMS = Counter(
    "coedit_worker_claims_total", "Council runs claimed by this worker.", registry=REGISTRY
)

_UNMATCHED = "unmatched"


class _PoolCollector:
    """Reads the SQLAlchemy pool at scrape time, so it costs nothing between scrapes."""

    def describe(self):  # type: ignore[no-untyped-def]
        # Without this, REGISTRY.register() calls collect() at import time to learn the names.
        return []

    def collect(self):  # type: ignore[no-untyped-def]
        from app.db import engine  # late: importing db builds the engine

        pool: Any = engine.pool
        try:
            values = {
                "size": pool.size(),
                "checked_out": pool.checkedout(),
                "overflow": max(pool.overflow(), 0),
            }
        except AttributeError:  # a pool class without these counters
            return
        for name, help_ in (
            ("size", "Connections the pool keeps open."),
            ("checked_out", "Connections in use now."),
            ("overflow", "Connections open beyond the pool size."),
        ):
            g = GaugeMetricFamily(f"coedit_db_pool_{name}", help_)
            g.add_metric([], values[name])
            yield g


class _RunsCollector:
    def describe(self):  # type: ignore[no-untyped-def]
        # collect() imports the pipeline, which imports this module: do not run it on register.
        return []

    def collect(self):  # type: ignore[no-untyped-def]
        from app.council import pipeline

        g = GaugeMetricFamily(
            "coedit_council_runs_active", "Council runs executing in this process."
        )
        g.add_metric([], sum(1 for t in pipeline._tasks.values() if not t.done()))
        yield g


REGISTRY.register(_PoolCollector())
REGISTRY.register(_RunsCollector())


def _route_of(scope: Scope) -> str:
    route = scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else _UNMATCHED


class MetricsMiddleware:
    """Pure ASGI, so streaming responses and WebSockets are not wrapped or buffered.

    Also the tracing point: one SERVER span per request, written by hand rather than by an
    auto-instrumentor, so the only attributes on it are the ones set here (method, route
    template, status). The raw URL, query string and headers never reach a span. Incoming
    `traceparent` headers are honoured. With tracing off, the tracer is a no-op."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in _UNTRACKED:
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500
        recorded = False
        span, token = _start_span(scope)

        async def tracked_send(message: Message) -> None:
            nonlocal status, recorded
            if message["type"] == "http.response.start":
                status = message["status"]
                if not recorded:
                    recorded = True
                    HTTP_SECONDS.labels(scope["method"], _route_of(scope)).observe(
                        time.perf_counter() - started
                    )
            await send(message)

        HTTP_INFLIGHT.inc()
        try:
            await self.app(scope, receive, tracked_send)
        finally:
            HTTP_INFLIGHT.dec()
            route = _route_of(scope)
            HTTP_REQUESTS.labels(scope["method"], route, f"{status // 100}xx").inc()
            _end_span(span, token, scope["method"], route, status)


_UNTRACKED = frozenset({"/metrics", "/api/health", "/api/health/live"})


def _start_span(scope: Scope) -> tuple[Any, Any]:
    if not _tracing_on:
        return None, None
    with contextlib.suppress(Exception):  # telemetry must never break a request
        from opentelemetry import context, trace
        from opentelemetry.propagate import extract

        carrier = {
            k.decode("latin-1"): v.decode("latin-1")
            for k, v in scope["headers"]
            if k in (b"traceparent", b"tracestate")
        }
        parent = extract(carrier)
        span = trace.get_tracer("coedit").start_span(
            f"{scope['method']} request",
            context=parent,
            kind=trace.SpanKind.SERVER,
        )
        token = context.attach(trace.set_span_in_context(span))
        return span, token
    return None, None


def _end_span(span: Any, token: Any, method: str, route: str, status: int) -> None:
    if span is None:
        return
    with contextlib.suppress(Exception):
        from opentelemetry import context, trace

        span.update_name(f"{method} {route}")
        span.set_attribute("http.request.method", method)
        span.set_attribute("http.route", route)
        span.set_attribute("http.response.status_code", status)
        if status >= 500:
            span.set_status(trace.StatusCode.ERROR)
        span.end()
        context.detach(token)


def metrics_response(request: Request, token: str) -> Response:
    if token:
        header = request.headers.get("authorization", "")
        if not hmac.compare_digest(header.encode(), f"Bearer {token}".encode()):
            return Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)


# ---- tracing ---------------------------------------------------------------------------------

_tracing_on = False


def setup_tracing(service: str) -> bool:
    """Export spans over OTLP/HTTP when OTEL_EXPORTER_OTLP_ENDPOINT is set; else do nothing.
    Endpoint, headers, sampler and resource attributes come from the standard OTEL_* variables.
    Database and outbound-HTTP spans are not produced: the SQLAlchemy instrumentor does not yet
    support SQLAlchemy 2.1, and an outbound-HTTP span would carry provider URLs."""
    global _tracing_on
    if _tracing_on or not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return _tracing_on
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create({"service.name": os.environ.get("OTEL_SERVICE_NAME", service)})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    _tracing_on = True
    return True


# ---- logs ------------------------------------------------------------------------------------


class JsonFormatter(logging.Formatter):
    """One JSON object per line, with the trace id when a span is active. Key scrubbing happens
    earlier, in logging_redact's record factory."""

    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0] is not None:
            out["exc_type"] = record.exc_info[
                0
            ].__name__  # never the message or frames: they can hold secrets
        with contextlib.suppress(Exception):
            from opentelemetry import trace

            ctx = trace.get_current_span().get_span_context()
            if ctx.is_valid:
                out["trace_id"] = format(ctx.trace_id, "032x")
        return json.dumps(out, ensure_ascii=False)


def setup_logging() -> None:
    if os.environ.get("LOG_FORMAT", "").lower() != "json":
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers[:] = []
        lg.propagate = True
