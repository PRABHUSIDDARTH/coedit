# docLM v3: pre-registered plan

Written and committed **before any v3 data was generated**. Later changes are appended under "Changes after registration"; the text above that heading is not edited.

Known before registration: v2's aggregate numbers (docs/doclm/MODEL_CARD.md), count-only feasibility probes of text sources, and the seeded kind draw below. No finder for a new kind had been written or counted.

## C0. Preflight

- **The demo server was NOT stopped** at session start (2026-11-29 15:48): `serve_doclm.py` (PID 1439616) held 10,522 of 12,227 MiB. The Docker stack (api, web, sync, db) was up; it does not use the GPU and is left alone.
- It is left running during data work, stopped (SIGTERM, that process only) when the GPU is first needed, and restarted at the end with the same command, from `/home/psTech/psTech/coedit`, appending to `~/coedit-backups/doclm-server.log`:

  ```
  /home/psTech/doclm-env/bin/python scripts/doclm/serve_doclm.py --model-path /home/psTech/doclm-models/Phi-4-mini-instruct --adapter /home/psTech/doclm-runs/v2-lora/adapter --host 127.0.0.1 --host 172.17.0.1 --allow-client 172.19.0.0/16
  ```
- eval2: all three files matched `EVAL2_HASH.txt`.
- Read-only backup (copy verified by sha256, then `chmod -R a-w`): `~/doclm-backup/v2-2026-11-29/`

| File | sha256 |
|---|---|
| adapter/adapter_model.safetensors | `f6f7717327e504b77af938bc7a8da4a0042210e462bdca1d3c3540e1b06fae39` |
| adapter/adapter_config.json | `833dbb4dbbe850b7b4437bde7c1da00c98f646b1f350198b32b2e9cfc19832fb` |
| adapter/tokenizer.json | `7ea8bdf68c3e7549a3fb4342523288ce628f6ab56a618f9a4dfb234a0b4d46a8` |
| adapter/tokenizer_config.json | `054e551b0a5f5cb8be8b2e9fc5928c3fa11b997f90cc919642fb6705a917e2ef` |
| adapter/chat_template.jinja | `febf589225c9728ab791f52e8897d7607a823d45368f0a4c92fa68997b40cce9` |
| adapter/training_args.bin | `848e954146044e925e10ed38ca522bb2c93bf9539307ceeb2a2bf7ba34a94da2` |
| adapter/README.md | `aaad1df0638d446013aad8979d5ebe9df91ca50ceb2fe4b4d52dd1fd248193ff` |
| docLM-v2-merged/model.safetensors | `fcf4760507cf3ac71149234c9d1760622456793bbd929694fba208fda8074eed` |
| docLM-v2-merged/config.json | `6ed2b036333a254c7e96be284cc71c81ca68f7757424d9ce1785da50140db1c7` |
| docLM-v2-merged/generation_config.json | `5c35efe03ec4ee0351b67595ca4f575728d73bd9712ea3b55faa9d1facc5357a` |
| docLM-v2-merged/tokenizer.json | `7ea8bdf68c3e7549a3fb4342523288ce628f6ab56a618f9a4dfb234a0b4d46a8` |
| docLM-v2-merged/tokenizer_config.json | `054e551b0a5f5cb8be8b2e9fc5928c3fa11b997f90cc919642fb6705a917e2ef` |
| docLM-v2-merged/chat_template.jinja | `febf589225c9728ab791f52e8897d7607a823d45368f0a4c92fa68997b40cce9` |
| docLM-v2-merged/LICENSE | `fa8235e5b48faca34e3ca98cf4f694ef08bd216d28b58071a1f85b1d50cb814d` |
| docLM-v2-merged/NOTICE.md | `a3386cc7125ec75ed34d4f0a340c47782982095e251d322e01d8ecab22d87ba4` |

Full lists: `adapter.SHA256` and `docLM-v2-merged.SHA256` in the backup folder.

### Kinds in error_injector_v2.py

| Kind | In the v2 training mix? |
|---|---|
| typo, confusable, agreement, doubled, punctuation, article_prep | yes (human text and v1c) |
| tense | only through the v1c part (76 of 2,956 errors) |
| style (optional edit; from error_injector.py) | only through the v1c part |
| swap_words, word_form | **no** (evaluation only) |

`swap_words` and `word_form` stay out of train3, so eval2's unseen subset stays unseen for v3.

## C1. Decision rule

**Adopt v3 only if all five hold.** Otherwise v2 stays and v3 is reported as a negative result.

| | Criterion | Exact test |
|---|---|---|
| a | v3 beats v2 on eval3 | Paired percentile bootstrap (1,000 resamples, seed 5) of mean(v3 − v2) over all eval3 documents: the 95% interval's lower bound is **> 0** |
| b | No more spurious edits | On eval3's clean subset, v3's spurious-edit rate **≤** v2's (a tie passes) |
| c | Valid JSON | v3: **100%** on eval3 **and** on eval2 |
| d | eval2 not worse | v3 mean on all 150 **≥ 0.7383** (0.7583 − 0.02) |
| e | No multi-task regression | Held-out, adapter on for all six tasks (as in v2's run): v3 overall mean **≥ 0.5908** **and** v3 suggest_edits mean **≥ 0.5938**. Point estimates; with 8–9 examples per task this is strict and noisy |

**Generalisation is a separate claim.** (a) can pass on newly-seen kinds alone, which v3 trains on. "v3 generalises better to unseen kinds" is claimed **only if** the paired interval of v3 − v2 on eval3's truly-unseen documents has a lower bound > 0. This does not change adoption. eval2's unseen subset is reported beside it. Subset intervals are not corrected for multiple comparisons.

**One shot.** eval3 is run once, on one v3 model. No retraining, data change or setting change after any eval3 result. eval2 is a re-check, not a tuning set. If regenerated base, v1c and v2 do not reproduce 0.1067, 0.5501 and 0.7583 on eval2, the difference is reported before any v3 number is used.

## New error kinds (`scripts/doclm/error_injector_v3.py`)

The request's examples mostly exist already: homophones (`confusable`), subject-verb agreement (`agreement`), duplicated words (`doubled`), comma splices (in `punctuation`), wrong preposition (`article_prep`). They are **not** counted as new. **Capitalisation** (proper nouns, sentence starts) is left out: the unchanged scorer ignores case even in its raw comparison, so such an error cannot be scored.

Ten new kinds. The split is `random.Random(3).sample(kinds, 5)` over the list in this order; the five drawn are trained.

| Kind | Example (wrong ← right) | Nearest old kind | Role |
|---|---|---|---|
| missing_article | "is simple tool" ← "is a simple tool" | article_prep (a/an swap only) | **truly unseen** |
| number_noun | "two file." ← "two files." | none | **truly unseen** |
| verb_s | "it return" ← "it returns" | agreement (be, have, do) | newly seen |
| modal_form | "can returns" ← "can return" | word_form (unseen, different forms) | newly seen |
| missing_to | "able run" ← "able to run" | none | newly seen |
| pronoun_case | "allows we to" ← "allows us to" | none | **truly unseen** |
| intro_comma | "However the" ← "However, the" | punctuation (apostrophe, splice) | **truly unseen** |
| extra_apostrophe | "the file's are" ← "the files are" | punctuation (missing apostrophe) | newly seen |
| adverb_form | "is automatic created" ← "is automatically created" | none | newly seen |
| relative_pronoun | "a file who is" ← "a file which is" | confusable (whose / who's) | **truly unseen** |

Finders may be fixed until eval3 is frozen. The lists and roles do not change. If a truly-unseen kind has too few correct sites, it is reported with its count, not swapped.

## Text sources and splits

- **eval3 (150 documents):** only paragraphs from packages that contributed **nothing** to the v2 pool (so nothing to train2, dev2, eval2 or their dropped leftovers). Sources v2's pool never scanned: Python docstrings (read with `ast`, nothing imported), README files of installed npm and Cargo packages, `dist-info` METADATA in other environments; plus pool paragraphs of unused packages. Same cleanliness filters as v2. Package names are matched under every alias found (module directory, distribution name, Debian source name); a match on any alias excludes. At most **5** paragraphs per package. 5-gram dedupe against the v2 pool.
- **train3 additions:** paragraphs of **v2's training packages that no split ever used** (939 available).
- **dev3:** the 100 dev2 rows plus dropped leftovers of dev2's packages (new paragraphs, packages disjoint from training).

**Ruling (departure from the request):** the request asks for new text from packages unused in train, dev or eval2. Probes found only about 380 clean paragraphs in such packages, about 200 at 5 per package, enough for eval3 alone. So that rule is applied in full to eval3, and train3/dev3 use unused paragraphs as above. This also avoids giving v3 training text of the same new source types as eval3. Cost if wrong: train3's new paragraphs share packages (not paragraphs) with v2's training text.

**Consequence:** eval3's text (mostly docstrings and READMEs) differs from what either model was trained on (mostly man pages). eval3 means are not comparable with eval2 means; only differences between models on the same set are.

Package lists are written to `docs/doclm/V3_PACKAGES.md`.

## eval3 composition

45 clean documents and 105 with errors: **35 old-kind, 35 newly-seen, 35 truly-unseen**. Each errored document draws errors from **one group only**: one error with probability 0.8, otherwise two. Within a group the least-used kind that has a site is taken first. Old = v2's trained kinds (tense only if sites exist). `swap_words` and `word_form` are not in eval3. Every document passes the v2 check: gold scores 1.0 and the empty answer 0. For `relative_pronoun`, "which" and "that" are both accepted. Build seed 11.

Order: build to a staging folder, Claude checks 40 rows (`eval3_review.csv`, seed 5, errored and clean), fix finders and rebuild if needed, then freeze (hashes in `EVAL3_HASH.txt`, `chmod a-w`). No eval3 item is printed after the freeze. Clean documents are only filter-checked, so some may hold authors' own mistakes.

## train3 and dev3

| Part | Documents | Empty |
|---|---|---|
| v2 training mix, rows copied exactly | 2,000 | 604 |
| Newly-seen kinds only, 1–3 errors each | 500 | 0 |
| Hard negatives (gold is the empty list) | 300 | 300 |
| **train3** | **2,800** | **904 (32.3%)** |

Hard negatives: about 200 paragraphs rewritten with an acceptable variant (contraction written out or contracted, serial comma removed, "in order to" → "to", toward/towards, among/amongst, while/whilst, British spellings, "because" → "due to the fact that") and about 100 unchanged paragraphs. If fewer than 200 paragraphs can take a variant, the rest are unchanged ones. They were designed without looking at any eval output.

dev3: 100 dev2 rows plus up to 80 new documents (about 5/8 newly-seen, 3/8 hard negatives). No truly-unseen kind is in train3 or dev3 as an injected error. Overlap checks: train3 against eval3, eval2 and held-out, reported as counts.

## C3. Training

Planned run, v2's recipe with `train_lora.py` unchanged: Phi-4-mini-instruct, QLoRA nf4 (double quant), r=16, alpha=32, dropout 0.05, lr 2e-4 cosine, 5% warmup, **2 epochs**, batch 8 × 2 accumulation, max length 1,024, completion-only loss, seed 5, best checkpoint by dev3 loss (evaluated every 50 steps). Output `~/doclm-runs/v3-lora/`.

**The one allowed variant:** the same run with **3 epochs** (`~/doclm-runs/v3-lora-e3/`). It is trained **only if** the planned run's best checkpoint is its final step (loss still falling). If trained, the model with the lower best dev3 loss is v3. This is decided before eval3 is run by any model; the other model is never run on eval3, eval2 or held-out. Wall-clock time and peak VRAM are recorded.

## C4. Evaluation

New script `eval3_run.py` (imports the existing evaluation code; no existing script is edited): base, v1c, v2, v3 on the same bf16 base, greedy, at most 512 new tokens, `scoring.py` unchanged. Reports aggregates only: all, clean, errored, old / newly seen / truly unseen, spurious rate, valid JSON, paired intervals for v3 − v2. All four are regenerated on eval3 and eval2. Held-out: v3 only (adapter on for all six tasks); base, v1c and v2 come from their saved runs. Outputs in new folders under `~/doclm-runs/v3-eval/`.

## C5. Only if adopted

Merged export, merged-vs-adapter agreement on dev3, GGUF Q4_K_M, CPU gate (within 0.03 of v3's eval3 score, spurious ≤ 15%) on a separate port, model card update. Serving and app are **not** switched without the user's explicit approval. If v3 is not adopted, none of C5 is run.

## Changes after registration

### 1. Text sources (2026-11-29, before any dataset was built; no model had seen v3 text)

**Why:** count-only checks showed the registered sources could not build the registered sets. Unused installed packages gave 291 paragraphs, of which only 34 could take a truly-unseen error and 69 a newly-seen one **before** any package cap (35 eval3 documents needed per group). Leftovers of v2's training packages could take a newly-seen error in only 195 paragraphs (500 needed). (v2's train, dev2 and eval2 splits were reproduced exactly from the pool, file for file.)

**New source for all new paragraphs:** a seeded sample (seed 17) of 2,400 Ubuntu 24.04 source packages that are **not installed** and match no v2 pool package by binary or source name, fetched with `apt-get download` from the configured Ubuntu archive (nothing installed, no root), unpacked each into its own folder under `~/doclm-data/v3-debs/`. Man pages and doc text files, v2's filters, 5-gram dedupe against the v2 pool (`scripts/doclm/pool_v3.py`). The installed docstring/README probe pool is not used.

**Split by package (seed 11):** 35% of fresh packages to eval3, 10% to dev3, 55% to train3. Paragraph caps per package: eval3 5, dev3 5, train3 12.

**What this changes in the registered text:**
- The departure ruling above is **withdrawn**: eval3, train3 additions and dev3 new rows now all come from packages unused by train, dev and eval2, split by package, as requested.
- v2's leftover paragraphs are only a fallback if the train-side packages cannot supply 500 newly-seen documents (train3) or 50 (dev3, from dev2's dropped leftovers). Any use is counted in the build report.
- The "Consequence" paragraph no longer applies: eval3 is the same kind of text (mostly man pages) as v2's data. It does **not** test a new text domain.

Kinds, roles, set sizes, composition, decision rule and training are unchanged.

### 2. Build results and label spot check (2026-11-29, before the freeze; no model had seen eval3)

**Pool:** 2,400 packages unpacked, 1,483 new paragraphs from 415 packages, none shared with the v2 pool (`~/doclm-data/v3-staging/FRESH_POOL_REPORT.json`). Package lists: `docs/doclm/V3_PACKAGES.md`.

**Shortfall (accepted, no further downloads or finder changes):**
- train3 got **328** newly-seen documents, not 500, including all 195 that v2's leftover paragraphs could supply (the registered fallback). So train3 is **2,628** documents, **904 empty (34.4%)**.
- dev3 got **46** newly-seen documents, not 50 (17 from dev2's dropped leftovers): 176 rows.
- Newly-seen training errors are uneven: modal_form 200, verb_s 69, extra_apostrophe 58, adverb_form 28, **missing_to 12**.
- Because the leftovers were used, some train3 new paragraphs share packages (not paragraphs) with v2's training or dev text. eval3 does not: all its packages are fresh.
- Hard negatives came out as 177 variants and 123 unchanged paragraphs (variants: contract 91, wording 44, expand 25, british 15, serial_comma 2).

**eval3:** 150 documents (45 clean, 35 per group; 93 with one error, 12 with two), 100 packages. Errors by kind: truly unseen: intro_comma 12, relative_pronoun 11, number_noun 5, missing_article 4, pronoun_case 4. Newly seen: **modal_form 20**, extra_apostrophe 7, adverb_form 3, missing_to 3, verb_s 3. The newly-seen group is mostly one kind.

**Overlap, train3 against eval3 / eval2 / held-out:** no input hit. The only hits are reference-to-reference (5,811 and 2,977), the fixed reason sentences and short identical edits seen in v2; held-out has 0 hits. Highest share of one held document's 5-grams in one training document: 4.2% / 3.8% / 0.0%.

**Spot check by Claude, 40 staged eval3 rows (10 per group), the only time eval3 text was printed:** all gold edits on the 30 errored rows are correct. **The clean set is noisy:** at least 3 of the 10 clean rows hold the author's own mistakes (rows 33, 35, 40), and row 36 is borderline. Some "spurious" edits will therefore be correct ones. This hits all models alike; spurious rates on eval3 are likely overstated. Clean rows were not hand-replaced. Several errored rows also hold authors' own errors besides the injected one. No finder or data change followed the spot check. The sheet for the user's own check is `~/doclm-data/v3/eval3_review.csv`.

### 3. GPU blocked; run order unchanged (2026-11-29)

The attempt to stop `serve_doclm.py` (SIGTERM to PID 1439616) was **denied by the Claude Code auto-mode permission check**. No other way of stopping it or freeing its memory was tried; it is still running. C3 onward therefore waits for the user to free the GPU. `scripts/doclm/run_v3_gpu.sh` (added after the freeze, before any training) runs C3 and C4 exactly as registered, including the variant trigger and the dev3-loss choice, which it writes to a file before any evaluation. It stops no process.

### 4. Evaluation order (2026-11-29, before any training or evaluation)

`run_v3_gpu.sh` now evaluates **eval2 first** and stops before eval3 unless the regenerated base, v1c and v2 means equal the recorded ones. Without this, the one eval3 run could be spent on a broken harness (four adapters on one base has not run on real weights). The rule and the sets are unchanged. If the gate stops the run, the cause is found and reported before anything touches eval3.

**Checked, no conflict found:** 15 of the 300 new hard negatives hold "due to the fact that" with an empty gold list. Of the 186 train3 rows with a v1c `style` edit, none has that phrase in an original or a replacement.

### 5. dev3 smoke test before training (2026-11-29, before any v3 weights existed)

`run_v3_gpu.sh smoke` (`eval3_run.py smoke`) was added: dev3 only, four-adapter switching on the real model with v2's adapter in v3's slot. It passed on all 176 documents. `groups_of` now skips group columns that only some rows have (dev3 mixes two metadata shapes). The adoption rule and the evaluation sets are unchanged.

### 6. CPU quantization gate (2026-11-29, after v3 was adopted, before any quantized model produced a reply)

C5 registered "within 0.03 of v3's eval3 score, spurious <= 15%". At the owner's instruction the quantized model is now compared with **its own unquantized replies on the same set** (the eval3 replies of the bf16 base plus v3 adapter, saved by the adoption run). GO needs all of: (1) quantized mean score >= unquantized mean - 0.03; (2) spurious documents among the same 45 clean documents <= unquantized; (3) valid JSON 100%; (4) the registered 15% spurious cap, kept so nothing registered is loosened. The gate runs once, with `cpu_gate.py run`, on the Q4_K_M file served by llama.cpp on 127.0.0.1:8010. Before it, `cpu_gate.py template` must show the same prompt token ids as the HF path on dev3 rows. eval3 is used here only for this gate; its adoption result is not revisited.

