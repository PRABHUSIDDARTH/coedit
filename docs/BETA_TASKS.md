# Tasks before any public beta (Fix mistakes and docLM)

Written 2026-11-30 from the code on `docllm-v3`; statuses updated the same day for the work on `docllm-beta`. **No task that needs a screen change is finished.** "Done in code" means tests pass on that branch, not that anything is deployed. File lists under "Still to do" are the likely ones, not promises. Effort is a **rough estimate** in working days for one developer who knows the code, without review or deployment time.

Tasks a to f cover Fix and its inference service; g is a founder-survey display gap. It is **not a full launch checklist** for Coedit. Serving options are compared in [doclm/CPU_SERVING.md](doclm/CPU_SERVING.md#deployment-options-for-a-public-beta).

| Task | Status on `docllm-beta` | Rough effort for the whole task | Needed |
|---|---|---|---|
| a. Model allow-list in Fix's reply check | **Done in code** | 0.5 to 1 day | before serving anything not named `docLM-v2` |
| b. Consent before the fallback | **Server done; no consent button** | 2 to 3 days | before any beta with `DOCLM_FALLBACK` set |
| c. Which model answered, and where | **API done; screen not changed** | 1 day (with b) | before any beta |
| d. Short selections | Not started | 3 to 5 days | for the CPU option |
| e. Protect the inference service | **Partly: proxy built and tried on loopback. Coedit cannot use it yet** | 3 to 5 days | before the service is reachable by anything but one trusted machine |
| f. A fourth frozen eval set | Not started | 4 to 7 days, much of it label review | before any further model decision |
| g. Show "partial" wherever a survey run's status appears | **API done; screens not changed** | 0.5 to 1 day | before any beta that includes the survey |

## a. Accept a model allow-list in Fix's reply check

**Done in code:**
- Fix accepts `docLM-v2`, `docLM-v3` and the exact names in `DOCLM_EXTRA_MODELS`. Wildcards, paths and the base model's name stop the app at startup. The survey still accepts only the base model.
- `serve_doclm.py` reports `--adapter-name` (default `docLM-v2`). It refuses to start when a version in the adapter's last two folder names disagrees with it.
- llama-server `--alias` is documented in [CPU_SERVING.md](doclm/CPU_SERVING.md#model-names).
- Coedit's own Fix request was tried against llama-server (`docLM-v3-Q8_0`): a short invented text was accepted and parsed.

**Limits and still to do:**
- A name is **only what the operator configured**; the folder check compares names, not weights. Record the model file's SHA-256 with any deployment.
- Only list builds that have passed a gate. Q4_K_M has not.
- The running v2 server and app containers are from before this change.

## b. Explicit consent for each request before the fallback

**Done (server):**
- `FixIn.allow_fallback`, a real boolean, default false. The provider is called only if `DOCLM_FALLBACK` names one **and** the request carries it. Without it the user's key is not even read.
- Consent covers one request; nothing is stored.
- Error replies from the model step carry `code` (`fallback_consent_required`, `fallback_no_key`, `fallback_failed`, `doclm_unavailable`, `bad_reply`), `data_left_system` and `backend`. `detail` is still a string, which the current panel shows.
- The log line records `consent=` and `left_system=`.

**The editor sends no flag, so from the app the fallback never runs.** An operator who relied on the automatic fallback now gets errors.

**Still to do:**
- The panel's notice, **before anything is sent** (up to the first 4,000 characters will go to that provider, using the user's own key, possibly at their cost), and a button whose request alone carries consent. Not on "Check again" or "Try again".
- Do not offer it to a user without a saved key. **The consent-required reply does not say whether there is one**, and names the provider only inside `detail`: the panel will need both as fields.

**Files:** `backend/app/routers/fix.py`, `routers/council.py`, `frontend/src/api/fix.ts` and `client.ts` (error code), `components/editors/doc/use-fix.ts`, `fix-panel.tsx`.

**Tests:** frontend: `fix-panel.test.ts` shows the notice naming the provider; the first request and every retry send no consent. Check by hand in a browser.

## c. Show which model answered

**Done (API):** replies carry `backend` (`docLM` or the provider's name) and `data_left_system`, next to `model`. Both describe the fallback provider only: **the `DOCLM_URL` server counts as part of the system wherever it runs**, so a hosted one is not reported as data leaving.

**Today on screen, unchanged:** `fix-panel.tsx` shows "Suggested by {model}. Check each one…" with the raw string, and does not say when the text went to a provider.

**Still to do:**
- A readable label, for example "docLM-v2 (this server)" or "claude-sonnet-5-5 from Anthropic (your text was sent there)". Plain text, limited length, shown also when there are no suggestions.
- Decide how to describe a `DOCLM_URL` that is a hosted service.

**Files:** `frontend/src/api/fix.ts`, `use-fix.ts`, `fix-panel.tsx`.

**Tests:** `fix-panel.test.ts` (both labels, a very long name).

## d. Short-selection support for CPU

**Also found on 2026-11-30:** a reply is capped at 512 tokens, and a cut-off reply is invalid JSON, so **a text with many errors gets no suggestions at all** (an invented 500-word text with 33 planted errors, [CPU_SERVING.md](doclm/CPU_SERVING.md#the-inference-proxy)). Shorter requests make this rarer; also decide what the user is told.

**Today:** `use-fix.ts` sends the whole document (`textMap(editor.state.doc).text`); the API checks the first 4,000 characters (`fix.MAX_CHARS`).

**Do:**
- Send the selected text. Snap the selection to whole sentences or lines, because the model was trained on whole paragraphs and its "sentence N" hint is counted in the text it receives.
- **Placement is the hard part.** Positions come back relative to the text sent. Anchors must be built from the **full** document text with the selection's offset; anchors built from the selection alone could match the same words elsewhere. The stale-reply check, which compares the whole document, must allow for this too.
- Say what is checked, and what to do with no selection or one that is too long.
- A server-side limit, as a setting, that the editor reads from the config. **Refuse** an oversized request rather than silently checking its start.
- **Pick the limit from measurements** on the target machine, with room under the 60 s timeout for the longest allowed reply, 512 tokens. Only one invented 500-word document has been timed.

**Files:** `frontend/src/lib/fix.ts`, `lib/fix-anchor.ts`, `components/editors/doc/use-fix.ts`, `doc-editor.tsx`, `fix-panel.tsx`, `api/council.ts`; `backend/app/council/fix.py`, `routers/fix.py`, `routers/council.py`, `config.py`.

**Tests:** `fix.test.ts` and `fix-anchor.test.ts` (offsets; words repeated outside the selection; emoji and other two-unit characters; hard breaks; edits by another user during the check), `fix-panel.test.ts`, `test_fix.py` and `test_fix_matching.py` (limit, refusal). Two browser windows by hand. The editor changes include frontend presentation files.

## e. Protect the inference service

**Done:** [deploy/inference/](../deploy/inference/README.md), an nginx proxy: bearer token on the chat route, open health check, 64 KB body cap, per-address rate limit, IP allow-list, no other route, its own Compose project. Smoke-tested on one machine's loopback in front of llama-server on CPU ([results](doclm/CPU_SERVING.md#the-inference-proxy)). It is applied to no running stack.

**What each server does on its own** (the proxy adds to this only where it stands in front):

| Protection | `serve_doclm.py` | llama-server |
|---|---|---|
| Listens on loopback by default | yes; refuses `0.0.0.0` and public addresses | yes (as run here) |
| IP allow-list | yes, private ranges only (`--allow-client`) | no such option found in `--help` |
| Bearer token | **no** | `--api-key`, `--api-key-file`. Tested: no key or a wrong key gets 401 on chat, and no key gets 401 on `/v1/models`, `/props`, `/slots`, `/tokenize` |
| Request-size cap | **no**: reads whatever `Content-Length` says | none found in `--help` |
| Reply-length cap | **no**: any `max_tokens` is accepted | not checked |
| Read/write timeout | **no** | `--timeout` (default 3600 s) |
| Rate limit | **no** (one generation at a time, unlimited waiting) | none found in `--help` |
| Health check | `/health`: status and model names | `/health`: `{"status":"ok"}`, **open without the key** |
| TLS | no | `--ssl-key-file`, `--ssl-cert-file` (build support not checked) |

**Still to do:**
- **The backend sends no token, so Coedit cannot use the proxy.** Add a `DOCLM_API_KEY` secret, sent from `doclm.py` and `survey/runner.py`, never in logs, errors or the config endpoint (check `logging_redact.py`). Tests: the header is sent when set and absent when not.
- TLS or a private network between the app and the service.
- A `max_tokens` cap and a bounded queue: neither is in the proxy.
- A rate limit that suits one caller: the Coedit API is **one address**, so all its users share the proxy's per-address limit.
- A constant-time token comparison, if wanted: nginx's is not.
- `serve_doclm.py` behind the proxy, and its own protections, are untested or unbuilt. It refuses non-private listen addresses, so a hosted platform needs the proxy beside it. Do not edit `serve_hf.py` (project rule).
- A health check used by monitoring. Fix itself does not check health.
- Try it from a second machine.

## f. A fourth frozen eval set, before any further model decision

**Why:** eval3 has been used three times and eval2 more than once. Neither can decide anything else. This covers serving a new adapter **and** any CPU gate or quantization choice, including v2 on CPU.

**Do:**
- Write and commit the plan first: the question, the comparison, pass rules, how many times the set may be used, and what is reported.
- **Include text unlike the training data,** and if they can be collected with permission, **errors people really made**. So far everything is injected errors in mostly man pages.
- Share no source package or document with any earlier pool or split. The downloaded v3 packages were deleted; the list is in `~/doclm-data/v3/v3-debs.manifest.sha256`, and anything on it that fed a pool is excluded.
- Review licences before collecting.
- Enough errors of each kind that matters: eval3 had 4 to 12 per unseen kind, which was too few. At least 30 is a starting judgement, **not a power calculation**; do one before fixing the size.
- **The owner checks every label**, and that "clean" documents are clean, before freezing.
- Freeze: record SHA-256 sums in the repo, keep the data outside it, print aggregates only.
- Because dev3 did not show the Q4_K_M drop, also set aside a **separate** development set that is hard enough to choose quantizations on.

**Files:** new `scripts/doclm/build_eval4.py` (or an extension of `build_v3.py` and `pool_v3.py`), new `docs/doclm/EVAL4_PLAN.md` and `EVAL4_HASH.txt`; the run scripts (`eval3_run.py`, `cpu_gate.py`) pointed at it. `scoring.py` and `schema.py` do not change.

**Tests:** build tests as in `test_build_v3.py`: no overlap with any earlier set, counts per kind, same output from the same seed, and a refusal to run if a hash differs.

## g. Show "partial" wherever a survey run's status appears

**How a run is `done` with files missing:** a failed or refused contracts stage does not end the run. `_write_contracts` saves no contract files and carries on (`council/survey/job.py`); with no valid OpenAPI file `write_architecture` writes no `ARCHITECTURE.md` and carries on; the end of the run in `council/pipeline.py` then sets `done`. A survey run's synthesis requires only `AGENTS.md`, so a missing `PRD.md` does not stop it either. **This is deliberate and tested:** the stored status stays `done`, and "partial" is worked out when the run is read (`resume_point`), so the rest can be resumed.

**What already shows it** (from the code; not checked in a browser): the run's own view replaces "Done" with "Partial: failed at …" (`run-view.tsx`), the run report says so, and the re-run button reads "Resume from …". A run missing only `PRD.md` was **not** counted as partial until a fix on 2026-11-30.

**Done (API):** `list_runs` now fills `partial`, `failed_stage` and `resume_stages` for survey runs; the stored status is unchanged. Until then the list said `partial: false` for every run.

**What still says "done":**
- the **Earlier runs** list on screen: `app/app/council/page.tsx` prints `status` and does not read `partial`;
- the survey card's heading, from `phaseText(run.status)` in `survey-view.tsx` and `lib/survey.ts`;
- the stage ticks in `run-view.tsx`, which mark every stage done when the status is `done`;
- the database row itself.

**Do:** show "Partial" in the list row, the survey heading and the stage ticks. Changing the stored status instead is not a small change: `failed` would offer "Resume run", meant for unfinished surveys, and a new status needs a migration.

**Files:** `frontend/src/app/app/council/page.tsx`, `components/council/survey-view.tsx`, `run-view.tsx`, `lib/survey.ts`. The screen changes are frontend presentation files.

**Tests:** `frontend/src/lib/survey.test.ts`; `run-view.test.ts`. Check by hand in a browser.

