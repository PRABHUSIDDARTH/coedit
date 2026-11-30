# Tasks before any public beta (Fix mistakes and docLM)

A task list, not code: **nothing here is built.** Written 2026-11-30 from the code on `docllm-v3`. File lists are the likely ones, not promises. Effort is a **rough estimate** in working days for one developer who knows the code, without review or deployment time.

Tasks a to f cover Fix and its inference service; g is a founder-survey display gap. It is **not a full launch checklist** for Coedit. Serving options are compared in [doclm/CPU_SERVING.md](doclm/CPU_SERVING.md#deployment-options-for-a-public-beta).

| Task | Rough effort | Needed |
|---|---|---|
| a. Model allow-list in Fix's reply check | 0.5 to 1 day | before serving anything not named `docLM-v2` |
| b. Consent before the fallback | 2 to 3 days | before any beta with `DOCLM_FALLBACK` set |
| c. Which model answered, and where | 1 day (with b) | before any beta |
| d. Short selections | 3 to 5 days | for the CPU option |
| e. Protect the inference service | 3 to 5 days | before the service is reachable by anything but one trusted machine |
| f. A fourth frozen eval set | 4 to 7 days, much of it label review | before any further model decision |
| g. Show "partial" wherever a survey run's status appears | 0.5 to 1 day | before any beta that includes the survey |

## a. Accept a model allow-list in Fix's reply check

**Today:** `backend/app/council/doclm.py` has one `MODEL_NAME = "docLM-v2"`. A reply with any other `model` counts as a failure (`adapter_not_used`), which also **triggers the fallback**. `scripts/doclm/serve_doclm.py` hardcodes the same name (`ADAPTER_NAME`) whatever folder `--adapter` points to, so **loading v3 there would label it v2**.

**Do:**
- Accept exactly the names on an allow-list, starting with `docLM-v2` and `docLM-v3`. Keep rejecting everything else, `phi4-mini-base` above all.
- Make the name `serve_doclm.py` reports a startup option. Today's default stays.
- Run llama-server with `--alias`. Tested on 2026-11-30 on loopback: with `--alias docLM-v3-Q8_0` the reply's `model` is that string whatever name the request sends.
- **Decide the CPU names first.** An alias of `docLM-v3` would hide that the file is quantized, and the allow-list as requested would reject `docLM-v3-Q8_0`. Suggested: add the exact quantized name to the list. Only list builds that have passed a gate; Q4_K_M has not.
- The name is **only what the operator configured**. It does not prove which weights are loaded, and llama-server runs merged weights with the adapter always on. Record the model file's SHA-256 with the deployment.
- Then send Coedit's real request body to llama-server and check the reply parses. That body has `temperature: 0` and no `top_k` or stop string, and **has not been tested against llama-server**.

**Files:** `backend/app/council/doclm.py`, `backend/app/config.py` and `.env.example` (if the list is configurable), `scripts/doclm/serve_doclm.py`.

**Tests:** `backend/tests/test_doclm.py` (each listed name accepted; base name, unlisted name and a file path rejected), `test_fix.py`, `test_fix_matching.py` (log line), `scripts/doclm/tests/test_serve_doclm.py` (name option). Check that `test_survey_runner.py` still rejects an adapter reply for every listed name.

## b. Explicit consent for each request before the fallback

**Today:** with `DOCLM_FALLBACK` set to a provider, `routers/fix.py` sends the text there **automatically** after any docLM failure (down, timeout, wrong model name, invalid JSON), using the user's saved key. Nothing asks first.

**Do:**
- **The server enforces it.** `FixIn` gets a field such as `allow_external`, default false. The provider is called only if the setting names one **and** this request carries consent. A setting alone never sends text.
- Without consent, a docLM failure returns an error with a machine-readable code and the provider's name. The panel then shows a notice **before anything is sent**: the text (up to the first 4,000 characters) will leave this system and go to that provider, using the user's own key and possibly costing them money. The user presses a button, and only that request carries consent.
- Consent is not remembered: not in settings, storage or the next request, including "Check again" and "Try again".
- Log that consent was given, with the existing ids and counts and no text.
- Do not offer the button to a user without a saved key for that provider.

**Files:** `backend/app/routers/fix.py`, `backend/app/routers/council.py` (config, if the provider name is shown in advance), `frontend/src/api/fix.ts` and `client.ts` (error code), `components/editors/doc/use-fix.ts`, `fix-panel.tsx`.

**Tests:** in `test_fix.py`, with a recording adapter: **without consent the provider is never called**, for each failure reason; with consent, exactly once; consent does nothing when the setting is `none` or when docLM succeeds; the log line records it. Frontend: `fix-panel.test.ts` shows the notice naming the provider; a test that the first request and every retry send no consent. Check by hand in a browser.

**Effect on the CPU or GPU options:** "provider only" would then ask on every check.

## c. Show which model answered

**Today, partly there:** the API returns `model`, and `fix-panel.tsx` shows "Suggested by {model}. Check each one…" (tested in `fix-panel.test.ts`). It is the raw string. For a fallback it is a provider's model id, and **nothing says the text left the system** or which provider got it.

**Do:**
- Add to the reply where the answer came from: this system's docLM, or a named provider.
- Show a readable label, for example "docLM-v2 (this server)" or "claude-sonnet-5-5 from Anthropic (your text was sent there)".
- Keep it plain text and limit its length.
- Show it also when there are no suggestions (today the line appears whenever `model` is set; keep that).

**Files:** `backend/app/routers/fix.py` (`FixOut`), `frontend/src/api/fix.ts`, `use-fix.ts`, `fix-panel.tsx`.

**Tests:** `test_fix.py` (source for local and fallback replies), `fix-panel.test.ts` (both labels, a very long name).

## d. Short-selection support for CPU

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

**What exists:**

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

**Do:**
- **Bearer token on both ends.** The server compares it in constant time. The backend gets a `DOCLM_API_KEY` secret and sends it from `doclm.py` and `survey/runner.py`, which today send no `Authorization` header. It must never appear in logs, errors or the config endpoint.
- IP allow-list, request-body cap, `max_tokens` cap, timeouts, a bounded queue and a rate limit. For `serve_doclm.py` add them in the program; for llama-server put a reverse proxy or firewall in front. The API's own limit (10 checks a minute per user, in memory, per process) does not protect the service.
- A health check that shows readiness and nothing private, used by monitoring. Fix itself does not check health today.
- TLS or a private network between the app and the service.
- `serve_doclm.py` refuses non-private listen addresses, so on a hosted platform it needs a proxy beside it, or a deliberate change to that rule.
- Do not edit `serve_hf.py` (project rule): wrap or override what is needed in `serve_doclm.py`.

**Files:** `scripts/doclm/serve_doclm.py` or a new proxy configuration; `backend/app/config.py`, `council/doclm.py`, `council/survey/runner.py`, `logging_redact.py` (check the key is covered), `.env.example`, compose or deployment files.

**Tests:** `test_serve_doclm.py` (no, wrong and right token; refused address; oversized and missing `Content-Length`; large `max_tokens`; rate and queue limits; health), backend tests that the header is sent when set and absent when not, and that the key never appears in logs. For a proxy, a script that runs the same cases against it. Try it from a second machine.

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

**What still says "done":**
- the **Earlier runs** list: `list_runs` returns the stored status without working out "partial", and `app/app/council/page.tsx` prints it;
- the survey card's heading, from `phaseText(run.status)` in `survey-view.tsx` and `lib/survey.ts`;
- the stage ticks in `run-view.tsx`, which mark every stage done when the status is `done`;
- the database row itself.

**Do:** show "Partial" in the list row, the survey heading and the stage ticks. Add `partial` to `list_runs` (`RunOut` already has the field; the list does not fill it). Changing the stored status instead is not a small change: `failed` would offer "Resume run", meant for unfinished surveys, and a new status needs a migration.

**Files:** `backend/app/routers/council.py`, `frontend/src/app/app/council/page.tsx`, `components/council/survey-view.tsx`, `run-view.tsx`, `lib/survey.ts`. The screen changes are frontend presentation files.

**Tests:** `backend/tests/test_partial_runs.py` with a case for the list; `frontend/src/lib/survey.test.ts`; `run-view.test.ts`. Check by hand in a browser.

