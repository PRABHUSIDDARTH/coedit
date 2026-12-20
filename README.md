# Coedit

Realtime collaborative docs, spreadsheets and drawings, with an optional bring-your-own-key AI council that turns a rough idea into an engineering handoff pack (`AGENTS.md`, `ARCHITECTURE.md`, `PRD.md`).

**Stack:** Next.js · TipTap · Yjs · Hocuspocus · FastAPI · PostgreSQL · Docker Compose

Built solo as a full-stack project to learn how realtime systems, access control and safe LLM calls fit together.

---

## What you can do

- **Edit together, live.** Documents and spreadsheets sync over a CRDT, so several people can type at once with shared cursors and no conflicts. Spreadsheet formulas recalculate in every open window.
- **Draw.** Excalidraw canvases live next to your docs as files, with PNG and SVG export. Viewers get a read-only canvas.
- **Convene an AI council.** Bring your own API key, pick several model seats, and let them write drafts, critique each other with scored reviews, and synthesise one handoff pack for a project.
- **Share safely.** Workspaces have owner, member and viewer roles that are enforced on the API and re-checked by the sync server while you are connected.

## How it works

```
 Browser (Next.js, TipTap, Excalidraw, Yjs)
     |  REST                         |  WebSocket (Yjs updates)
     v                               v
 FastAPI backend  <--- auth --->  Hocuspocus sync server
     |                                |
     +----------- PostgreSQL 16 ------+
```

| Layer | Tools |
|---|---|
| Frontend | Next.js, TipTap, Excalidraw |
| Realtime | Yjs CRDT, Hocuspocus |
| Spreadsheet engine | HyperFormula |
| Backend | FastAPI, Alembic migrations |
| Data | PostgreSQL 16 |
| Packaging | Docker Compose, healthchecks on all four services |

## Engineering decisions worth a look

- **Two services, one permission model.** The API and the sync server share one source of truth for roles. The sync server re-checks every connection's role every 30 seconds, so demoting someone cuts off writes without waiting for a reconnect.
- **LLM calls with someone else's key.** Keys for the built-in providers are saved per user, encrypted (AES-256-GCM); a key typed for a custom OpenAI-compatible seat is held in memory for that run and not stored. Each run has token and cost caps. Requests to custom seats, including listing their models, go through an SSRF guard (the operator's own `DOCLM_URL` does not). Local providers such as Ollama are off unless explicitly enabled.
- **Conflict-safe saves.** Canvas saves carry a revision number; a stale save from a second tab gets a conflict response instead of silently overwriting.
- **Hardening by default.** Rate limiting with trusted-proxy handling, security headers and CSP, non-root containers for the sync and web services, and a database password with no default. For secrets, GitHub secret scanning and push protection are enabled on the repository, and `make lint` runs a local secrets check. A CI workflow ([ci.yml](.github/workflows/ci.yml)) runs gitleaks, the backend, sync and frontend tests, `make lint`, and the `launch-site` typecheck and build where that folder exists, on pull requests and on pushes to `main` and `docllm-beta`. It does not run the docLM script tests, the inference proxy's smoke test, a production build of the app or any browser check. gitleaks ignores three made-up test values in old commits ([.gitleaksignore](.gitleaksignore)). (The GitGuardian app's check ran on each of the 24 pull requests up to 2026-11-30: 23 passed, and one that failed was still merged. No check is required for merging.)
- **An evaluation harness before any fine-tuning.** `scripts/doclm/` holds a frozen 50-task held-out set (sha256 recorded), a scorer, and a reproducible baseline for a small open model. The goal is to measure a local model on Coedit-style tasks before training anything.

## Run it locally

```bash
make env                         # generates .env with fresh secrets
docker compose up -d --build
docker compose ps                # wait for all four services to be healthy
```

Open **http://localhost:5173**. `make seed` creates demo accounts and a workspace; `make test`, `make lint` and `make secrets-check` run the checks. A demo outline is in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## Website

`website/` is the static product page, deployed separately from the app. It holds the built output of `launch-site/`; do not edit it by hand. See `website/README.md`.

`launch-site/` is the source of the current product page (Vite + React + TypeScript static build), sharing no code with the app; its build output is committed to `website/`, which is what gets deployed. Its extra dependencies are not part of the app stack: vite, React, GSAP (ScrollTrigger and SplitText from the public `gsap` package, GSAP Standard no-charge licence), Lenis, Motion, Anime.js, three.js with React Three Fiber and drei, and the Geist fonts. Versions are pinned in `launch-site/package.json`; see `launch-site/README.md`.

## Founder survey (experimental, simulated respondents)

An optional first stage of a council run. A **local** language model plays generated personas (default 200, at most 1,000, from a stored seed) and answers six questions about the brief. Plain code totals the answers into score distributions, segments and grouped concerns. One council seat then proposes patches to the plan and writes an OpenAPI file and JSON Schemas; the council's usual stages work from that plan, and ARCHITECTURE.md is written last, from the contract.

What code checks (no model judges another):

- **Answers:** closed questions are integer codes; an unusable reply is retried once at a lower temperature, then dropped. First-reply failures, recoveries and drops are reported, with the recovered answers shown beside the rest.
- **Plan changes are patches:** the council does not rewrite the plan. It proposes patches, in **whole sentences only**, each with the text to find in the original plan, the findings it cites and a one-sentence reason: `replace` or `delete` whole sentences, or `insert_after` a point where a sentence ends. New text must be whole sentences. Code applies them to the original: the text must be there exactly once (runs of whitespace are ignored; case and punctuation are not). Overlapping patches are refused; so is a replacement that only changes case, spacing or punctuation, and new text 0.8 or more alike another sentence of the plan (difflib ratio over words); as is any patch that would add a lowercase sentence start, doubled punctuation or spaces, or an empty line (faults your plan already had do not count), and every cited finding must be citable. The revised plan is only what the applied patches produce. Rejected patches are counted by reason; if none applies, the run says "survey did not change the plan" and continues from your plan. This does not check that a finding supports a patch, or that the new text is good.
- **Citable findings:** text findings raised by at least `SURVEY_MIN_CITE_SHARE` (default 10%) of valid respondents, and the three overall score and price findings. **Assigned attributes are never citable:** the sampler sets every persona attribute (role, experience, pain, budget, tech comfort, team size, current tool) and tells the model, so gaps between those groups are the model repeating them. They stay in the statistics and tables. The overall price and severity findings are still citable although they reflect the mix of budgets and pain levels the sampler assigned.
- **Contracts:** the seat replies with JSON (endpoints and component schemas); **code writes openapi.yaml** and one schema file per component. A repeated method and path, or schema name, keeps the first and the run report lists what was left out. Then the checks run: POST, PUT and PATCH need request bodies, every `$ref` must exist, and any YAML or JSON read back is refused if a key is written twice. A contract may have at most `SURVEY_CONTRACT_MAX_COMPONENTS` component schemas (default 30, counted after merging repeats), and every `$ref` in every file must lead somewhere inside the saved files. **The contract is saved whole or not at all:** one failed check refuses openapi.yaml and every schema file. The checks are structural only.
- **ARCHITECTURE.md:** at least three headings, and every endpoint written as `METHOD /path` must be in the contract. Paths without a method are not checked, and neither is the "Assumption" label on technology the plan does not name (the prompt asks for it).
- **Model output** is stripped of prompt-wrapper tags and chat tokens; in survey runs a looping or cut-off reply is retried once (with a repetition penalty on the local server only).
- **Re-running after the survey:** on a finished survey the owner can run everything after it again without asking any persona (`POST …/survey/rerun`, or the button): revision, contracts, drafts, critiques, AGENTS.md and PRD.md, then ARCHITECTURE.md, in the same order and by the same code as a first run. Findings are rebuilt from the stored statistics. The run's caps carry over. A file that is not replaced stays, marked as from an earlier plan. `provenance.json` records the SHA-256 of the plan each file was made from.
- **Partial runs:** if something after the revision fails (or the contracts fail their checks), what was made is kept, the run is shown as **Partial** with the failed stage, and the same button resumes from there, running only what is missing.
- **Seat timeouts:** each OpenAI-compatible seat may set a time limit per attempt (10 to 900 s). The default is 300 s for a local seat (the `DOCLM_URL` server, `localhost`, `host.docker.internal` or a private address) and 110 s otherwise; built-in providers use 110 s. The app gives up 10 s after the limit. Each step records its limit and repeats, and the run view counts timeouts and repeated calls.
- **A separate seat (optional):** one of your seats can be chosen for revision, contracts and architecture only (never drafts, critiques, final files or personas). The run is then capped at $1.00, counted with the prices entered for the seat.

**To run it on your own app, follow [docs/RUNNING_THE_SURVEY.md](docs/RUNNING_THE_SURVEY.md): back up the database first, because its migrations cannot be undone.**
- When every seat is one model, drafts and critiques use a different seeded temperature per seat and the run is marked as not being a multi-model debate.

The budget and pain tables in the results show an **echo**: the model is told each persona's budget and pain level, so differences between those groups say nothing about real users.

> **Simulated respondents - hypotheses to test, not market evidence.** The same line is on every results screen and in every exported file of a survey run.

- Off unless `DOCLM_URL` points at `scripts/doclm/serve_doclm.py`; the UI then shows the step. Persona calls go only to that server, with the docLM adapter off, and never fall back to a cloud provider. If it is down the run fails and can be resumed.
- The plan revision, contracts and later stages use your council seats, as any run does.
- Persona weights can be replaced per run through the API (`survey.weights`); the UI sets N and the seed only. Attributes are sampled independently, so the mix is whatever the weights say, not a model of a market.
- Contract checks are basic: the YAML and JSON must parse and the OpenAPI file must have its basic structure. That does not show the contracts are right.
- Docker Compose: see "Reaching the model server from Docker" below. Running the API on the host (`make dev`) needs nothing extra.
- New direct dependency: PyYAML (`pyyaml`, already installed with `uvicorn[standard]`), used to write the OpenAPI file and, with a loader that refuses duplicate keys, to read it back.

### Reaching the model server from Docker

The server listens on `127.0.0.1` by default, which a container cannot reach. Listen on the Docker bridge gateway as well (what `host.docker.internal` resolves to in the `api` service; check with `docker network inspect bridge`), and name the networks that may connect:

```bash
docker network inspect coedit_default -f '{{(index .IPAM.Config 0).Subnet}}'   # e.g. 172.19.0.0/16
~/doclm-env/bin/python scripts/doclm/serve_doclm.py \
    --model-path ~/doclm-models/Phi-4-mini-instruct --adapter ~/doclm-runs/v2-lora/adapter \
    --host 127.0.0.1 --host 172.17.0.1 --allow-client 172.19.0.0/16
# in .env: DOCLM_URL=http://host.docker.internal:8009
```

`0.0.0.0` is refused. **The server has no authentication.** The client list is checked by the server itself, not by a firewall: without firewall rules, other containers, and possibly other machines that route to the bridge network through this host, can still open a connection to the port; the server then answers 403.

## docLM (experimental local edit suggestions)

**Early preview. v2 is the model Coedit serves and was demoed with** (locally; Coedit is not deployed anywhere). docLM v2 is a LoRA adapter on Phi-4-mini-instruct that does one thing, **`suggest_edits`**: it proposes edits that a person accepts or rejects. It was trained on 1,200 documentation paragraphs and 800 model-generated passages, all with errors injected by code. Full numbers, data sources and limits are in the [model card](docs/doclm/MODEL_CARD.md).

| eval2 (150 documents; mean score, 95% bootstrap interval) | |
|---|---|
| Untuned base | 0.107 [0.072, 0.149] |
| Previous adapter (v1c) | 0.550 [0.476, 0.627] |
| **docLM v2** | **0.758 [0.697, 0.817]** |

- **eval2 is close to the training data** (same kind of text and mostly the same error injector), so it says little about other writing.
- **Unseen error kinds** (36 documents): 0.530, and the gain over the previous adapter there is **not significant**.
- **On documents that need no edits, v2 still proposed some on 11.1%.**
- **The held-out set was not improved:** 0.591 for v2 against 0.597 for the untuned base (50 tasks, Claude-drafted, not human-reviewed, 8 or 9 per type). That is one reason the server turns the adapter on **only for `suggest_edits`** and runs everything else, including the survey's simulated respondents, on the untuned base.

### v3: passed its rule, not deployed

A later adapter, v3, passed its pre-registered adoption rule. **The app and the model server still use v2.**

- **Better on the five error kinds added to its training:** 0.786 against 0.647 on 35 new documents (paired +0.139 [+0.043, +0.253]). Over all 150 documents of the new set, eval3: 0.753 against 0.673.
- **No claim of better generalization to unseen kinds.** The registered eval3 test passed (+0.068 [+0.007, +0.157]), but mostly on four documents of one error kind, and on eval2's 36 unseen-kind documents v3 scored lower (−0.086, interval −0.183 to +0.009).
- **Fewer edits to correct text is not established** (2 against 5 of 45 clean eval3 documents).
- **eval3 is limited:** few errors per unseen kind, one error kind (`modal_form`) in 20 of the 35 newly-trained-kind documents, noisy "clean" documents, the same type of text as training with machine-injected errors, and unchecked licences on the added source packages.
- **CPU:** the Q4_K_M version scored 0.698 against the unquantized 0.753: **failed, cause not yet diagnosed**. A later diagnostic points to, but does not prove, a loss from that quantization, and a larger Q8_0 file passed the same checks (0.7525). Coedit uses no CPU model; one request for an invented 500-word document, sent straight to llama-server with the Q8_0 file, took 19 to 36 s on 4 or 8 desktop cores ([CPU serving](docs/doclm/CPU_SERVING.md)).

Details: [v3 report](docs/doclm/V3_REPORT.md) and [model card](docs/doclm/MODEL_CARD.md#doclm-v3-passed-the-rule-not-deployed).

```bash
# scoped server on 127.0.0.1:8009: adapter for suggest_edits, untuned base for everything else
~/doclm-env/bin/python scripts/doclm/serve_doclm.py \
    --model-path ~/doclm-models/Phi-4-mini-instruct --adapter ~/doclm-runs/v2-lora/adapter
curl http://127.0.0.1:8009/health
```

The weights and training data are not in this repository. By default the server listens on loopback only; see "Reaching the model server from Docker" above.

**Fix mistakes.** `FIX_BACKEND` chooses who checks the text: `doclm` (the default, described here) or a provider (`anthropic`, `openai`, `google`; the default in the [single-VM deployment](docs/DEPLOY.md)). With a provider the text is sent to it with the requesting user's own saved key, and the editor says so next to the button. With `APP_ENV=production` (the deployment fixes it) the user must also consent first: the record is stored, and a new notice version asks again. With `doclm` and `DOCLM_URL` set, a document has a "Fix mistakes" button for people who may edit it. The editor sends the document's text to `POST /api/files/{id}/fix`; only the first 4,000 characters go to the model (cut at a sentence or word), and the screen says when text was left out. The original text is matched as whole words ("are" is not found inside "spare"), exact case first; when it occurs more than once, the model's sentence number chooses, and if that does not settle it the suggestion is shown as ambiguous and cannot be accepted. The server applies nothing. If the document changes while it is being checked, the reply is dropped. On Accept, the words are found again in the current text by what stands around them, so others' typing elsewhere does not block it; if they are gone, or it is unclear which are meant, nothing changes and the screen says why. Accepting edits the document through the editor like typing, so others see it live. The server logs one line per request with ids, counts and timing, never text. Requests are limited to 10 a minute per user (counted in memory, per API process). If docLM fails, `DOCLM_FALLBACK=none` (the default) shows an error and sends the document nowhere else. With `anthropic`, `openai` or `google`, the document goes to that provider, with the requesting user's own saved key, **only for a request that carries `"allow_fallback": true`**. The editor does not send that flag yet (there is no consent button), so from the app nothing goes to a provider. The reply says which `backend` answered and whether `data_left_system`; error replies from the model step say so too. Both refer to the fallback provider only: the `DOCLM_URL` server counts as part of the system, wherever the operator runs it.

## Ask the workspace (MVP, no real model tested)

A chat panel answers questions from a workspace's documents, sheets and comments with citations, or says "not found in this workspace". Retrieval only reads files the asking user can read, enforced in the SQL query. It is off unless `RAG_EMBED_DIR` points at the local CPU embedding model, and answers from a hosted model are **off for each workspace until its owner turns them on**. There is a daily question cap per user. The model decides whether the retrieved text answers a question, and may abstain; **this has only been tested with scripted and fake models**. Setup, limits, eval numbers and what was not tested: [docs/RAG.md](docs/RAG.md).

- **Database role:** row-level security on the search index only applies when the API connects as the `coedit_app` role, which `deploy/prod` now sets up (`DATABASE_URL` for the API, `MIGRATION_DATABASE_URL` for migrations); the development compose file still uses one owner role, where it does nothing. Existing installs must run `deploy/prod/scripts/create_app_role.sh` once ([DEPLOY.md](docs/DEPLOY.md#database-roles)). Tested against local PostgreSQL 16, not the production stack.
- New direct dependencies: `pycrdt`, `onnxruntime`, `tokenizers`, `numpy`. The model weights (bge-small-en-v1.5, MIT per its model card; see docs/RAG.md) are downloaded separately and not committed.

## Slide themes and templates

A deck has one of six themes (classic, midnight, sunrise, forest, paper, bold) that sets its background, text colours, an accent palette and a title and body font; colours picked from the theme palette follow a theme switch, hand-picked ones stay. New slides can start from a layout (title, title and content, two columns, section header, title only, blank), and "New slides" offers Blank or five starter decks written for coedit (no images). Design: [docs/superpowers/specs/2026-12-20-slides-v2-design.md](docs/superpowers/specs/2026-12-20-slides-v2-design.md).

- Theme fonts: Lora, Playfair Display, Source Serif 4 and Space Grotesk, all under the SIL Open Font License, plus the Inter and Sora the app already uses. They come through `next/font/google`, which downloads them when the web image is built and serves them from the app (no request to Google at runtime), and load only in the slides editor and the "New slides" dialog. No new npm dependency.
- Slides rich text: new direct dependencies `@tiptap/extension-text-style`, `@tiptap/extension-highlight` and `@tiptap/extension-text-align` (MIT, same TipTap family and version as the others; no `@tiptap-pro/*`).
- Exported .pptx files name the same fonts; PowerPoint substitutes a font that is not installed.

## Honest status

- **Checked in a browser:** Canvas, on 2026-11-16/17, before this branch's changes: persists after reload, read-only for viewers, exports open, no console or CSP errors, stale-save conflicts ([record](docs/CANVAS_BROWSER_CHECK.md)). For docs and sheets, an earlier written audit records browser automation in one Chrome profile and a scripted second user, **not two people in two real browsers**. No browser check of the Fix mistakes panel or the survey screens is recorded.
- **AI council:** one real end-to-end run on Gemini and Groq, made before this branch's changes to the council pipeline; those changes have been tested only with fake providers and a local model. NVIDIA NIM, OpenAI, Anthropic and Ollama adapters exist but have **not** been run live. It has not been compared against a single model.
- **Canvas** is single-user: no realtime co-editing, images or version history.
- **Not deployed:** it runs locally with Docker Compose.
- **docLM (early preview):** a `suggest_edits` adapter has been trained and measured (see [docLM](#doclm-experimental-local-edit-suggestions) below); "Fix mistakes" in documents uses it (v2; v3 is not deployed). Its suggestions can be wrong. The held-out tasks were drafted and reviewed by AI agents only, with no human review.

- **Email (verification, password reset):** off unless `MAIL_BACKEND=smtp` is set ([docs/DEPLOY.md](docs/DEPLOY.md#email)). With it on, new accounts must verify their address before they can create or share, "Forgot password?" mails a one-hour link that ends every session, and a changed email must be confirmed from the new address. Existing accounts count as verified. The flows pass a browser run (`make e2e`) against a local mail sink; **delivery through a real provider is untested**, and there is no bounce handling.

| Setting | Default | Meaning |
|---|---|---|
| `MAIL_BACKEND` | `outbox` | `smtp` sends; `outbox` keeps mail in memory (tests, local development: nothing is delivered) |
| `SMTP_HOST` `SMTP_PORT` `SMTP_USERNAME` `SMTP_PASSWORD` `SMTP_STARTTLS` | `587`, STARTTLS on | The provider's submission server; STARTTLS off is refused in production |
| `MAIL_FROM` | empty | Required with `smtp` |
| `REQUIRE_VERIFIED_EMAIL` | on in production when `MAIL_BACKEND=smtp`, otherwise off | Block unverified accounts from creating and sharing |

Missing features in Docs, Sheets and Slides are listed in [docs/FEATURE_GAPS.md](docs/FEATURE_GAPS.md); known limitations are below.

## Known limitations

**Fix mistakes (early preview)**

- A suggestion can be wrong and still apply cleanly: in a [20-sentence regression run](docs/FIX_FIXTURE_RESULTS.md) accepting one suggestion (`fix-10`) would have deleted a word. Read each one before accepting; "Accept all" does not judge them.
- It sometimes proposes edits to correct text, and only the first 4,000 characters are checked.
- Typing in the document while a check is running drops its results; check again.

**Founder survey (experimental)**

- **The respondents are simulated** by a small local model. The results are **hypotheses to test, not market evidence.** Every persona attribute is assigned by the program, so differences between groups say nothing about real users.
- A plan change is checked for form (whole sentences, citable findings, not a repeat), **not for being a good change**.
- With local seats the later stages are unreliable. In a test run with 10 respondents on 2026-11-29, synthesis hit its output limit twice and took 453 of 507 s, no PRD.md was produced, and the contracts failed their checks. Other runs finished in about a minute.

**Running it**

- `docker compose` publishes the web app on **all network interfaces** unless you add the loopback-only override ([how](docs/RUNNING_THE_SURVEY.md), step 6), and anyone who can reach it can register. Local council seats need `COUNCIL_ALLOW_LOCAL_PROVIDERS=1`, which turns off the guard that stops a signed-in user making the server call internal services. Use both only on a network you trust, and turn the setting off afterwards.
- Sheets are 26 columns by 100 rows with no range selection, fill or undo; see [docs/FEATURE_GAPS.md](docs/FEATURE_GAPS.md).

## Author

Prabhu Siddarth A V · [GitHub](https://github.com/PRABHUSIDDARTH) · [Portfolio](https://prabhusiddarth.dev)
- New direct dependency: `redis` (redis-py), used only when `REDIS_URL` is set, for rate limits shared between API replicas (`backend/app/ratelimit.py`). Without it nothing changes.
- Charts: new direct dependencies `@visx/shape`, `@visx/scale`, `@visx/axis` and `@visx/group` (MIT, plain SVG), used by `ChartView` for the chart element in Slides and the chart panel in Sheets. Recharts was tried first and dropped because it draws nothing under a server render.

- New dev dependency: `@playwright/test` (and `typescript`, `@types/node`), only in `e2e/`, for `make e2e` (browser end-to-end checks against a throwaway Compose project). It drives an already-installed Chromium (`E2E_CHROMIUM`, or the newest one under `~/.cache/ms-playwright`) and is never part of the product or its images.
