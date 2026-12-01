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
question gets that 503. The panel is on every signed-in page and starts on your **first**
workspace, not the one you are viewing: pick another in its list. In Docker the directory must also be mounted into the
`api` container; the Compose file does not do this yet.

**Migration `0013` runs when the API next starts** (like all migrations here). It creates two
tables and a trigger on `files`, adds no enum values, and `alembic downgrade 0012` removes it.
It was run down and up on a test database. Back up first as usual
([RUNNING_THE_SURVEY.md](RUNNING_THE_SURVEY.md)).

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
- The panel keeps its history in memory only. Answers already on screen stay there after access
  is removed, until the page is left or the next question is refused with an error.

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
so the newest typing may not be there yet. At most 1,000 chunks per file; the rest is dropped
without notice.

Retrieval fuses two rankings by reciprocal rank: PostgreSQL full text (any question word, English
stemming) and cosine similarity, computed in SQL over `real[]` columns. No pgvector and no vector
index: **every readable chunk of the workspace is scored for every question**. This has not been
measured beyond a few dozen chunks.

## Answers

The caller's own saved provider key is used, through the council's adapters; docLM is not used.
Without a key the request is refused: canned "demo" seats answer only with `COUNCIL_FAKE=1`, and
are labelled. Owners may name an OpenAI-compatible seat in the API (`seat`); the panel cannot.
10 questions per user per minute. **Unlike the council, a model with no listed price is not refused, no token
or cost cap applies and spend is not recorded**: each
question is one call with at most 6 chunks and 700 output tokens.

Two kinds of refusal come before and after the model:
1. If no retrieved chunk reaches cosine similarity 0.34, no model is called.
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

`backend/rag_eval/`. Three made-up workspaces (41 chunks: 15, 12 and 14), 46 answerable and 30
unanswerable questions (18 near the workspace's topics, 12 unrelated). **The same author wrote
the code, the documents and the questions.** The threshold was chosen on a separate calibration
workspace (5 chunks, 24 questions) by a rule written down beforehand. Questions, corpus, runner
and retrieval code were hashed in `FROZEN.sha256` and committed (`4236fc4`) before the first and
only run. Filler documents were added **before** that, because the first draft had about 8 chunks
per workspace.

| Retrieval (answerable, n=46) | Result | Picking chunks at random |
|---|---|---|
| recall@1 | 35/46 (0.76) | 0.07 |
| recall@3 | 44/46 (0.96) | 0.22 |
| recall@6 (what a model is sent) | 46/46 (1.00) | 0.44 |
| recall@10 | 46/46 (1.00) | 0.74 |
| MRR@20 | 0.865 | |

| Through `/ask`, with a **scripted answerer, not a model** | Result |
|---|---|
| Citation accuracy (cited the right chunk, of those answered) | 33/35 |
| **Answerable questions wrongly refused by the threshold** | **11/46 (24%)** |
| Unanswerable refused, all | 24/30 |
| Unanswerable refused, near the topics | 12/18 |
| Unanswerable refused, unrelated | 12/12 |
| Leaks (retrieval as each workspace's user and as the others', and cited files) | 0 in 228 retrieval checks |

How to read it:
- **The threshold is badly calibrated: it refuses about one answerable question in four**, though
  retrieval had the right chunk in the top 6 for all of them. The calibration set was too small.
  It has not been retuned, because tuning on these questions would make them useless as a test.
  A possible cause, not tested: the gate looks only at the best cosine similarity and ignores the
  full-text score retrieval already computes.
  Next step: a larger calibration set, then a **new** frozen test set.
- The threshold alone let 6 of 18 near-topic unanswerable questions through. Refusing those
  depends on the model, which was not measured.
- Small corpus: these recall figures will not carry over to large workspaces.
- The scripted answerer quotes the retrieved sentence closest to the question. Citation accuracy
  therefore measures retrieval and the citation checks, **not a model's citing**.
- Timings (1.6 s indexing, 0.06 s median per question without a model) are from one desktop.

**After the run**, `app/rag/index.py` changed in one path (a file deleted during indexing), so
`run` now refuses until re-frozen. The results are those of `4236fc4`.

```bash
cd backend
uv run python -m rag_eval.run check      # gold phrases name exactly one chunk
RAG_EMBED_DIR=… RAG_EVAL_DATABASE_URL=postgresql+asyncpg://…/name_eval uv run python -m rag_eval.run run
```

Use a throwaway database server: the runner creates the database and adds users to it.

## Tests

`backend/tests/test_rag_{extract,permissions,answers,embedder}.py` and
`frontend/src/components/rag/ask-view.test.ts`. The Yjs test states come from the JavaScript
library (`sync/scripts/rag-fixtures.ts`). The tests of the real embedding model are skipped
unless `RAG_TEST_EMBED_DIR` is set, **so CI does not run them**.

## What was not tested

- **Any real language model:** answer quality, how often it replies in the required JSON, how
  often it says "not found", and whether it resists injection. `COUNCIL_FAKE` and scripts only.
- Real provider keys or custom seats end to end.
- The panel in a browser (layout, overlap with editor controls, keyboard and screen reader use).
  It was type-checked, linted, built and tested by server rendering.
- Docker: the backend image was built and `app.main` and the embedder module imported in it
  (Python 3.12.16). The Compose stack was not run with these changes, no model was loaded in a
  container, and the web image was not built.
- Large workspaces, large files, many users at once, and non-English text.
- Concurrent indexing of the same file under load (the row lock is not exercised by a test).
- A model call that times out.
