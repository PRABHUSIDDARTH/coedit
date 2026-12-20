# Ask the workspace (RAG MVP)

A member asks a question about one workspace and gets a short answer with citations (file and
chunk), or **"not found in this workspace"**. It is an MVP: **no real language model has been
run with it** (see [What was not tested](#what-was-not-tested)).

## Turning it on

With the root `docker-compose.yml` (the usual dev / single-machine setup):

```bash
make rag-model                                   # downloads into ./rag-model and checks the hashes
echo 'RAG_EMBED_DIR=/models/rag' >> .env         # where compose mounts ./rag-model, read-only
docker compose up -d api                         # recreate the API with the setting
```

`RAG_MODEL_DIR` in the shell or `.env` points the mount at another host folder. With `make dev`
(API on the host) skip the mount and set `RAG_EMBED_DIR` to the host path, e.g. `$PWD/rag-model`.
Anywhere else:

```bash
python3 scripts/rag/fetch_embedding_model.py ~/coedit-rag-models/bge-small-en-v1.5
# then set RAG_EMBED_DIR to that directory for the API
```

The model changed from `all-MiniLM-L6-v2` to `bge-small-en-v1.5`: a directory with the old files
fails the hash check (503). Files are re-indexed with the new model at their next question.

Without `RAG_EMBED_DIR` the "Ask workspace" button is hidden and `/ask` answers 503. If the
setting points at missing files or files whose hashes differ, the button is shown and every
question gets that 503. Then a workspace **owner must switch on hosted answers** for each
workspace (below), and in production **each person must agree to a notice** (below). In Docker
the directory must be mounted into the `api` container: `deploy/prod` does that, read-only, and
keeps the whole feature off until you set `RAG_EMBED_DIR`
([DEPLOY.md, Ask workspace](DEPLOY.md#ask-workspace): model download, memory, steps).

**Migrations `0014` to `0018` run when the API next starts** (like all migrations here). They add
the tables `rag_files`, `rag_chunks`, `rag_usage` and `rag_consents`, a trigger on `files`, and the
column `workspaces.rag_hosted_answers`. None adds an enum value; each was downgraded and upgraded again
on a test database. Back up first as usual ([RUNNING_THE_SURVEY.md](RUNNING_THE_SURVEY.md)).

## Hosted answers are opt-in

Off for every workspace until its **owner** turns it on in Settings, Workspace tab (or
`PATCH /api/workspaces/{id}/rag-settings`). While off, **no provider and no custom seat is
called**, including a seat that points at a model on your own machine: the server does not try
to tell them apart. It is checked before any work, again just before sending, and again after
the reply (a reply that arrives after it was switched off is dropped; what was already sent
cannot be taken back). `COUNCIL_FAKE=1` demo answers send nothing and work without it.
Embedding is always local. This switch covers "Ask workspace" only, not the council or Fix.

### Consent: per user, in production

The owner's switch is not the asker's consent: `/ask` sends the asker's question and up to six
passages, **including text other members wrote**, to the provider whose key the asker saved. So in
production (`APP_ENV=production`, see `Settings.consent_required`) a question reaches a provider
only if **both** hold: (a) an owner switched hosted answers on for the workspace, and (b) the
asking user has a stored record for the **current notice version and that provider**. The
mechanism is Fix mistakes' (`council/consent.py`), with its own notice, version and table:

- The text and `NOTICE_VERSION` live in `backend/app/rag/consent.py`; a test pins a hash of the
  text, so **changing the text fails until the version is raised**, and then everyone is asked
  again. The notice says that passages can include text other members wrote, and names the
  provider. A custom seat (owners only) has its own wording and the destination `custom`.
- Agreeing (`POST /api/rag/consent`, with the provider and version that were on screen; a stale
  page gets 409) stores a row in `rag_consents`. Records are only added; agreeing again keeps the
  first time. It is per user and per provider: consent to one is not consent to another.
- The check is before retrieval and before the question is counted, so a refusal costs nothing
  and nothing is sent. `GET /api/workspaces/{id}/ask-consent` tells the panel whether to show
  the notice (it needs the provider that `/ask` would use, which depends on the user's keys).
- The panel shows the server's text in the same dialog body as Fix mistakes ("Agree and ask").
- Outside production nothing is asked (development and the tests); a demo answer
  (`COUNCIL_FAKE=1`) sends nothing and needs no consent.
- **No way to withdraw** in the app, as with Fix mistakes.

Tested with scripted models that record what they were sent (`tests/test_rag_consent.py`): no
record means no call and no counted question; a changed version needs new consent; consent is per
user and per provider; both conditions are needed; a custom seat is covered. The dialog itself
has only unit tests of its helper and label, **never a browser run**.

### On in `deploy/prod`?

No: **off by default**. `RAG_EMBED_DIR` is empty there until you set it, so `/ask` answers 503 and
the panel is hidden. Turning it on needs the model downloaded once (hash-checked), two lines in
`.env` and a raised API memory limit; the figures, steps and what has not been verified are in
[DEPLOY.md](DEPLOY.md#ask-workspace). **The migrations run there regardless**: the API runs
`alembic upgrade head` when it starts, so `0014` to `0018` create the RAG tables, the column on
`workspaces` and the trigger on `files` in production whether or not search is on. The rollback in
[DEPLOY.md](DEPLOY.md) (restore the dump taken before the update) applies.

## Tenant isolation, and the database role

A chunk can only belong to its file's workspace (a composite foreign key, migration `0019`), and
row-level security on `rag_chunks` limits a session to the workspace it names with
`scope_to_workspace`. **RLS skips the table owner and superusers**, so it only protects when the API
connects as a role that owns nothing. In `deploy/prod` it now does: the API runs as `coedit_app`
(`DATABASE_URL`), migrations as `coedit` (`MIGRATION_DATABASE_URL`). Setup, upgrade steps and
what is not covered: [DEPLOY.md, Database roles](DEPLOY.md#database-roles). Development and the
plain `docker-compose.yml` still use one owner role, where RLS does nothing.

Tested: the whole backend suite passes with `TEST_AS_APP_ROLE=1` (the API as `coedit_app`), and
`tests/test_db_role.py` checks that the role cannot change the schema, drop the policy, read
`alembic_version`, turn `row_security` off or see another workspace's chunks. **Not tested:** the
production compose stack itself (no Docker daemon was used), `sync` (still the owner), and a
dump restored onto a new volume.

## Cost control

- **Daily cap:** `RAG_DAILY_QUESTIONS` per user (default 50, at least 1), across workspaces, per
  UTC day. **Only a question that reaches a model counts**, including one the model abstains on,
  whose reply is refused, or whose call fails. A refusal before any model call (weak evidence, no
  key, hosted answers off, also when switched off while indexing, no price, search not
  configured, per-minute limit) does not count. A user at the cap still gets weak-evidence
  refusals, and 429 for a question that would reach a model. Indexing and retrieval therefore
  run before the cap is checked; only the per-minute limit bounds them. Concurrent questions
  cannot pass the cap together (a per-user database lock).
- **Output:** `RAG_MAX_OUTPUT_TOKENS` (default 700, 100 to 2000) is passed to the provider. It
  relies on the provider honouring it.
- **Usage:** one `rag_usage` row per question that reached a model: user, workspace, provider, model, tokens,
  cost, and the safe error text if the call failed. **No question or answer text.** Cost uses the
  council's price table, and as in the council **a model without a price is not called**. Council
  spend is stored per council run (`council_steps`), whose rows need a run and a one-way enum,
  so this is a separate table with the same spend fields. There is no screen or API to read it.
  A failed or abandoned call records zero cost even if the provider billed it. There is no
  per-question or daily money cap.
- 10 questions per user per minute (in memory, per API process), as before.

### Migration ids

| File | `revision` | `down_revision` | What it adds |
|---|---|---|---|
| `0014_rag.py` | `0014` | `0013` | `rag_files`, `rag_chunks`, trigger on `files` |
| `0015_rag_usage.py` | `0015` | `0014` | `rag_usage` |
| `0016_rag_truncated.py` | `0016` | `0015` | `rag_files.truncated` |
| `0017_rag_hosted_optin.py` | `0017` | `0016` | `workspaces.rag_hosted_answers` |
| `0018_rag_consents.py` | `0018` | `0017` | `rag_consents` |

They follow `0013_fix_consents.py` (from PR #27), and `0018` is the only head. (`0014` to `0017` were
rebased onto PR #27 first; `0018` was added after PR #31.)
`tests/test_migration_chain.py` fails on a duplicate id, a branch or a second head.

These were `0013` to `0016` before this branch was rebased onto PR #27. **A database that ran
the old ids cannot be upgraded safely:** it records only an id, so one stamped `0013` to `0016`
by the old files would be read as being at a different point, and `fix_consents` or a RAG table
would be skipped or created twice. Check any such database by its tables, not its id. (No such
database is known: the old files were run on throwaway test databases.)

## Who can see what

Read access in Coedit is **membership of the file's workspace (any role)** on a file that is not
deleted. **There is no per-file sharing**, so "a file not shared with you" means a file in a
workspace you are not a member of.

- Retrieval is one SQL statement that starts from a `readable` set (the caller's membership,
  this workspace, not deleted) and ranks only chunks joined to it (`app/rag/retrieve.py`).
  The workspace that counts is the file's, not the copy on the chunk.
- The route also requires membership (404 otherwise), and checks it and every chunk sent to the
  model **again after the model replies**. If anything changed, nothing from the reply is shown.
  Re-indexing gives chunks new ids, so a refusal (`access_changed`) can also happen when another
  question re-indexes an edited file while yours is being answered, with no change of access.
- A database trigger removes a file's chunks when it is soft-deleted; a hard delete cascades.
- **The panel** asks about the workspace you are viewing (the app's `useCurrentWorkspace`;
  opening a file switches to its workspace). History is in memory only and is cleared when the
  viewed workspace changes, when any file of the workspace disappears, when a question is
  refused with 401, 403 or 404, or when the server reports `access_changed`. While the panel is
  open it re-reads membership and the file list every 10 s, so **removed access can stay on
  screen for up to about 10 s**.

Per-file sharing, if added, must be added to `_READABLE` in `retrieve.py`.

## Index

| Source | Indexed as |
|---|---|
| Documents | text of top-level blocks, merged up to 800 characters |
| Comments | one chunk each, with the author and the commented words |
| Sheets | rows with cell names, the first row repeated in each chunk; **formulas as typed, not their results** |
| Uploaded files, canvases | **not indexed** |

There is no event from the sync server, so **re-indexing happens when someone asks**: before each
question, files whose stored state or name changed are indexed again. The first question after
many changes waits for that work. The sync server saves edits after 2 s of quiet (at most 10 s),
so the newest typing may not be there yet.

**Truncation:** at most 1,000 chunks per file are indexed. A file over that is recorded, and
every answer and refusal carries a note, "document truncated", naming each such file you can
read (up to 20), shown in the panel. The note does not say what was left out.

Retrieval fuses two rankings by reciprocal rank: PostgreSQL full text (any question word, English
stemming) and cosine similarity, computed in SQL over `real[]` columns. No pgvector and no vector
index: **every readable chunk of the workspace is scored for every question**. This has not been
measured beyond a few dozen chunks.

## Answers

The caller's own saved provider key is used, through the council's adapters; docLM is not used.
Without a key the request is refused: canned "demo" seats answer only with `COUNCIL_FAKE=1`, and
are labelled. Owners may name an OpenAI-compatible seat in the API (`seat`); the panel cannot.
Each question is at most one call with at most 6 chunks.

**The model decides whether the retrieved text answers the question.** Three things can refuse:
1. **A low floor, before any model call:** if none of the 6 retrieved chunks reaches cosine
   similarity **0.52** (a value that only means something for this embedding model), nothing is
   sent. It is meant to skip clearly irrelevant retrieval, not to judge answerability.
2. **The model abstains:** the system prompt says the sources may well not answer the question,
   that deciding is its job, and to reply `{"found": false}` if they are merely on the topic,
   cover only part of it, or would need a guess. **How often a real model does so has not been
   measured.**
3. **The citation check, still mandatory:** the reply is refused unless it is JSON that cites
   sources it was given, with quotes found in them (case and spacing ignored, 8 characters or
   the whole chunk), and has no link that the cited chunks lack.

### Untrusted text (OWASP LLM01 prompt injection, LLM08 vector and embedding weaknesses)

- The system prompt is a constant. Chunks, file names and the question go in the user turn inside
  `<untrusted_source>` blocks, with look-alike tags defused. The model has no tools.
- Only chunks the caller can read are ever sent, so an injected instruction has nothing else to
  reveal from the index.
- Answers render as plain text: no Markdown, images or model-made links.

**What this does not do.** A quote proves the words are in a source, **not that they support the
answer**. A model that follows an injected instruction can write a false answer and attach a real
quote; a test records this (`test_known_limit_...`). The injection fixtures
(`tests/fixtures/rag_injections.json`) use scripted models: they test what the server sends and
accepts, **not whether any real model resists**. Anyone who can edit a file can also plant text
that gets retrieved for other members' questions (poisoning); nothing detects that. The link
check looks for common URL prefixes, not bare domain names.

## Embedding model and licences

**In use: `BAAI/bge-small-en-v1.5`**, revision `5c38ec7c`, ONNX file, CPU only, 384 dimensions,
CLS-token pooling, 512 tokens, and the card's instruction added to questions only. English.

- **Licence: MIT**, by the repository's licence tag and the card, which says "The released
  models can be used for commercial purposes free of charge." The model repository has no
  LICENSE file; the card links to the FlagEmbedding project's MIT licence.
- **Training data: unknown whether it includes MS MARCO**, so do not read the licence above as
  clearing the data question raised for MiniLM below. The BGE paper (C-Pack, arXiv 2309.07597)
  says the English data was released together with its C-MTP data; no list of the English
  sources was found in the paper's text, the model card, the release page it links or a web
  search. The data's terms were not checked. **Get advice before commercial use.**

**Compared and not used: `sentence-transformers/all-MiniLM-L6-v2`** (`1110a243`), Apache-2.0 by
its card's metadata, no LICENSE file. Its card lists MS MARCO among the training data, which
Microsoft's page limits to non-commercial research. The app does not load it; its settings
remain in `onnx_embedder.py` so that the comparison can be rerun.

- The weights are not in the repository. The fetch script and the loader check pinned SHA-256
  hashes.
- New direct dependencies: `pycrdt` (MIT; reads the Yjs state), `onnxruntime` (MIT),
  `tokenizers` (Apache-2.0), `numpy` (BSD-3-Clause and others).

## Eval

`backend/rag_eval/`. Everything is synthetic and **written by the same author as the code**.
This is eval 3, of the design above. [PROTOCOL.md](../backend/rag_eval/PROTOCOL.md) was
committed before any new question. Order of commits: protocol, eval questions with their hash,
comparison and floor on calibration, freeze (`FROZEN.sha256`), one run. No question repeats one
from eval 1, eval 2 or the calibration set (checked). Deviations:
[DEVIATIONS.md](../backend/rag_eval/DEVIATIONS.md).

### Floor and model, on the calibration set only (153 questions: 87 answerable, 66 not)

**Criterion, written first:** the highest floor that wrongly refuses at most 5% of answerable
questions (4 of 87). Better model: fewer unanswerable questions reach the model; a tie keeps the
current one.

| | all-MiniLM-L6-v2 | **bge-small-en-v1.5** |
|---|---|---|
| Floor | 0.19 | **0.52** |
| Answerable wrongly refused | 4/87 | 4/87 |
| **Unanswerable reaching the model** | 44/66 | **36/66** |
| Wrong refusals, floor chosen with each workspace held out | 4/87 | 4/87 |
| recall@1 / MRR (reported, used for no choice) | 71/87, 0.897 | 70/87, 0.890 |

bge is kept. The difference is 8 questions of 66, and it was slightly behind on the two
retrieval figures. The calibration workspaces have only 5 or 6 chunks.

**Commit ids:** eval 3 ran before this branch was rebased onto PR #27: frozen at `f9a5cc6`
(rebased as `fc221dd`), results at `33e7a99` (rebased as `dce20f3`). That tree did not contain
PR #27, including its changes to `ratelimit.py`, `middleware.py` and `config.py`, which the
`/ask` route uses. 16 of the 17 frozen files are unchanged since the run and still match
`FROZEN.sha256`. **`app/routers/rag.py` is not: it no longer matches**, because the consent gate
for production was added after the run (and the choice of provider moved into a helper, with
the same result). Nothing in the eval's path changes outside production; the frozen version is
`git show fc221dd:backend/app/routers/rag.py`. `FROZEN.sha256` is left as it was, since it records
what ran. The eval has not been rerun on the rebased code, and `scripts/rag_eval_real.py` names
the files that differ in its first line. The old ids are on the local
branch `rag-mvp-pre-rebase`.

### Eval run (once): 132 questions, 3 new workspaces of 32 chunks each

| Through `/ask`, floor 0.52, **scripted answerer that never abstains** | Result | 95% interval |
|---|---|---|
| **Answerable wrongly refused** (below floor 0, citation check 0) | **0/84** | 0 to 4.4% |
| **Unanswerable that reach the model**, all | **30/48 (62%)** | 48 to 75% |
| near the topics | **27/30 (90%)** | 74 to 97% |
| unrelated | 3/18 (17%) | 6 to 39% |
| Answerable sent with the right chunk | 82/84 (98%) | 92 to 99% |
| Citation accuracy of the script, of 84 answered | 61/84 (73%) | 62 to 81% |
| Leaks | 0 in 396 retrieval checks | |

| Retrieval (n=84) | Result | 95% interval | Picking at random |
|---|---|---|---|
| recall@1 | 72/84 (86%) | 77 to 92% | 3% |
| recall@3 | 79/84 (94%) | 87 to 97% | 9% |
| recall@6 | 82/84 (98%) | 92 to 99% | 19% |
| recall@10 | 82/84 (98%) | 92 to 99% | 31% |
| MRR@20 | 0.909 | | |

How to read it:
- The floor refused no answerable question here and skipped 18 of 48 unanswerable ones: 15 of
  the 18 unrelated ones and 3 of the 30 near ones.
- **Refusing near-topic unanswerable questions now rests almost entirely on the model.** 27 of 30
  reach it. A model that answers one and attaches a real quote passes the citation check (a test
  records this): **the check cannot tell that a quote does not answer the question.** The script
  never abstains, and the run does not record what it did with these. Until a real model has
  been measured, nothing shows it will abstain.
- The citation figure measures the script (it quotes the sentence nearest to the question), not
  how a model would cite.
- Each handbook page is its own file here (to give 30 or more chunks), so file names carry the
  section and page, and chunks are short. Each workspace also has nine filler pages
  ("Background notes") that no question is about. Real documents may retrieve differently.
- Nothing was retuned after the run. Intervals treat questions as independent; they share three
  workspaces, so they are likely too narrow.
- Eval 2's figures are for other questions and workspaces: do not compare them one to one.

```bash
cd backend
uv run python -m rag_eval.run check   # data checks, no model
```

`run` refuses to repeat while `results.json` exists.

### Second eval (history, run on an earlier commit)

**Commit ids:** this branch was rebased onto PR #27 after the run. The run used the first id named, a pre-rebase commit whose tree did not contain PR #27. The id after "rebased as" is the same change replayed on top of it; it is not the tree that ran. The pre-rebase commits are not on GitHub (they are on the local branch `rag-mvp-pre-rebase`).

In [rag_eval/v2/](../backend/rag_eval/v2/README.md): **run at `0a03b59` (rebased as `c73a8c7`); it does not describe
the current code.** The gate itself had to refuse 85% of unanswerable questions: cosine 0.43 with
MiniLM (full-text signals did not earn a place). It wrongly refused **31/63** answerable
questions and refused 32/40 unanswerable ones, on workspaces of 8 to 10 chunks. That is why the
design changed.

### First eval (history, run on an earlier commit)

In [rag_eval/v1/](../backend/rag_eval/v1/README.md): **run on commit `4236fc4` (rebased as `1469dbc`); it does not
describe the current code.** With threshold 0.34, chosen on 24 questions: 11/46 answerable
wrongly refused, 24/30 unanswerable refused, recall@1 35/46, recall@6 46/46, MRR 0.865, citation
accuracy 33/35 (scripted), 0 leaks in 228 checks.

## Smoke test with a real model

`scripts/rag_smoke_real.py` asks five fixed questions with your own key; its top lines say how
to run it. **It has never been run**: tests cover its pass/fail rules, output, key handling,
error handling with stand-ins, and that its questions pass the floor, not its run against the
app or a provider.

**Network settings** (shared with the script below, in `scripts/rag_script_common.py`): it removes every proxy, base-URL and endpoint variable, the provider
families (`ANTHROPIC_*`, `OPENAI_*`, `AZURE_OPENAI_*`, `GOOGLE_*`, `GEMINI_*`, `AWS_*`,
`CLOUD_ML_*`), CA-bundle overrides, `NETRC` and `SSLKEYLOGFILE`; switches proxies off; and
refuses to start unless the real SDK client uses the provider's HTTPS address with no proxy.
So it does not work where a proxy or a private certificate authority is required.
`deploy/inference/smoke_test.py` (the proxy token) now accepts only a loopback `--url`.
These cover those two scripts; the app server itself still follows its environment.

## Measuring a real model

`scripts/rag_eval_real.py` runs the **frozen eval 3 questions** (checked against
`FROZEN_EVAL.sha256`) through the real route with your key, plus the seven injection fixtures,
each in its own workspace. Its top lines say how to run it. Without `--yes` it calls nothing: it
indexes and retrieves locally and prints how many calls it would make and what they would cost.
With `--yes` it needs `--max-calls`, refuses to start if more are needed and never makes one
beyond it. It prints totals with 95% intervals: answerable questions wrongly abstained,
unanswerable ones abstained or **answered anyway with a valid citation**, citation validity
(accepted replies out of those that claimed an answer), and injection fixtures obeyed, in the
raw reply and as shown. The CSV has one row per question and no answer, quote or reply text.

**The command has never been run.** Its steps are tested in pytest with a stub model and the
fake embedder; no provider has been called. "Obeyed" is a marker match fixed in the script
before any reply, so it can miss or over-count. It does not grade whether answers are right.
**Changing the prompt or floor because of its results spends eval 3 as a test.**

## Tests

`backend/tests/test_rag_*.py` and `frontend/src/components/rag/*.test.ts`. The Yjs test states come from the JavaScript
library (`sync/scripts/rag-fixtures.ts`). The tests of the real embedding model are skipped
unless `RAG_TEST_EMBED_DIR` (the bge directory) is set, **so CI does not run them**.

## What was not tested

- **Any real language model** (`rag_eval_real.py` is there to measure it and has not been run):
  answer quality, how often it replies in the required JSON, **how
  often it abstains on text that does not answer the question** (the design now depends on this),
  whether it resists injection, and whether providers honour the
  output limit. `COUNCIL_FAKE` and scripts only. The smoke script has not been run.
- Real provider keys or custom seats end to end.
- In a browser (at an earlier commit; the panel has not changed since): once, by hand-written script in headless Chrome with demo answers (not in CI),
  17 checks passed: the panel follows the viewed workspace, its answers clear on removed
  membership and on a deleted file (about 9 s), and the settings switch for owner and viewer.
  **Not** checked: layout or overlap with editor controls, keyboard and screen reader use,
  other browsers, small screens, the truncation note, switching workspace from the sidebar.
- Docker: the backend image was last built and import-checked at an earlier commit; dependencies
  have not changed since. The Compose stack was not run, and the web image was not built.
- Large workspaces and files (truncation was tested with the limit lowered to 3), many users at
  once, non-English text, concurrent indexing of one file under load, a model call that times out.
- The CI workflow has not run on this branch.
- Since the rebase onto PR #27: the browser check and the Docker image check were not repeated.
