# docLM on CPU (GGUF, llama.cpp)

**Result (2026-11-30): NO-GO. The Q4_K_M version of docLM v3 is not good enough to serve in place of the unquantized model.** Nothing in Coedit uses it. v3 was adopted, so v2 was not converted.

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

**Not established:** why. The comparison changes the weights (Q4_K_M), the export (merged, not adapter) and the runtime (llama.cpp on CPU, not PyTorch on GPU) at once. The merged export agreed with the adapter on 174 of 176 dev3 replies under PyTorch. No unquantized GGUF and no other quantization was scored, on purpose: the gate was registered for one run.

## Measurements

PC: Intel Core Ultra 9 285K (24 cores), 31 GiB RAM, CPU only. Model: Q4_K_M, 2.49 GB (bf16 GGUF: 7.68 GB). Server: `-c 4096 -np 1`, one request at a time, prompt cache off for the requests. The latency case is an **invented 500-word document** (repeated sentences with a few errors): 636 prompt tokens, 178 generated, 3 runs each.

| Threads | prompt tokens/s | generated tokens/s | latency, median |
|---|---|---|---|
| 8 | about 170 | about 19.5 | 12.9 s |
| 24 | about 278 | about 22.0 | 10.3 s |

**RAM, server peak resident memory (VmHWM):** 4,410 MiB after the three latency requests; **6,690 MiB over the 150-document gate**. Plan for the larger figure.

Only this one repetitive document was timed; real documents of the same length can produce longer or shorter replies. Coedit cuts documents at 4,000 characters. Nothing was measured under other load, with parallel requests, or from inside Coedit.

The gate's 150 documents took 308 s at 24 threads, about 2 s each.

## How it was built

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
