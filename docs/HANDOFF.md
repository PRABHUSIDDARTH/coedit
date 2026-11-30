# Handoff: docLM v3 and the draft pull request

**State (2026-11-30): v3 is trained and evaluated. Verdict under the pre-registered rule: ADOPT. v3 is not served: the app and the model server still use v2. On CPU, Q4_K_M failed its gate (NO-GO); a later diagnostic passed Q8_0 on the same checks.**

Read [doclm/V3_REPORT.md](doclm/V3_REPORT.md) before repeating the verdict: the gain on truly-unseen kinds rests mostly on four documents of one kind, and eval2's unseen kinds went the other way. CPU results: [doclm/CPU_SERVING.md](doclm/CPU_SERVING.md).

## Branches and the pull request (2026-11-30)

- `docllm-feature` and `docllm-v3` are **the same commit, and both are pushed**. `docllm-feature` is the submission branch. The head is the commit that holds this version of the file or a later one: confirm with `git ls-remote origin`. The last **code** change is `5c7b5a5`; commits after it change documents only.
- `main` is at `9cdb900` on GitHub and was not pushed to. The local `main` branch is older and was left alone.
- A pull request from `docllm-feature` into `main` is **prepared but not opened**. Its body is `~/PR_DESCRIPTION.md`, outside the repositories. The owner opens it: `gh pr create --draft --repo PRABHUSIDDARTH/coedit --base main --head docllm-feature --body-file ~/PR_DESCRIPTION.md` with a title.
- After it is merged, a follow-up commit should update the note in `launch-site/README.md` that says Fix mistakes is not yet on `main`.
- `docllm-v3` keeps the pre-registration commit 97517c1 (`docllm-feature` was merged into it with a merge commit, not rebased).

## Survey run status

- A run can be stored as `done` with files missing: a failed contracts stage does not end it, without a valid OpenAPI file no `ARCHITECTURE.md` is written, and the end of the run sets `done`. This is deliberate and tested. "Partial" is **worked out when the run is read** (`resume_point` in `council/survey/job.py`), so the rest can be resumed.
- Since `5c7b5a5`, a run missing only `PRD.md` also counts as partial.
- From the code, the run's own view shows "Partial: failed at …". **Not checked in a browser.** The earlier-runs list, the survey card heading and the stage ticks **still say done** ([BETA_TASKS.md](BETA_TASKS.md), task g).

## The running app does NOT have the PRD fix

The api container's image was built on 2026-11-29 at 19:20, before `5c7b5a5`, and the running code does not contain the change (checked 2026-11-30). Containers were not rebuilt or recreated. Until the owner rebuilds the api image, a run missing only `PRD.md` shows as done there.

## Warning: what resuming can cost once the fix is deployed

From the code; **not tried** on the real database.

- A partial run that is also missing `PRD.md` now **redoes synthesis** as well. This includes the existing partial run of 2026-11-29 04:46 UTC: before, it would have redone only the contracts and the architecture. A run that is complete except for the PRD will now offer "Resume from synthesis".
- A re-run needs at least two seats, one of them with the run's synthesis seat name (`local-a` for the 04:46 run).
- Stored drafts are reused only if the supplied seat names include all those that wrote them (`local-a` and `local-b` there). Otherwise **drafts and critiques are redone too**. Reuse goes by name, not by the model behind it.
- With `COUNCIL_ALLOW_LOCAL_PROVIDERS=0` (the current setting) local servers are refused, so a re-run needs reachable cloud providers: **that can cost money** and counts against the run's token and spend caps.
- A re-run that reaches synthesis adds new copies of the files to the folder; older copies stay.


## Open decisions (the owner's)

1. Whether to serve v3 instead of v2. Not done, and not to be done without explicit approval. The unquantized adapter is what was adopted: `~/doclm-runs/v3-lora/adapter`.
2. How to serve a public beta: three options in [doclm/CPU_SERVING.md](doclm/CPU_SERVING.md); the tasks needed first are in [BETA_TASKS.md](BETA_TASKS.md). Any further CPU gate needs a new or unused set, **not eval3** (used three times).
3. Open the draft pull request, or not. Check package licences before publishing anything derived from the new text.
4. When to delete the GGUF files (kept until the owner says).
5. Whether to rebuild the api image to get the PRD fix (read the resume-cost warning first).
6. GitHub security items are waiting for the owner; no alert has been dismissed. Details were given to the owner directly and are not repeated here, because this repository is public.

## What happened

| Step | Result |
|---|---|
| dev3 smoke test, four adapters, real weights | pass (176/176 on every check) |
| Training, one run (variant not triggered) | 1,113 s; torch peak 6,321 MiB allocated; whole-GPU sampled peak 7,346 MiB |
| eval2 gate, eval3, held-out | eval2 means reproduced; all five criteria pass: ADOPT |
| Merged export `~/doclm-models/docLM-v3-merged` | 174/176 dev3 replies identical to the adapter |
| GGUF Q4_K_M | built on the second attempt: the first conversion failed on the merged export's tokenizer config (fix in CPU_SERVING.md) |
| CPU gate, Q4_K_M | NO-GO: 0.6976 against 0.7533 unquantized |
| CPU diagnostic | no tokenizer, template or settings fault found; dev3 does not show the Q4_K_M drop; Q8_0 on eval3 0.7525, same checks pass |

The "B1–B4" steps of an earlier kickoff were not found in the transcripts or branches searched.

## Where things are (none of it committed)

- Data: `~/doclm-data/v3/` (do not print eval3). Label check sheet, not recorded as done: `~/doclm-data/v3/eval3_review.csv`.
- Runs: `~/doclm-runs/v3-lora/`, `v3-eval/`, `v3-smoke/`, `v3-cpu-gate/`, log `v3-run.log`.
- llama.cpp, its venv and the GGUF files: `~/doclm-llamacpp/` (bf16, F16, Q8_0, Q6_K, Q5_K_M, Q4_K_M, about 28 GB; can be rebuilt). Diagnostic scripts, replies and logs: `~/doclm-llamacpp/diag/`. eval3 confirmation: `~/doclm-runs/v3-cpu-diag/`.
- Downloaded packages: `~/doclm-data/v3-debs/` was **deleted** on 2026-11-30. A list of the 2,400 `.deb` files (name and version in the file name, with SHA-256) is in `~/doclm-data/v3/v3-debs.manifest.sha256`, and a listing of the deleted tree in `v3-debs.listing.txt`. Rebuilding the pool means downloading those versions again, if the archive still has them. `~/doclm-data/v3-probe-installed/` is an unused early probe.
- In this worktree, untracked and gitignored: `.env` (link to the main checkout's), `docker-compose.override.yml` (a copy), `node_modules`, `backend/.venv`. This directory drives the same Compose project as the main checkout: keep the override here.

## The demo stack (main checkout, `docllm-feature`)

- v2 model server restarted with the recorded command; PID in `~/coedit-backups/doclm-server.pid`, log `doclm-server.log`. Live adapter and merged export match the backup hashes.
- `COUNCIL_ALLOW_LOCAL_PROVIDERS=0` since 2026-11-30 (earlier `.env` saved as `~/coedit-backups/env-before-providers-off-*.backup`). Checked: Fix works; a run with a local seat is refused with 422. So a survey cannot start with local seats only.
- Published ports are on 127.0.0.1 only, through the gitignored `docker-compose.override.yml`.

## Gates

Plain `make test` and `make lint` pass, in this worktree too (867 backend, 22 sync and 203 frontend tests on 2026-11-30). There are no CI workflow files yet. `make test` runs `docker compose up -d db` and the Compose project name is fixed, so from a second checkout it acts on the same database container; with the database already running, use `make -o db test`. Backend tests ignore app settings in `.env` (e82979a). An earlier version of this file blamed two settings for 7 failing tests; only `COUNCIL_ALLOW_LOCAL_PROVIDERS` caused them.

## About the data

- train3 got 328 newly-seen documents, not 500; `missing_to` has 12 training errors.
- eval3's newly-seen group is mostly one kind: `modal_form` is in 20 of its 35 documents.
- eval3's clean documents are noisy (at least 3 of 10 checked hold the author's own mistakes).
- eval3 labels: Claude read 40 of the 150 rows (all gold edits on the 30 errored ones were correct); the other 110 were not read.
- Mostly man pages, like v2's data; injected errors only.
