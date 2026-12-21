# Scale and production audit

Written 2026-12-19 from reading the code at `240d7e5`. Nothing here was load-tested: every number is
marked **[Certain]** (read in the code), **[Likely]** (strong inference) or **[Guessing]**. Most of the
capacity figures are **[Guessing]** until the load tests below are run.

## Where it stands

Coedit is a well-hardened **single-VM** product: one 2 vCPU / 12 GB machine (`deploy/prod/`), Caddy in
front, one API process, one sync process, one Postgres with `max_connections=60`, blobs on a local
volume, login rate limits in process memory. **[Certain]** It is built and tested as a beta for tens to
low hundreds of people, not for a million. A million *registered* users is not the hard number. The hard
numbers are concurrent editors and active documents.

## Capacity: what one VM holds today

Assume 1-3% of registered users online at once (**[Guessing]**; chat-like tools see more, office tools
less).

| Registered users | Concurrent editors | Verdict on today's stack |
|---|---|---|
| 1k | 10-30 | Fine **[Likely]** |
| 10k | 100-300 | Probably fine; sync write rate (G1) starts to show **[Guessing]** |
| 100k | 1k-3k | One sync process and 60 DB connections are the limit **[Guessing]** |
| 1M | 10k-30k | Needs the architecture below: sharded sync, a database that is not the VM, a job queue **[Likely]** |

A single Hocuspocus (Node) process commonly holds a few thousand idle sockets, but CPU on Yjs merging and
the persistence write path bound it earlier **[Guessing]**; measure it (test L2).

## Gap list, in priority order

**P0: blocks any scale-out**

| # | Gap | Evidence | Fix |
|---|---|---|---|
| G1 | **(Done on `claude/sync-update-log`: appended updates, snapshot on growth) Sync persisted the whole Yjs state on every flush.** `store()` upserts the full `bytea` into `doc_states` after 2 s of quiet (10 s max). A 200 KB document edited by 20 people writes 200 KB every 2-10 s, forever. Write volume grows with document size x active documents, not with edits. **[Certain]** | `sync/src/server.ts` `store` | Append-only `doc_updates` log plus periodic compaction (snapshot every N updates or M seconds); keep full-state write as the compaction step. Raise debounce under load. |
| G2 | **Sync cannot run on two nodes.** Documents live in the memory of one process. A second replica would give two divergent copies of the same file. **[Certain]** | no `extension-redis`, no routing | Either `@hocuspocus/extension-redis` (pub/sub fan-out, any node serves any doc) or consistent-hash routing of `file_id` to a node at the proxy. Routing is cheaper and keeps documents single-owner; Redis is simpler to add. |
| G3 | **(Done on `claude/council-worker`: leases, `python -m app.worker`, `COUNCIL_EXECUTION=worker`. Runs that carry a key typed into the request (custom seats, stage seat) still run in the API process: that key is never stored, so no other process can have it.) Council and survey runs were tasks inside the API process.** A restart failed every replica's runs and cancel only worked on the replica that started the run. **[Certain]** | `council/pipeline.py`, `app/worker.py` | Next: a sealed, short-lived job secret for custom-seat keys, if the owner wants those runs on workers too. |
| G4 | **(Code done on `claude/redis-rate-limit`, needs a Redis to run against) Login, sign-up, Fix and Ask rate limits are per process memory.** With N API replicas each enforces its own count, so the limit is N times weaker, and a restart resets it. The file says so itself. **[Certain]** | `backend/app/ratelimit.py` | Redis-backed sliding window behind the same interface; keep in-memory as the fallback for development. |
| G5 | **Blobs on a local volume; one machine's disk is the store.** Quota is 4 GiB total. **[Certain]** | `STORAGE_TOTAL_QUOTA_BYTES`, `services/storage.py` | Object storage (S3-compatible) backend; presigned upload/download so bytes skip the API. The `StorageBackend` interface already exists. |
| G6 | **Postgres is a container on the same VM, with 60 connections, no replica, no PITR.** Backups are a cron and offsite script. **[Certain]** | `docker-compose.prod.yml`, `backup.sh` | Managed Postgres with a standby and point-in-time recovery, behind pgbouncer (transaction mode; asyncpg needs `statement_cache_size=0`). |

**P1: needed before a public launch**

| # | Gap | Evidence | Fix |
|---|---|---|---|
| G7 | No metrics, tracing or error reporting. Only `/api/health` and container logs. **[Certain]** | grep: no prometheus, otel, sentry | **Done in this branch** (see `docs/OBSERVABILITY.md`): `/metrics` on API, worker and sync, OTLP tracing (off by default), JSON logs, example alert rules. Not done: error reporting, dashboards, DB spans. |
| G8 | Migrations run on every API start, so several replicas race. **[Certain]** | old `Dockerfile` CMD | **Done in this branch:** `RUN_MIGRATIONS=0` for replicas, migrate as its own job. |
| G9 | DB pool was SQLAlchemy defaults (5+10), not configurable. Liveness and readiness were one endpoint that hits the database. **[Certain]** | `backend/app/db.py` | **Done in this branch:** `DB_POOL_*` settings, `/api/health/live`. |
| G10 | API cannot use more than one worker safely: council tasks and the limiter are per process (G3, G4). **[Certain]** | above | Fix G3 and G4 first, then `uvicorn --workers` or more replicas. |
| G11 | `/workspaces/{id}/tree` returns every folder and file in one response. Large workspaces will be slow and heavy. **[Likely]** (not read to the last line) | `routers/workspaces.py` | **Done in this branch:** files are paged by id (`limit` default 2000, `next_after`); folders come with the first page; the web client follows the cursor. Not done: lazy loading by folder, which needs a frontend redesign, and folders are still returned whole. |
| G12 | CI builds and tests, but nothing deploys: images are built on the VM (`pull_policy: never`). No staging, no rollback, no blue/green. **[Certain]** | `ci.yml`, compose | Build and push images to a registry in CI; deploy by tag; run migrations as a job; keep the previous tag for rollback. |
| G13 | Sessions are 24 h JWTs with no revocation list. A stolen cookie lives a day. **[Certain]** (comment in `config.py`) | `session_ttl_hours` | **Done in this branch:** `users.session_version` (migration 0031), `POST /api/auth/logout-all` (also revokes phone sessions), "Sign out everywhere" in the account menu. Not done: there is no change-password endpoint yet, so nothing revokes on a password change; a plain logout still only clears the cookie. |
| G14 | Sync: Postgres pool of 5 per process; revalidation loop does one query per open connection every 30 s. At 10k sockets that is ~330 queries/s of pure overhead. **[Likely]** | `server.ts` `revalidate` | **Done in this branch:** one query per 5000 distinct (user, file) pairs instead of one per connection. At 10k sockets that is a few queries per round, not ~330 per second. Not done: push revocation from the API, so a removed member still stays connected for up to one interval (30 s). |
| G15 | No email: no verification, no password reset. Registration is closed by default. **[Likely]** | `REGISTRATION` modes | **Done in this branch:** SMTP mailer (`services/mail.py`), email verification (new accounts cannot create or share until verified), forgot/reset password (ends every session), and change of name, password and email (new address must confirm). Exercised end to end in a browser against a local mail sink (`make e2e`). **Not tested: delivery through a real provider** (SPF/DKIM/DMARC, spam folders, bounces); do that with the checklist in [DEPLOY.md](DEPLOY.md#email) before opening registration. Not done: no outbox retry (a mail lost to a crash is asked for again by the user), no bounce handling, no admin screen to verify or reset an account for someone. |

**P2: operations at scale**

CDN for static assets; Caddy replaced by a load balancer with WebSocket-aware health checks; autoscaling
policy for sync by connection count; per-tenant cost accounting for LLM calls; data-retention and
account-deletion flows (GDPR); a status page; a runbook per alert.

## Target architecture for the 1M-user goal

```
CDN -> load balancer -> web (stateless, N)       -> api (stateless, N) -> pgbouncer -> managed Postgres (+standby, PITR)
                     \-> sync (N, routed by file_id or Redis fan-out) -> pgbouncer -/
api -> Redis (rate limits, sessions cache, ws fan-out)     api -> object storage (presigned)
api -> job queue -> workers (council, survey, RAG indexing; the only place provider keys are decrypted)
```

## Load-test plan

Run against a staging copy, never the production VM. Tools: `k6` for HTTP, a small Node script using
`@hocuspocus/provider` (there is a `sync/scripts/peer.ts` to start from) for WebSockets.

| Test | What | Pass line (proposal) |
|---|---|---|
| L1 | API read mix: login, tree, open file, 500 to 5,000 virtual users, 10 min ramp | p95 < 300 ms, 0 5xx, pool wait p95 < 50 ms |
| L2 | Sync sockets: ramp to 2k, 5k, 10k connections, 1 per virtual user, spread over 500 documents, 1 edit/s per 10 users | p95 edit-to-peer < 500 ms, CPU < 70%, no 1009 or 4403 closes |
| L3 | Hot document: 50 editors on one file (the configured cap), typing | converges, p95 < 1 s |
| L4 | Persistence: 2,000 active documents of 50-500 KB for 30 min | DB write MB/s and WAL volume recorded; this quantifies G1 |
| L5 | Failure: kill a sync node, kill Postgres primary, restart API during a council run | clients reconnect in < 30 s, no lost acknowledged edits, runs resume |
| L6 | Council/survey: 20 concurrent 3k-persona runs with a fake provider | queue drains, API p95 unaffected, memory flat |
| L7 | Soak: L1+L2 at 50% for 12 h | no memory growth, no connection leak |

## Measured on 2026-12-21 (a laptop, not a VM)

**Read this first.** Everything below ran on one 8-core, 8 GB laptop (11th-gen i5) that was also running
a desktop, with the load generator **on the same machine** as the stack (it takes CPU from it). The stack
was the root compose file built from `main`, as a throwaway project (`coedit_e2e`), one API process,
one sync process, Postgres in a container, traffic through the Next proxy as in production. It is **not**
the 2 vCPU production VM, there was no Caddy, and the loader used one account. Treat the numbers as a
floor for what the code can do and a check on the shape of the curves, not a promise for a VM. Scripts:
`sync/scripts/load/`. Not run: L5 (failure), L6 (council/survey load), L7 (soak), anything above 4,000
sockets, any test with many accounts or logins (argon2 is CPU-heavy; sign-in is rate limited).

| Test | Result | Against the proposed pass line |
|---|---|---|
| L1 API reads (workspace list, tree, health; one session; 0.5 s think time) | Fine up to about **240 req/s** (50 users: tree p95 87 ms). At 100 users, 321 req/s, tree p95 412 ms. At 200 users, 314 req/s, p95 about 1.7 s, 0 errors. Directly on the API (no Next proxy) the knee is later: 392 req/s at 100 users, tree p95 233 ms | **Fails** at 200 users (p95 < 300 ms); the ceiling is about 250-300 req/s through the proxy |
| L2 sync sockets | 2,000 sockets on 200 documents, 1 edit/s per document: 2,000/2,000 synced, connect p95 35 ms, edit-to-peer p95 4 ms (126k deliveries). 4,000 on 400 documents: all synced, connect p95 42 ms, edit-to-peer p95 22 ms, p99 86 ms. No closes. Sync process at most 40% of one core and 154 MB | **Passes** to 4,000. 5,000 and 10,000 were not tried (the loader was the limit, not the server) |
| L3 hot document | 50 editors on one file, 2 edits/s: all synced, edit-to-peer p95 4 ms | **Passes** |
| L4 persistence | 40 documents of 100 KB, 18 edits/s in total, 132 s: **5.3 MB of WAL** (about 2.2 KB per edit), 1,536 appended update rows and 40 snapshot writes of `doc_states` | See below |

What this says:

- **The first limit is the API's CPU, not sync.** At 100% of one core the API process, and the Next proxy
  next to it (about 90% of a core), serve roughly 300 requests a second. A single request costs about
  2.5-3 ms of API CPU. Even `/api/health` waits in the queue at that point (p95 1.7 s), so everything
  slows together. More API replicas would help only after audit gaps G3 and G4 are in use (job queue and
  shared rate limits are written; they need Redis and the worker process).
- **If a browsing user makes 0.2-0.5 requests a second on average [Guessing]**, one API process behind one
  Next proxy carries about 500-1,500 active users before p95 passes 300 ms; with the real mix (logins,
  writes, uploads, Ask, Fix) it will be fewer. The mix here is read-only.
- **G1 is much better but not gone.** The earlier measurement (before the update log) was about 18 KB of
  WAL per edit; it is now about 2.2 KB per edit, and most of what remains is the periodic snapshot of a
  large document, not the typing. At 2.2 KB per edit, 100 edits a second across the product would be
  about 19 GB of WAL a day; plan the disk and backups for that, and measure with real documents.
- **Sync is not the bottleneck at this scale.** 4,000 sockets used 40% of one core and 154 MB. The
  edit-to-peer p99 rose from 18 ms (2,000 sockets) to 86 ms (4,000), so the curve is bending, and a single
  Node process is still one core with no failover (G2).

The capacity table above should be read with this in mind: the "1k / 10k registered" rows are plausible on
one VM for sync; the API process, on the measured 300 requests a second, is what to watch first.

## What was started

On branch `claude/project-thread-7yp9tn`: configurable DB pool (G9), liveness endpoint (G9),
migrations switch for replicas (G8). Next in order: G4 (Redis limiter), G2 (sync fan-out), G1 (update
log), G3 (job queue). G5, G6 and G12 need infrastructure decisions from the owner first.
