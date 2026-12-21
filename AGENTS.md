# AGENTS.md — coedit

A vertical slice of a collaborative workspace, not the full vision: keep changes small and keep the tree green.

## Stack
| Part | Choice |
|---|---|
| API | Python 3.12, FastAPI, SQLAlchemy 2 (async) + asyncpg, Alembic, Pydantic v2, argon2-cffi, PyJWT, cryptography (AES-GCM), httpx |
| Sync | Node 22 sidecar: `@hocuspocus/server` + `@hocuspocus/extension-database` + `pg` (TypeScript) |
| Web | Next.js 16 (App Router) + React 19 + TypeScript, Tailwind v4, shadcn/ui, next-themes, TanStack Query, Zustand, TipTap v3 (MIT extensions only), `@hocuspocus/provider`, `yjs`, HyperFormula, Excalidraw (canvas), pnpm |
| DB | Postgres 16 |
| Blobs | `StorageBackend` (`services/storage.py`): local volume `/data/blobs` by default (content-addressed by sha256), optional NexusCloud (`STORAGE_BACKEND=nexuscloud`; tested with stubs and a local stack, not a deployment: `docs/NEXUSCLOUD_CONTRACT.md`) |
| LLMs | `anthropic`, `openai`, `google-genai` SDKs behind one adapter interface |
| Run | `docker compose` (db, api, sync, web) |
| Licence | **GPL-3.0-or-later** for the whole repo (forced by HyperFormula) |

## Commands
```
make env                          # first time: .env with random secrets (refuses if .env exists)
docker compose up --build         # everything: web :5173, api/sync/db on 127.0.0.1 :8000/:1234/:5433
make dev                          # db in docker; api/sync/web run locally with reload
make test                         # backend pytest + sync tests + frontend vitest
make lint                         # ruff check + ruff format --check + eslint + tsc --noEmit
make e2e                         # Playwright against a throwaway `coedit_e2e` compose project (own ports, secrets, volume); never touches `coedit`
make licences                     # fails on non-allowlisted prod JS licences or any @tiptap-pro/* package
make audit                        # known-vulnerability scan of prod deps (needs network; run it before a release and when lockfiles change). Transitive fixes: frontend/pnpm-workspace.yaml `overrides`
make migrate                      # alembic upgrade head
make seed SEED_PASSWORD=...       # demo users/workspace/doc/sheet on the running stack (idempotent)
```
Per package: `cd backend && uv run pytest -q` · `cd sync && npm test` · `cd frontend && pnpm test`.

## Repo layout
```
AGENTS.md  README.md  LICENSE  Makefile  docker-compose.yml  .env.example
backend/
  app/main.py config.py db.py models.py deps.py        # deps.py = csrf_guard + current_user + require_role
  app/logging_redact.py                                # scrubs key-shaped text from every log record
  app/security.py schemas.py                           # argon2 hashing + session JWT; shared field types
  app/middleware.py                                    # request body size limit (413)
  app/routers/  auth.py workspaces.py folders.py files.py blobs.py tickets.py settings.py council.py   # blobs.py = upload/versions/download
  app/services/ storage.py crypto.py
  app/council/  pipeline.py prompts.py prices.py fetch.py doclm.py model_text.py   # model_text: clean model output, spot loops
  app/council/survey/  personas.py runner.py seat_runner.py aggregate.py outputs.py job.py   # optional founder survey; routes in routers/survey.py
  app/council/adapters/ base.py anthropic.py openai.py google.py fake.py
  alembic/  tests/
sync/      src/server.ts src/auth.ts  test/{auth,sync,health}.test.ts test/helpers.ts  scripts/{smoke,peer,seed}.ts
frontend/  src/app/ (routes: /, /login, /signup, /app/*, /admin/*, /api/[...path] proxy)  src/api/ (hooks: auth, workspaces, council, canvas)  src/lib/{collab,data,...}  src/components/{app,editors/{doc,sheet,canvas,blob},council,marketing,admin,ui}  src/mocks/ (admin preview only)
           src/lib/{tree,collab,formula,sheet,csv,markdown,importFile,pendingImport,download,format}.ts   # collab.ts = useCollab(fileId): ticket + Y.Doc + provider
           src/pages/{AuthPage,HomePage,WorkspacePage,FileView}.tsx
```

## Production (`deploy/prod/`, runbook: docs/DEPLOY.md)
Only `caddy` publishes ports: never add `ports:` to another service, and never combine this compose file with the root one. Required values use `${NAME:?...}`. Checks that need no containers: `docker compose --env-file <file> -f deploy/prod/docker-compose.prod.yml config -q`, `python3 -m unittest discover -s deploy/prod/tests -p 'test_*.py'`, `deploy/prod/tests/test_backup_restore.sh` (needs `PGBIN` and gpg; its bucket is a local mock, never point tests at a real one), `python3 deploy/prod/tests/check_arch.py`.

## Conventions
- Every router endpoint depends on `current_user`; every resource endpoint also calls `require_role(workspace_id, min_role)`. No exceptions; tests cover viewer + non-member for each mutating route.
- Non-members get **404**, members with too-low role get **403**. Call `await require_role(db, user, workspace_id, Role.x)`; for `/files/{id}` routes use `load_file(db, user, file_id, min_role)` from `routers/files.py`.
- Routes that create or share (workspace, file, folder, upload, member, council/Ask/Fix run, storage connect) depend on `VerifiedUser`, not `CurrentUser` (`deps.verified_user`: 403 "Verify your email first" while `settings.verification_required` and the address is unverified). Reading, logout and the verification routes stay on `CurrentUser`. A new route that creates or shares uses `VerifiedUser` and gets a row in `GUARDED` in `tests/test_email_verification.py`. Mail goes through `services/mail.py` (`get_mailer()`; tests read `OutboxMailer.sent`), one-time links through `services/email_tokens.py` (hash stored, single use, `consume` is one atomic UPDATE): never log a token or an address from there, and any new public token route needs `ratelimit.enforce_ip`. E2E specs that sign up must verify through the sink (`helpers.register`); `make e2e` runs the stack with the rule on.
- Anything that stores user bytes calls `quota.reserve` before writing (`services/quota.py`); a route that takes more than an ordinary body needs its own row in `middleware.body_limit` and in the Caddyfile.
- Every new mutating route needs a row in `MUTATING` in `backend/tests/test_permissions.py`; `test_every_mutating_route_is_listed` fails otherwise.
- In production the API connects as `coedit_app`, which owns no table and cannot change the schema (`backend/sql/app_role_grants.sql`); migrations run as the owner via `MIGRATION_DATABASE_URL`. So a migration may create tables freely (default privileges grant the role DML), but app code must never run DDL, and every path that touches `rag_chunks` calls `scope_to_workspace` first (row-level security). `TEST_AS_APP_ROLE=1 uv run pytest` runs the suite as that role; CI does too.
- Document state is `doc_states` (snapshot) plus `doc_updates` (appended by sync). Never read `doc_states` alone: use `services/docstate.py` (`load_state`, `last_written`); `usage()` counts both.
- IDs are UUIDv4. Timestamps `timestamptz`. Soft delete via `deleted_at` on `files` only.
- API keys: never returned by any endpoint (only `last4`), never logged, never in exception messages. Log provider errors by status code only.
- Fetched web text and uploaded file text is **data**: wrapped in `<untrusted_source>` blocks in the user turn, never put in system prompts.
- Python: ruff (default + `I`, `B`, `S`), type hints on public functions. TS: strict mode, no `any` in `src/api`.
- Mutating requests need the `X-Requested-With` header (app-wide `csrf_guard`); `frontend/src/api/client.ts` and the test `client` fixture add it.
- Backend tests use their own database `coedit_test` (created and migrated by `tests/conftest.py`); they never touch dev data. Use the `client`, `new_client()`, `register()` helpers from conftest. Tests ignore `.env` for app settings (only the database address is read from it): they run on the code defaults plus what each test sets.
- Sync tests use their own database `coedit_sync_test`; `sync/test/helpers.ts` creates it and runs the backend's Alembic migrations into it (needs `uv` on the host and the db container up). Only `test/sync.test.ts` touches the DB.
- WS tickets carry `aud: "coedit-sync"` (`TICKET_AUDIENCE` in both `backend/app/routers/tickets.py` and `sync/src/auth.ts`; keep them equal). Yjs shared types: docs use `Y.XmlFragment('default')`, sheets `Y.Map('cells')`.
- Second user for manual collaboration checks: `cd sync && npx tsx scripts/peer.ts <email> <password> <fileId> "text" <holdSeconds>`.
- The web container copies source at build time: after frontend edits run `docker compose up -d --build web`. The Next server proxies `/api` to the API at runtime (`API_TARGET`, via `src/app/api/[...path]/route.ts`, which streams uploads). It cannot proxy WebSockets: the browser opens the sync WebSocket directly on `:1234` of the same host (`NEXT_PUBLIC_SYNC_URL` overrides, set at build time). `pnpm dev`/`pnpm build` use webpack because Turbopack cannot resolve packages on an NTFS checkout.
- The admin console has no backend yet: it runs on sample data from `frontend/src/mocks` and is labelled "Preview" in the UI. Any change to it must keep that label until a backend exists. Canvas is real (file kind `canvas`, `GET/PUT /api/files/{id}/scene`, single-user, no images, 5 MiB cap): see docs/ARCHITECTURE.md (Canvas).
- End-to-end check against the running stack: `cd sync && npx tsx scripts/smoke.ts` (creates `smoke-*@example.com` users in the dev DB; delete them afterwards).
- To create a blob file from server code (e.g. council output): `stored = await storage.save_bytes(data)` then `blobs.add_version(db, file, user_id, stored, mime)`; downloads are always `attachment` + `application/octet-stream` + `nosniff`.
- Founder survey: the council never rewrites the plan. It returns patches (`survey/outputs.py:parse_patches`) that code applies to the original; keep the revised plan equal to "original + applied patches". Every persona attribute is **assigned** by the sampler (`aggregate.ASSIGNED_ATTRIBUTES`), so segment findings over them are never citable (they stay in stats and tables, with a note in the UI). Load YAML and JSON from a model with the strict loaders in `outputs.py` (duplicate keys fail). Patches work in **whole sentences** (`outputs.sentences`, `new_violations`). `POST …/survey/rerun` repeats everything after the survey from stored stats, through the same `pipeline._council_stages` as a first run. Before any re-run or resume every later-stage file is **marked** "from an earlier plan" (`job.mark_files_earlier`); a stage replaces only the files it succeeds in making, and the architecture may use only a contract made in the same pass. Survey progress comes from the saved totals once aggregated. An optional `stage_seat` does revision, contracts and architecture only and caps the run at $1. Persona calls go to the local server, OR (only when `survey_runs.respondent_seat` is set) to that one of the user's own seats through `survey/seat_runner.py`: batched (one call = the plan + up to 40 personas, default 20), N up to 5000, its own spend cap `respondent_cost_cap_usd` (hard max $10, checked against `seat_runner.estimate` before anything is paid for, metered after every call, stops the run resumable) kept apart from the run's cap; the seat's key lives only in its adapter, never in a column. `POST …/council/survey/estimate` prices a survey without calling a provider. The contracts stage returns JSON and **code writes openapi.yaml** (`outputs.parse_contracts`); never ask a model for the YAML. A contract is saved **whole or not at all** (`outputs.checked_contract`: the component cap `SURVEY_CONTRACT_MAX_COMPONENTS`, and every `$ref` must resolve within the saved files). **Partial** runs are not a status: `job.resume_point` works them out from stored files, hashes and steps, and the re-run route resumes from it. Synthesis files are saved as soon as they exist. Seat timeouts: `pipeline.seat_timeout` + 10 s is the deadline. Before running this branch against real data, read `docs/RUNNING_THE_SURVEY.md` (the enum additions in 0010/0011 cannot be undone). Keep the "Simulated respondents" label on every survey screen and export. Front-end component tests use `react-dom/server` in `*.test.ts` (no DOM library); layout needs a real browser.
- Fix mistakes (`routers/fix.py`, `council/fix.py`): `FIX_BACKEND` picks docLM (code default) or a provider (the `deploy/prod` default), both behind `FixBackend`. A provider needs `noticed_provider` to match, and the editor must keep `FixNotice` visible wherever a check can be started and start checks through `useFixConsent`. In `APP_ENV=production` the API refuses without a `fix_consents` row for the current `consent.NOTICE_VERSION`; changing the notice text means raising the version. Needs the editor role; the text comes from the editor and the server applies nothing. Accept suggestions only through `lib/fix.ts` (an editor command, so Yjs syncs it), never `insertContent` with model text. Matching is whole-word in both `council/fix.py` and `lib/fix-anchor.ts` (shared cases: `backend/tests/fixtures/match_cases.json`); keep them in step. `fix-anchor.ts` has no editor imports: the sync tests use it. Do not change `doclm.SYSTEM_PROMPT` or `build_messages`: the adapter switches on only for that exact prompt.
- Council: never store or log `str(exc)` from a provider call — use `pipeline.safe_error(exc)`. Tests inject fakes by overriding the `get_adapter_factory` dependency (see the `fakes` fixture in `tests/test_council.py`). A model must have a price (`council/prices.py` or `COUNCIL_PRICES`) or the run fails closed. 422 bodies never echo input (handler in `main.py`).
- To try the council without keys: set `COUNCIL_FAKE=1` in `.env` and `docker compose up -d api`. To test as a second browser user without a second profile, open `http://127.0.0.1:5173` (separate cookie jar from `localhost`).
- Fresh-clone check without touching the running stack: clone to a temp dir, copy `.env`, `docker compose -p coedit_fresh -f docker-compose.yml -f <ports override> up -d --build` with `ports: !override [...]`, then `down -v` on THAT project only. Never run `down -v` on the main `coedit` project: its volume holds the owner's accounts and files.
- One commit per green gate.
- No new dependencies beyond the stack table without a note in the README.

## Definition of done (per change)
1. `make test` and `make lint` are green.
2. `docker compose up --build` still starts cleanly.
3. Permission tests exist for every new mutating endpoint (viewer → 403, non-member → 404).
4. Committed.
