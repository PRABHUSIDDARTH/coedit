# Handoff: docLM v3

**State (2026-11-29): data is built and frozen; v3 is NOT trained and NOT evaluated. There is no verdict. v2 stays, and nothing about the demo changed.**

Branch `docllm-v3`, from `docllm-feature` (64575d5). Not pushed.

## What blocks the rest

The v2 server (`serve_doclm.py`, PID 1439616) was still running and holds about 10.5 of 12 GB of GPU memory. Stopping it was denied by Claude Code's auto-mode permission check, so it was left running.

## To finish

Or, in the Claude Code session: type `! kill 1439616`, then say "continue"; Claude runs steps 2 to 4 (and C5 only on ADOPT).

1. Stop the v2 server yourself when it is not needed: `kill 1439616` (check the PID with `pgrep -af serve_doclm`).
2. `bash scripts/doclm/run_v3_gpu.sh` — trains v3 (330 steps; v2's 250 steps took 854.6 s), runs the one variant only if its registered trigger fires, evaluates eval2 first (it stops before eval3 unless base, v1c and v2 reproduce), then eval3 and held-out once, and prints the verdict. Outputs: `~/doclm-runs/v3-lora/`, `~/doclm-runs/v3-eval/`.
3. Restart the v2 server, from the repo root:
   ```
   nohup /home/psTech/doclm-env/bin/python scripts/doclm/serve_doclm.py --model-path /home/psTech/doclm-models/Phi-4-mini-instruct --adapter /home/psTech/doclm-runs/v2-lora/adapter --host 127.0.0.1 --host 172.17.0.1 --allow-client 172.19.0.0/16 >> ~/coedit-backups/doclm-server.log 2>&1 &
   ```
   Check: `curl -s http://127.0.0.1:8009/health`.
4. Then replace the interim `docs/doclm/V3_REPORT.md` with results from the three `REPORT.txt` files and `VERDICT.txt`. C5 only if the verdict is ADOPT. Do not switch serving or the app to v3 without explicit approval.

Do not edit any `scripts/doclm/*.py` between training and evaluation without committing: the evaluation refuses uncommitted scripts.

## Done

| Step | Result |
|---|---|
| C0 | v2 adapter and merged export copied to `~/doclm-backup/v2-2026-11-29/` (read-only, sha256 in V3_PLAN.md) |
| C1 | Pre-registration committed before any dataset (97517c1); four logged changes |
| C2 | 10 new kinds; eval3 (150 docs, 45 clean, 35 per kind group) frozen, hashes in `EVAL3_HASH.txt`; train3 2,628 rows (904 empty); dev3 176 rows |
| C3/C4 tooling | `run_v3_gpu.sh`, `eval3_run.py` (tested end to end with a fake model, never with a real one) |

Data is in `~/doclm-data/v3/`. Your label check sheet is `~/doclm-data/v3/eval3_review.csv`. Downloaded packages are in `~/doclm-data/v3-debs/` (2.6 GB, can be deleted). `~/doclm-data/v3-probe-installed/` is an unused early pool probe.

## Read before trusting a v3 result

- train3 got 328 newly-seen documents, not 500; `missing_to` has only 12 training errors.
- eval3's newly-seen group is mostly one kind: 20 of its 35 documents contain `modal_form`.
- eval3's clean documents are noisy: at least 3 of 10 checked had the author's own mistakes, so spurious rates are likely overstated for every model.
- eval3 labels: Claude checked 40 rows (30 errored all correct). The other 120 were not read. Your check is still open.
- eval3 is mostly man pages, like v2's data. It does not test a new kind of text.

## Gates on this machine

`make test` and `make lint` do not pass here as written: `pnpm` is not installed, and 7 SSRF tests fail because the repo's `.env` (demo settings) sets `COUNCIL_ALLOW_LOCAL_PROVIDERS` and `COUNCIL_PROVIDER_PRESETS`. Each commit was gated on the same steps with those two set to false/empty for pytest only, and the frontend tools run from `node_modules/.bin`, plus the docLM unit tests and ruff. `.env` was not edited.

## C5 prerequisites not present

No llama.cpp or GGUF tooling was found on disk, and no earlier "CPU gate" script or record was found in the branches searched.
