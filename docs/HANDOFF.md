# Handoff: docLM v3

**State (2026-11-30): v3 is trained and evaluated. Verdict under the pre-registered rule: ADOPT. v3 is not served: the app and the model server still use v2. On CPU, Q4_K_M failed its gate (NO-GO); a later diagnostic passed Q8_0 on the same checks.**

Read [doclm/V3_REPORT.md](doclm/V3_REPORT.md) before repeating the verdict: the gain on truly-unseen kinds rests mostly on four documents of one kind, and eval2's unseen kinds went the other way. CPU results: [doclm/CPU_SERVING.md](doclm/CPU_SERVING.md).

Branch `docllm-v3` (pre-registration 97517c1; `docllm-feature` merged in with a merge commit, not rebased). `docllm-v3` pushed up to e6af568 on 2026-11-30 at the owner's instruction (`docllm-feature` up to b80ea09); **later commits are not pushed.** On 2026-11-30 `docllm-v3` contained every `docllm-feature` commit, and the local `docllm-feature` was to be fast-forwarded to it. A dry-run merge of origin/main (9cdb900) had no conflicts.

## Open decisions (the owner's)

1. Whether to serve v3 instead of v2. Not done, and not to be done without explicit approval. The unquantized adapter is what was adopted: `~/doclm-runs/v3-lora/adapter`.
2. How to serve a public beta: three options in [doclm/CPU_SERVING.md](doclm/CPU_SERVING.md); the tasks needed first are in [BETA_TASKS.md](BETA_TASKS.md). Any further CPU gate needs a new or unused set, **not eval3** (used three times).
3. Push the commits after e6af568, and the fast-forwarded `docllm-feature`, or not. Check package licences before publishing anything derived from the new text.
4. When to delete the GGUF files (kept until the owner says).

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

Plain `make test` and `make lint` pass, in this worktree too. Backend tests ignore app settings in `.env` (e82979a). An earlier version of this file blamed two settings for 7 failing tests; only `COUNCIL_ALLOW_LOCAL_PROVIDERS` caused them.

## About the data

- train3 got 328 newly-seen documents, not 500; `missing_to` has 12 training errors.
- eval3's newly-seen group is mostly one kind: `modal_form` is in 20 of its 35 documents.
- eval3's clean documents are noisy (at least 3 of 10 checked hold the author's own mistakes).
- eval3 labels: Claude read 40 of the 150 rows (all gold edits on the 30 errored ones were correct); the other 110 were not read.
- Mostly man pages, like v2's data; injected errors only.
