# docLM on CPU (GGUF, llama.cpp)

**Nothing in Coedit uses a CPU model.** Of the three [deployment options](#deployment-options-for-a-public-beta) below, none is ready for a public beta; the tasks are in [BETA_TASKS.md](../BETA_TASKS.md).

- **Q4_K_M: NO-GO** (2026-11-30, the registered gate, run once). Everything under [Gate](#gate) and [Measurements](#measurements) is about this file.
- **Q8_0: passed the same four checks** in a later [diagnostic](#diagnostic-2026-11-30). That was a follow-up after a failure, and the third use of eval3.

Only **v3** has been converted and measured, and v3 is **not deployed**. v2, the model in use, has no GGUF and no CPU result.

The brief named steps "B1–B4" from an earlier kickoff. That text was not found in the transcripts or branches searched; this page follows the later description of the work (conversion, gate, tokens/s, RAM, latency for a 500-word document, go/no-go).

## Gate

Registered in [V3_PLAN.md](V3_PLAN.md) change 6 before any quantized reply: the quantized model against **its own unquantized replies** (bf16 base plus v3 adapter, PyTorch, from the adoption run) on eval3, 150 documents, run once.

| Criterion | Quantized | Unquantized | |
|---|---|---|---|
| mean score ≥ unquantized − 0.03 (floor 0.7233) | 0.6976 | 0.7533 | **fail** |
| spurious on the same 45 clean documents ≤ unquantized | 3 | 2 | **fail** |
| valid JSON 100% | 100% | 100% | pass |
| spurious ≤ 15% (cap registered under C5) | 6.7% | 4.4% | pass |

Paired quantized − unquantized: **−0.056 [−0.093, −0.018]**. 121 of 150 replies are identical as text. The first criterion is both the original C5 condition and the owner's comparison, so the verdict does not rest on the spurious count.

**Not established at the time of this gate** (see the [diagnostic](#diagnostic-2026-11-30)): why. The comparison changes the weights (Q4_K_M), the export (merged, not adapter) and the runtime (llama.cpp on CPU, not PyTorch on GPU) at once. The merged export agreed with the adapter on 174 of 176 dev3 replies under PyTorch. No unquantized GGUF and no other quantization was scored, on purpose: the gate was registered for one run.

## Measurements

PC: Intel Core Ultra 9 285K (24 cores), 31 GiB RAM, CPU only. Model: Q4_K_M, 2.49 GB (bf16 GGUF: 7.68 GB). Server: `-c 4096 -np 1`, one request at a time, prompt cache off for the requests. The latency case is an **invented 500-word document** (repeated sentences with a few errors): 636 prompt tokens, 178 generated, 3 runs each.

| Threads | prompt tokens/s | generated tokens/s | latency, median |
|---|---|---|---|
| 8 | about 170 | about 19.5 | 12.9 s |
| 24 | about 278 | about 22.0 | 10.3 s |

**RAM, server peak resident memory (VmHWM):** 4,410 MiB after the three latency requests; **6,690 MiB over the 150-document gate**. Plan for the larger figure.

Only this one repetitive document was timed; real documents of the same length can produce longer or shorter replies. Coedit cuts documents at 4,000 characters. Nothing was measured under other load, with parallel requests, or from inside Coedit.

The gate's 150 documents took 308 s at 24 threads, about 2 s each.

## How the Q4_K_M file was built

Everything is outside the repository, in `~/doclm-llamacpp/`.

- llama.cpp release `v1.1.0`, commit `171527522610996f5f0acf12334e185156ca8f44`, built with `-DGGML_CUDA=OFF -DGGML_VULKAN=OFF -DLLAMA_CURL=OFF` (native CPU flags on).
- Converter dependencies and cmake in their own venv (`torch 2.11.0+cpu`, `transformers 4.57.6`, `cmake 4.4.5`); the training environment was not changed.
- **The merged export does not convert as it is.** Its `tokenizer_config.json` was rewritten by the newer transformers (`tokenizer_class: TokenizersBackend`, no `vocab.json`), and the converter stopped asking for `tokenizer.model`. Conversion used `staging-v3/`: a link to the merged weights plus links to the **base** model's config and tokenizer files. Checked first: base and merged tokenizers have the same vocabulary, templated text, token ids and end token.
- `convert_hf_to_gguf.py staging-v3 --outtype auto`, then `llama-quantize ... Q4_K_M`. sha256 of the Q4 file: see `sha256sum ~/doclm-llamacpp/models/docLM-v3-Q4_K_M.gguf`, recorded as `e34cd5c31a15bf7d8271765fc52085cc23b4a4c857b3dcff18a69f3a002cc6ff`.
- **Prompt check:** on all 176 dev3 rows, llama-server's templated and tokenized prompt had exactly the token ids the PyTorch path sends.

To run it again for experiments (loopback only; it has no authentication):

```bash
cd ~/doclm-llamacpp
build/bin/llama-server -m models/docLM-v3-Q4_K_M.gguf --host 127.0.0.1 --port 8010 -c 4096 -np 1 -t 24 --jinja --no-webui
```

Tools: `scripts/doclm/cpu_gate.py` (`template`, `run`, `measure`). The gate report is `~/doclm-runs/v3-cpu-gate/GATE.txt`, the timings `~/doclm-llamacpp/measure-q4-t8.json` and `-t24.json`.

## Diagnostic (2026-11-30)

CPU only, llama-server on 127.0.0.1:8010, same llama.cpp commit. About 70 minutes against a one-hour timebox. Helper scripts, replies and logs are outside the repository in `~/doclm-llamacpp/diag/`; no repository code changed. All numbers are aggregates.

### Conversion from the merged export's own tokenizer

This time no base-model file was used. Staging folder: the merged export's weights, `config.json`, `generation_config.json`, `tokenizer.json` and `chat_template.jinja`; `vocab.json` and `merges.txt` written out from **its** `tokenizer.json`; and its `tokenizer_config.json` with one change, `tokenizer_class` set to `GPT2Tokenizer` (the only value for which this converter takes the GPT-2 path for this architecture). `--outtype f16`, then `llama-quantize` from the F16 file.

The new F16 file has the same vocabulary, merges and token types as the earlier bf16 GGUF, and the same chat template, so using the base tokenizer files for Q4_K_M did not change any of these. The earlier file also carried `add_bos_token` and `add_eos_token` set to false; the new one omits them.

### Same inputs and settings as the PyTorch path

| Check (dev3) | Result |
|---|---|
| Prompt token ids, llama-server `/apply-template` + `/tokenize` against HF with the merged tokenizer | identical, 176/176 |
| HF merged tokenizer against HF base tokenizer | identical ids, 176/176 |
| Prompt token **count** on the real chat route against the HF input length | equal, 176/176 |
| Chat template in the GGUF and in the running server against the merged export's file | byte-identical |
| BOS | none added on either side; prompts start with `<\|system\|>` |
| Effective settings (one request) | temperature 0, top-k 1, 512 new tokens, stop `<\|end\|>`; repeat penalty 1.0, presence, frequency and DRY 0, no grammar or logit bias |
| End of reply (one request) | stopped on token 200020 (`<\|end\|>`), one of HF's two end tokens (200020, 199999) |

The server's own default temperature is 0.8: **a client that sends none gets sampling.** Coedit's Fix request sends `temperature: 0` but not `top_k`; that exact request body was not tested against llama-server.

### dev3: each run against the merged model

The reference is the merged export under PyTorch **on CPU in bf16** (the GPU replies were not saved). Its mean, 0.8671, equals the mean recorded for the merged export on GPU.

| Run | File | Mean score | Same text as merged | Same text as F16 | Clean documents changed (of 60) | Matches F16 |
|---|---|---|---|---|---|---|
| merged (PyTorch) | | 0.8671 | | 174/176 | 3 | |
| F16 | 7.68 GB | 0.8728 | 174/176 | | 3 | |
| Q8_0 | 4.08 GB | 0.8699 | 171/176 | 171/176 | 3 | yes |
| Q6_K | 3.16 GB | 0.8722 | 169/176 | 167/176 | 3 | no (one reply short) |
| Q5_K_M | 2.81 GB | 0.8636 | 169/176 | 167/176 | 3 | no (one reply short) |
| Q4_K_M (information only) | 2.49 GB | **0.8756** | 170/176 | 169/176 | 3 | not a candidate |

All replies were valid JSON and none hit the token limit. Every paired difference from F16 or from the merged model has a 95% interval that includes 0.

"Matches F16", written down before any GGUF reply of this diagnostic: mean at least F16 − 0.01, at least 168/176 replies identical to F16's, and no more clean documents changed. Candidate: the smallest of Q5_K_M, Q6_K and Q8_0 that matches.

**dev3 cannot see the problem.** Q4_K_M, which failed on eval3, scored highest here. So dev3 says nothing about which quantization is safe: Q8_0 was picked by the rule, and Q5_K_M and Q6_K missing by one reply is not evidence that they are worse. The runs also differed in threads: all F16 replies came from 16 threads on the efficiency cores (the first 80 while the PyTorch reference ran on the other cores), and the quantized runs used 24 threads on all cores, so "same text as F16" may mix thread effects with quantization (not tested). dev3 chose the training checkpoint, which may be part of why it is easy; that was not tested.

### eval3 confirmation (Q8_0 only, run once)

| | Q8_0 | unquantized (bf16 base + adapter, GPU) | |
|---|---|---|---|
| mean score (floor 0.7233) | 0.7525 | 0.7533 | pass |
| clean documents changed, of the same 45 | 2 | 2 | pass |
| valid JSON | 100% | 100% | pass |
| spurious ≤ 15% | 4.4% | 4.4% | pass |

Paired difference −0.0008 [−0.0058, +0.0042]; 143 of 150 replies identical as text. eval3 was not used to choose the quantization. Q5_K_M, Q6_K and F16 were **not** run on it. **This was eval3's third use (adoption, Q4_K_M gate, this). Do not use it for any further decision.**

### What this says about the Q4_K_M failure

- **No sign of a fault** in tokenization, chat template, sampling settings or stop handling (dev3).
- Q8_0 goes through the same merged weights, conversion and CPU runtime, and lands within 0.001 of the unquantized model on eval3. **This points to the accuracy lost in the Q4_K_M quantization itself.** It is an inference: the failed Q4_K_M file was made from the bf16 GGUF with the earlier staging folder, and neither it nor F16 was re-run on eval3.
- **Not diagnosed:** why Q4_K_M loses accuracy on eval3 and not on dev3.

### Latency for a 500-word document, Q8_0

The same invented, repetitive document: 636 prompt tokens, 180 generated, 3 runs each (spread under 0.2 s), prompt cache off, pinned with `taskset`, nothing else heavy running (the idle v2 GPU server stayed up). CPU: Core Ultra 9 285K, one thread per core.

| Threads (cores) | Total, median | Prompt processing | Generation | Prompt share |
|---|---|---|---|---|
| 4 performance | 27.3 s | 8.2 s (77.5 tok/s) | 19.1 s (9.4 tok/s) | 30% |
| 8 performance | 18.6 s | 4.5 s (142 tok/s) | 14.2 s (12.7 tok/s) | 24% |
| 4 efficiency | 36.2 s | 17.3 s (36.7 tok/s) | 18.9 s (9.5 tok/s) | 48% |
| 8 efficiency | 23.4 s | 8.7 s (72.8 tok/s) | 14.8 s (12.2 tok/s) | 37% |

**The cost is not mainly prompt processing.** Generation is the larger part in all four cases; on the slower cores the two are nearly equal at 4 threads. Doubling the threads roughly halves prompt time but cuts generation time by only about a quarter.

**A small VM will probably be slower.** These are 4 or 8 physical desktop cores with desktop memory. A cloud "4 vCPU" machine is often 2 physical cores with two threads each. No VM was measured.

Server peak memory in these runs: 4,561 MiB. It was not recorded over a long Q8_0 run; the Q4_K_M server grew from 4,410 to 6,690 MiB over 150 documents.

## Model names

Fix accepts a reply only if its `model` is exactly `docLM-v2`, `docLM-v3` or a name in `DOCLM_EXTRA_MODELS` (comma-separated, no wildcards or paths). Anything else, including the base model's name, counts as a failed docLM call.

- **llama-server:** by default it answers with the model file's path (`models/docLM-v3-Q8_0.gguf`), whatever the request says, so Fix refuses it. Start it with `--alias`, using a name that says what is loaded, **quantization included**, and add that name to the setting:

  ```bash
  build/bin/llama-server -m models/docLM-v3-Q8_0.gguf --alias docLM-v3-Q8_0 ...
  # in Coedit's .env
  DOCLM_EXTRA_MODELS=docLM-v3-Q8_0
  ```

  Do not alias a quantized file to `docLM-v3` (it would hide the quantization) or to `docLM-v2`. Tested on 2026-11-30: with `--alias docLM-v3-Q8_0` the reply carried that name whatever the request sent.
- **`serve_doclm.py`:** it reports `--adapter-name`, default `docLM-v2`. **Serving v3 needs `--adapter-name docLM-v3`.** It refuses to start when a version in the last two folder names of `--adapter` disagrees with the name (for example `v3-lora/adapter` under the default). A folder with no version in its name is not checked.

A name is **only what the operator configured**. It does not show which weights are loaded: record the model file's SHA-256 with the deployment, and list only builds that have passed a gate. Q4_K_M has not.

## The inference proxy

`deploy/inference/` is an nginx proxy (token on the chat route, open health check, size cap, per-address rate limit, IP allow-list, only those two routes). Commands and limits: [its README](../../deploy/inference/README.md). **Coedit's backend sends no token, so Coedit cannot use it yet.**

Smoke test on 2026-11-30, on the development PC, loopback only: proxy on 8011, llama-server with `docLM-v3-Q8_0` on 8010, **CPU only** (the build has no GPU support), `-t 8`, no core pinning, other load not controlled. The v2 GPU server stayed up and was not used. Both were stopped afterwards.

```bash
python3 deploy/inference/make_token.py <folder outside the repository>
build/bin/llama-server -m models/docLM-v3-Q8_0.gguf --alias docLM-v3-Q8_0 \
    --api-key-file <folder>/token --host 127.0.0.1 --port 8010 -c 4096 -np 1 -t 8 --jinja --no-webui
INFERENCE_SECRETS_DIR=<folder> docker compose -f deploy/inference/docker-compose.inference.yml up -d
python3 deploy/inference/smoke_test.py --token-file <folder>/token --model docLM-v3-Q8_0
```

| Check through the proxy | Result |
|---|---|
| `/health` without a token | 200, `{"status":"ok"}` |
| Chat with no token; wrong token; the right token upper-cased, with one character added or removed, or under `Basic` | 401, all six |
| Chat with the right token | 200, reply named `docLM-v3-Q8_0` |
| Body over 64 KB, with `Content-Length` and chunked (right token) | 413, both |
| `/`, `/props`, `/slots`, `/metrics`, `/v1/models`, `/tokenize`, `/completion`, `/_token` (right token) | 404, all |
| `POST /health` | 403 |
| From `127.0.0.2`, which `allow.conf` does not list: health, and chat with the right token | 403, both |
| 30 wrong-token chat requests back to back (0.01 s) | 6 answered 401, 24 answered 429 |
| The right token straight after | 429; `/health` still 200 |

All 20 checks passed. The same test against llama-server alone, with no proxy and no key, failed 15 checks; there `/props`, `/slots` and `/v1/models` answered 200.

Also checked:
- llama-server itself, called without the token, answered 401 (`--api-key-file`).
- Without `token.map`, Docker refuses to create the proxy.
- The token appeared in 0 lines of the proxy's log, llama-server's log and `docker inspect` of the proxy.

**Coedit's own Fix request** (the backend's `suggest_edits` code, token added by the test) through the proxy:
- with `docLM-v3-Q8_0` not in `DOCLM_EXTRA_MODELS`: refused (`adapter_not_used`);
- listed, a 31-word invented text: accepted, reply parsed, 2 changes; 128 prompt and 75 reply tokens, 5.7 s;
- listed, an invented 500-word text with errors in most sentences: **refused three times as invalid JSON** (41.7 to 45.3 s).

**Why those were refused**, checked by calling llama-server directly (not through the proxy): a 500-word text with 33 planted errors stopped at Fix's **512-token reply limit** (46.0 s), which cuts the JSON off. A 500-word invented text with 2 planted errors finished with 75 reply tokens, valid, in 10.4 s (3 runs). So a text with many errors gets **no suggestions at all**. This is Fix's limit, not the proxy's or the quantization's; the same 512 applies on GPU, where this text was not tried. These timings are not comparable with the pinned runs [above](#latency-for-a-500-word-document-q8_0).

llama-server's peak resident memory over these requests: 4,707 MiB.

## Deployment options for a public beta

None has been built or tested end to end. Today the editor sends **the whole document** and the API checks the first 4,000 characters; Fix gives the model **60 seconds**.

### Option A: docLM on CPU, Fix limited to short selections

**Estimate, not timed:** for a selection of about 100 words (roughly 200 to 230 prompt tokens, 40 to 80 reply tokens), the 4-thread rates give about 7 to 15 s. At 500 words it was measured at 27 to 36 s on 4 threads. By the same rates, a reply that used all 512 tokens would take about 54 s for generation alone at 4 threads, so with prompt time it **would pass the 60 s limit**.

**Costs:**
- A machine that can spare 4 to 8 good cores, the 4.08 GB model file, and memory to plan at 8 GB or more (long-run use of Q8_0 not measured). Hosting prices were not looked up.
- **A frontend change** so the editor can send a selection and place suggestions inside it, plus a matching limit in the API. Only lowering the API's 4,000-character limit needs no frontend change, but then Fix checks the start of the document, not the user's selection.
- **A model decision.** The tested CPU file is v3. Using it means deploying v3, which is the owner's decision. Using v2 means converting it and gating it on a set **other than eval3**.
- **Model name:** llama-server must be started with `--alias`, and that name listed in `DOCLM_EXTRA_MODELS`: see [Model names](#model-names). Without it every reply is refused.
- **The founder survey cannot use this server:** it needs the untuned base and a `base_model` field in `/health`, and llama-server returns only `{"status":"ok"}` (the merged weights also have the adapter always on).
- The measurements ran llama-server on loopback with no authentication. It has an `--api-key` option (tested later: chat without the key gets 401; `/health` stays open), but no allow-list, body cap or rate limit was found in its options. The [inference proxy](#the-inference-proxy) adds them; the backend cannot send its token yet.

**Loses:** checking a whole document in one go; speed; concurrency. With one slot (`-np 1`), requests wait in line: at about 27 s each, a third request in line would pass the 60 s limit. Parallel slots were not measured.

### Option B: `DOCLM_FALLBACK` to a provider

**How it works in the code:** the provider is called only **after** the docLM call fails, and only for a request that carries `"allow_fallback": true`. **The editor does not send that flag yet, so this option does not work from the app** until a consent button exists ([BETA_TASKS.md](../BETA_TASKS.md), task b). With `DOCLM_URL` empty, Fix returns 409 and never reaches the fallback, so running "provider only" means setting `DOCLM_URL` to an address that fails. That is a workaround: every check logs a warning, a server that hangs makes the user wait 60 s first, and the app reports the survey as available although it cannot run. `DOCLM_FALLBACK` can be `anthropic`, `openai` or `google`.

**Costs money, paid by each user:** the fallback uses **the requesting user's own saved key and no other**. A user without a saved key for that provider gets an error. Paying for your users with one operator key needs new code. The operator pays nothing to the provider.

Estimate for one check of the 500-word size (636 tokens in, 180 out), from the repository's price table in `backend/app/council/prices.py`:

| Default model | Per check | Per 1,000 checks |
|---|---|---|
| `claude-sonnet-5-5` | about $0.0031 | about $3.10 |
| `gpt-6.1-terra` | about $0.0015 | about $1.50 |
| `gemini-3.8-flash` (the table lists the announced higher price) | about $0.0023 | about $2.30 |

These prices are dated in that file and **were not re-checked**. The token counts are Phi-4's; a provider counts differently, may bill reasoning tokens, and may write longer replies. A reply at the 512-token limit costs more.

**Loses:**
- **Privacy:** up to the first 4,000 characters of the document go to a third party. Users should be told before they click; whether the current screen does so was not checked.
- **docLM itself:** none of the docLM measurements apply. **No provider has been measured on this task** through this path, including how often it changes correct text or returns a reply Coedit cannot parse.
- **Access** for anyone without their own provider key.

### Option C: an on-demand GPU endpoint

A GPU service that starts when requests arrive and stops (scales to zero) when idle, running docLM unquantized. **Nothing here has been measured, and no host or price has been looked up.**

**Why consider it:** it could serve **v2**, the model in use, with no quantization step. `serve_doclm.py` already switches the adapter on only for `suggest_edits` and answers the survey from the untuned base, so Fix and the survey could both keep working. For scale: on the development PC the v2 server holds about 7.7 GB of GPU memory. The recorded results were measured on that PC; another GPU or library version needs the agreement check below.

**What it takes:** a container with the model and server; the protections in [BETA_TASKS.md](../BETA_TASKS.md) task e (`serve_doclm.py` has no authentication and refuses public listen addresses); and a decision about the host, which would receive users' text. Users should be told, and the host's retention and logging terms read.

**Measure before deciding.** Use invented documents and dev3, **never eval3**. Write the pass thresholds down before measuring.

| Measure | How | Why it decides |
|---|---|---|
| **Cold start** | From scaled-to-zero: request to first reply, split into machine start, container start and model load. At least 20 cold starts at different times; report median and worst | Fix waits **60 s**. A cold start beyond it means an error or, for a request that allows a configured fallback, the text sent to that provider |
| **p50 latency** (and p95) | At least 100 warm requests, at about 100 and 500 words, timed from the Coedit API's location so network time counts. Also p50 with the share of cold requests that expected traffic would cause | Whether it beats CPU's 19 to 36 s at 500 words |
| **Cost per 1,000 checks** | From the host's billed amounts, including cold-start time, idle time before shutdown, any minimum instances, storage and network. At two or three traffic patterns, from one check now and then to steady use | Compare with a CPU machine and with option B. Sparse traffic may mostly pay for starts and idle time |
| Scale-down delay | How long it stays warm, and the cost of lengthening it | Trades cost against cold starts |
| Concurrency | Several checks at once; time spent waiting; whether a second instance starts | The server generates one reply at a time |
| Same output | dev3 replies against the merged model's saved CPU replies and the recorded GPU mean (0.8671 for v3's merged export). For v2, save reference replies on its dev set first | Shows the deployed stack behaves like the measured one |
| Failures | Start failures, no GPU available, restarts | Decides whether a fallback is needed at all |

**Loses, compared with a machine you own:** predictable latency; control of where text goes; a fixed monthly cost. With an always-on instance the cold start goes away, and the cost becomes that of a rented GPU.

