# Observability

Vendor-neutral: Prometheus metrics, OpenTelemetry traces over OTLP, JSON logs. No SaaS agent is
required, and nothing here sends data anywhere unless you point it at a collector.

## Metrics

| Service | Where | Auth |
| --- | --- | --- |
| API | `GET /metrics` on port 8000 | `METRICS_TOKEN` (bearer), optional |
| Council worker | `:9101/metrics` (`WORKER_METRICS_PORT`) | none; keep it on the internal network |
| Sync | `:9102/metrics` (`METRICS_PORT`, `METRICS_TOKEN`) | bearer, optional |

None of these is reachable from the internet through the shipped Caddy file: the web app forwards
only `/api/*`, Caddy forwards only `/sync`, and the compose file publishes no metrics port. Put
Prometheus on the same Docker network, or on the private network of your cloud, to scrape them.
`deploy/prod/observability/` has an example scrape config and alert rules (thresholds are
starting points; tune them after the load tests in `SCALE_AUDIT.md`).

Labels are bounded on purpose. HTTP metrics use the route template (`/api/files/{file_id}`), and
every unknown path is `unmatched`, so ids and share-link tokens never become label values.

Main series:

- API: `coedit_http_requests_total{method,route,status}`, `coedit_http_request_duration_seconds`,
  `coedit_http_requests_in_flight`, `coedit_db_pool_{size,checked_out,overflow}`,
  `coedit_council_runs_active`, `coedit_council_runs_finished_total{status}`,
  `coedit_ratelimit_redis_errors_total`.
- Worker: `coedit_worker_claims_total`, plus the run series above.
- Sync: `coedit_sync_connections`, `coedit_sync_documents`, `coedit_sync_db_pool_{total,idle,waiting}`,
  `coedit_sync_flush_duration_seconds{outcome}`, `coedit_sync_compactions_total`,
  `coedit_sync_auth_failures_total`, `coedit_sync_revalidation_closes_total`, and Node process metrics.

The request duration is the time to the response head, so a streamed download is not counted
as slow.

## Tracing

Off unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set (and `OTEL_EXPORTER_OTLP_HEADERS` if your
collector wants a token). `OTEL_SERVICE_NAME`, `OTEL_TRACES_SAMPLER` and the other standard
`OTEL_*` variables are honoured. Each API request is one server span with three attributes:
method, route template and status code. The URL, query string, headers and body are never put on
a span, and an incoming `traceparent` is continued.

Not traced, by design or for now: database queries (the SQLAlchemy instrumentor does not yet
support SQLAlchemy 2.1, which this project uses), calls to model providers (their URLs can hold
keys), and the sync server. Metrics cover the database pool and the sync flush path instead.

## Logs

`LOG_FORMAT=json` writes one JSON object per line (`ts`, `level`, `logger`, `msg`, and `trace_id`
when a span is active). Exceptions are logged by type only. The key-shaped-text scrubber in
`logging_redact.py` still runs before any handler.

## Not done

- Error reporting (Sentry-style grouping and alerting): it needs a vendor or a self-hosted
  service; alerts on the 5xx rate stand in for it.
- Sync tracing and per-document metrics (a document id as a label would be unbounded).
- Dashboards: the series above are enough to build them; none are shipped.
