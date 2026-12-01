# Ask the workspace (RAG MVP)

A member asks a question about one workspace and gets a short answer with citations (file and
chunk), or **"not found in this workspace"**. It is an MVP: **no real language model has been
run with it** (see [What was not tested](#what-was-not-tested)).

## Turning it on

```bash
python3 scripts/rag/fetch_embedding_model.py ~/coedit-rag-models/all-MiniLM-L6-v2
# then set RAG_EMBED_DIR to that directory for the API
```

Without `RAG_EMBED_DIR` the "Ask workspace" button is hidden and `/ask` answers 503. If the
setting points at missing files or files whose hashes differ, the button is shown and every
question gets that 503. Then a workspace **owner must switch on hosted answers** for each
workspace (below). In Docker the directory must also be mounted into the `api` container; the
Compose file does not do this yet.

**Migrations `0013` to `0016` run when the API next starts** (like all migrations here). They add
the tables `rag_files`, `rag_chunks` and `rag_usage`, a trigger on `files`, and the column
`workspaces.rag_hosted_answers`. None adds an enum value; each was downgraded and upgraded again
on a test database. Back up first as usual ([RUNNING_THE_SURVEY.md](RUNNING_THE_SURVEY.md)).

## Hosted answers are opt-in

Off for every workspace until its **owner** turns it on in Settings, Workspace tab (or
`PATCH /api/workspaces/{id}/rag-settings`). While off, **no provider and no custom seat is
called**, including a seat that points at a model on your own machine: the server does not try
to tell them apart. It is checked before any work, again just before sending, and again after
the reply (a reply that arrives after it was switched off is dropped; what was already sent
cannot be taken back). `COUNCIL_FAKE=1` demo answers send nothing and work without it.
Embedding is always local. This switch covers "Ask workspace" only, not the council or Fix.

## Cost control

- **Daily cap:** `RAG_DAILY_QUESTIONS` per user (default 50, at least 1), across workspaces, per
  UTC day. A question counts once the server accepts it for processing, **including** one then
  refused for weak evidence or whose model call fails. Requests refused for setup reasons (no
  key, hosted answers off, no price, search not configured, per-minute limit) do not count.
  Concurrent questions cannot pass the cap together (a per-user database lock).
- **Output:** `RAG_MAX_OUTPUT_TOKENS` (default 700, 100 to 2000) is passed to the provider. It
  relies on the provider honouring it.
- **Usage:** one `rag_usage` row per counted question: user, workspace, provider, model, tokens,
  cost, and the safe error text if the call failed. **No question or answer text.** Cost uses the
  council's price table, and as in the council **a model without a price is not called**. Council
  spend is stored per council run (`council_steps`), whose rows need a run and a one-way enum,
  so this is a separate table with the same spend fields. There is no screen or API to read it.
  A failed or abandoned call records zero cost even if the provider billed it. There is no
  per-question or daily money cap.
- 10 questions per user per minute (in memory, per API process), as before.

### Rebasing the migrations

| File | `revision` | `down_revision` | What it adds |
|---|---|---|---|
| `0013_rag.py` | `0013` | `0012` | `rag_files`, `rag_chunks`, trigger on `files` |
| `0014_rag_usage.py` | `0014` | `0013` | `rag_usage` |
| `0015_rag_truncated.py` | `0015` | `0014` | `rag_files.truncated` |
| `0016_rag_hosted_optin.py` | `0016` | `0015` | `workspaces.rag_hosted_answers` |

**Collision:** branch `deploy-vm` (at `dc84e4f`) has `0013_fix_consents.py` with `revision =
"0013"`, `down_revision = "0012"` (it creates `fix_consents`). `origin/main` and the other
branches have nothing above `0012`. Nothing is renumbered yet.

The four are one chain with a single link to the outside: the first one's `down_revision`.
If `deploy-vm` lands first, give these four new ids (for example `0014` to `0017`), point the
first at `deploy-vm`'s id, and rename the files and `Revision ID:` headers to match. Only these
four files and this table name the ids; no application code does. `tests/test_migration_chain.py`
fails on a duplicate id, a branch or a second head. A database that already ran one side's
`0013` records only the id, so check any such database before upgrading it: Alembic would
treat the other `0013` as applied.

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

Two kinds of refusal come before and after the model:
1. If no retrieved chunk reaches cosine similarity **0.43**, no model is called. **This refuses
   many answerable questions** (see [Eval](#eval)).
2. The reply is refused unless it is JSON that cites sources it was given, with quotes found in
   them (case and spacing ignored, 8 characters or the whole chunk), and has no link that the
   cited chunks lack.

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

`sentence-transformers/all-MiniLM-L6-v2`, revision `1110a243`, ONNX file, CPU only, 384
dimensions, inputs cut at 256 word pieces. English.

- **Licence: Apache-2.0**, as declared in the model card's metadata at that revision. The
  repository has no separate LICENSE file.
- **Training data:** the card lists several datasets, MS MARCO among them. Microsoft's MS MARCO
  page says those datasets are "intended for non-commercial research purposes only". That is a
  term on the data, not a licence term on the published weights; **get advice before commercial
  use**. The other listed datasets' terms were not checked.
- The weights are not in the repository. The fetch script and the loader check pinned SHA-256
  hashes.
- New direct dependencies: `pycrdt` (MIT; reads the Yjs state), `onnxruntime` (MIT),
  `tokenizers` (Apache-2.0), `numpy` (BSD-3-Clause and others).

## Eval

`backend/rag_eval/`. The rules for choosing the refuse/answer threshold are in
[PROTOCOL.md](../backend/rag_eval/PROTOCOL.md), committed before any new question was written.
**Criterion:** fewest wrongly refused answerable questions, subject to refusing at least 85% of
unanswerable ones. Order of commits: protocol, eval questions with their hash, calibration set,
calibration result, freeze (`FROZEN.sha256`), one run. Everything is synthetic and **written by
the same author as the code**; no question repeats one from the first eval (checked).

### Calibration: 153 questions (87 answerable, 66 unanswerable), 6 workspaces, 35 chunks

Four rule families: **A** cosine only; **B** cosine plus weighted `ts_rank_cd`; **C** cosine
plus weighted word coverage; **D** cosine or coverage. Each workspace held out in turn:

| Held out | Wrongly refused answerable | Unanswerable refused |
|---|---|---|
| **A** | 51/87 | **56/66 (84.8%)** |
| B | 46/87 | 53/66 (80.3%) |
| C | 50/87 | 53/66 (80.3%) |
| D | 52/87 | 55/66 (83.3%) |

**No family reached 85% held out**, so the protocol's fallback applied: the most unanswerable
refused. That is **cosine only, threshold 0.43** (fitted on all: 52/87 wrong, 57/66 refused).
**The full-text score does not take part in the gate.** B had fewer wrong refusals but also
refused fewer unanswerable questions, so the two rows are not like for like; fitted on all data
(optimistic), B's fewest wrong refusals were 42 against A's 47 at 80% refusal, and equal (52) at
85%. These data do not show a useful gain from it.

The cost of refusing more, family A fitted on all calibration questions:

| Unanswerable refused at least | 60% | 70% | 80% | 85% | 90% | 95% |
|---|---|---|---|---|---|---|
| Fewest answerable wrongly refused, of 87 | 27 | 37 | 47 | 52 | 56 | 60 |

### Eval run (once): 103 questions, 4 other workspaces, 35 chunks (10, 9, 8, 8)

| Through `/ask`, rule 0.43, **scripted answerer, not a model** | Result | 95% interval |
|---|---|---|
| **Answerable wrongly refused** | **31/63 (49%)** | 37 to 61% |
| Unanswerable refused, all (target was 85%) | **32/40 (80%)** | 65 to 90% |
| near the topics | 16/24 (67%) | 47 to 82% |
| unrelated | 16/16 (100%) | 81 to 100% |
| Citation accuracy, of 32 answered | 27/32 (84%) | 68 to 93% |
| Leaks | 0 in 412 retrieval checks | |

| Retrieval (n=63) | Result | Picking at random |
|---|---|---|
| recall@1 | 49/63 (78%) | 12% |
| recall@3 | 60/63 (95%) | 35% |
| recall@6 | 63/63 (100%) | 69% |
| MRR@20 | 0.858 | |

**A deviation not listed in PROTOCOL.md** (which still says "None yet" and is now a frozen
file): its second secondary measure, all eval documents in one workspace, was added after the
protocol's first commit, in `ca59000` together with the eval questions. That was before any
calibration, and it was used for no decision.

**Comparisons declared before calibration, used for no choice** (gate only):

| Same 103 questions | Answerable wrongly refused | Unanswerable refused |
|---|---|---|
| Chosen rule, cosine 0.43 | 31/63 | 32/40 |
| The first eval's rule, cosine 0.34 | 11/63 | 28/40 |
| Cosine 0.43, all eval documents in one workspace (35 chunks) | 30/63 | 31/40 |

How to read it:
- **The gate as chosen is not good enough to use as it is.** It refuses about half of the
  answerable questions, although retrieval had the right chunk in the top 6 for all of them, and
  it still missed the 85% target on the eval set.
- On these questions 0.34 refused 20 fewer answerable questions at the price of 4 more
  unanswerable ones reaching the model. **The code was not changed after seeing this**: choosing
  a threshold from the eval questions would spend them as a test. Changing the target (for
  example, letting the model handle near-topic refusals, which is not measured) is a product
  decision, to be followed by a new frozen set.
- Neither similarity nor the full-text signals separate near-topic unanswerable questions from
  answerable ones well here. Another signal (a cross-encoder reranker, or asking the model) is
  untested.
- The workspaces are tiny (about 6 chunks each in calibration, 8 to 10 in the eval), so recall
  says little, and the threshold may behave differently on real workspaces. The one-workspace
  comparison only reaches 35 chunks.
- Intervals treat questions as independent; they share workspaces, so they are likely too narrow.

```bash
cd backend
uv run python -m rag_eval.run check   # data checks, no model
```

`run` refuses to repeat while `results.json` exists.

### First eval (history, run on an earlier commit)

In [rag_eval/v1/](../backend/rag_eval/v1/README.md): **run on commit `4236fc4`; it does not
describe the current code.** With threshold 0.34, chosen on 24 questions: 11/46 answerable
wrongly refused, 24/30 unanswerable refused, recall@1 35/46, recall@6 46/46, MRR 0.865, citation
accuracy 33/35 (scripted), 0 leaks in 228 checks.

## Smoke test with a real model

`scripts/rag_smoke_real.py` asks five fixed questions with your own key; its top lines say how
to run it. **It has never been run**: tests cover its pass/fail rules, output, key handling and
error handling with stand-ins, and that its questions pass the threshold, not its run against
the app or a provider. With a gate this strict, test your own questions too.

## Tests

`backend/tests/test_rag_*.py` and `frontend/src/components/rag/*.test.ts`. The Yjs test states come from the JavaScript
library (`sync/scripts/rag-fixtures.ts`). The tests of the real embedding model are skipped
unless `RAG_TEST_EMBED_DIR` is set, **so CI does not run them**.

## What was not tested

- **Any real language model:** answer quality, how often it replies in the required JSON, how
  often it says "not found", whether it resists injection, and whether providers honour the
  output limit. `COUNCIL_FAKE` and scripts only. The smoke script has not been run.
- Real provider keys or custom seats end to end.
- In a browser: once, by hand-written script in headless Chrome with demo answers (not in CI),
  17 checks passed: the panel follows the viewed workspace, its answers clear on removed
  membership and on a deleted file (about 9 s), and the settings switch for owner and viewer.
  **Not** checked: layout or overlap with editor controls, keyboard and screen reader use,
  other browsers, small screens, the truncation note, switching workspace from the sidebar.
- Docker: the backend image was built with this branch's code and `app.main` and the embedder
  module imported in it (Python 3.12.16). The Compose stack was not run, no model was loaded in a
  container, and the web image was not built.
- Large workspaces and files (truncation was tested with the limit lowered to 3), many users at
  once, non-English text, concurrent indexing of one file under load, a model call that times out.
- The CI workflow has not run on this branch.
