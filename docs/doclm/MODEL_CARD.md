# Model card: docLM (v2 in use; v3 evaluated, not deployed)

> **v2 is the model Coedit serves and was demoed with** (locally: Coedit is not deployed anywhere). A later model, v3, passed its pre-registered adoption rule but is **not deployed**; see [docLM v3](#doclm-v3-passed-the-rule-not-deployed) at the end. Everything above that section is about v2.

> **Early preview.** docLM does one thing, `suggest_edits`: it proposes edits that a person accepts or rejects. Its measurements come from machine-injected errors, and it did not score higher than the untuned base overall on the held-out set.

## Headline numbers

| Measure (details and caveats below) | Result |
|---|---|
| eval2 mean score, 150 documents, 95% bootstrap interval: untuned base | 0.107 [0.072, 0.149] |
| … previous adapter (v1c) | 0.550 [0.476, 0.627] |
| … **v2** | **0.758 [0.697, 0.817]** |
| v2 on the 36 documents with error kinds not seen in training | 0.530 [0.384, 0.676]. Its gain over v1c there, 0.105 [-0.005, 0.216], is **not significant** |
| v2 proposes edits on documents that need none (eval2) | 11.1% |
| Held-out set overall, 50 tasks: v2 against the untuned base | 0.591 against 0.597: **not improved** |

## What it is

- **Base model:** Microsoft Phi-4-mini-instruct.
- **Adapter:** LoRA, r=16 (alpha 32), trained with 4-bit QLoRA on `qkv_proj`, `o_proj`, `gate_up_proj` and `down_proj`.
- **Training run:** 2,000 documents, 2 epochs, 250 steps, batch 8 with 2 accumulation steps, 854.6 s. The saved adapter is step 200, the lowest dev2 loss (0.0271; final step 250: 0.0275).
- **Evaluation setup:** bf16 base plus adapter, greedy decoding, at most 512 new tokens.

## Supported task

`suggest_edits` only: given a short plain-prose English document, reply with one JSON object listing edits (`location`, `original`, `replacement`, `reason`), or an empty list.

`scripts/doclm/serve_doclm.py` turns the adapter on only for this task. Every other request runs on the untuned base with the adapter disabled.

**Why only this task:** the adapter was trained on nothing else, and the held-out set gave no reason to use it elsewhere. With the adapter on for all six task types it did not beat the base overall (0.591 against 0.597); on `critique` its mean was lower (0.743 against 0.890), and on the others it was level or the difference was small against wide intervals. On `suggest_edits` its held-out mean was higher (0.594 against 0.406), but that is 8 examples with intervals that overlap widely, so the case for the adapter rests mainly on eval2.

## Training data

| Part | Documents | What it is |
|---|---|---|
| Human text | 1,200 | Paragraphs from documentation installed on one Linux machine, with errors injected by code (man pages 803, `/usr/share/doc` files 361, info manuals 30, Python package METADATA 6) |
| v1c | 800 | Model-generated passages (Phi-4-mini) with errors injected by code, after a cleaning pass; sampled from the v1c training set |

30.2% of the 2,000 documents have no errors.

| Injected error kind | Human-text part | All training data |
|---|---|---|
| Typo | 30% | 32.7% |
| Doubled word | 10% | 22.4% |
| Agreement | 20% | 13.6% |
| Confusable word | 20% | 11.2% |
| Style (optional edit) | 0% | 6.3% |
| Punctuation | 10% | 5.6% |
| Article or preposition | 10% | 5.6% |
| Tense | 0% | 2.6% |

**Tense was not trained on human text** (the documentation had almost no sentences with a past-time marker), and eval2 has no tense errors. The tense share above comes from the v1c part. Nothing below measures tense on human text.

### Provenance and licences

- **Human text:** system man pages, files under `/usr/share/doc`, info manuals and package METADATA. These come from many packages under **mixed licences**. Licences were not reviewed per file, and whether they place conditions on trained weights has not been assessed. "Human-written" rests on the kind of source; it was not verified.
- **The training and evaluation data is not redistributed.** It is not in this repository.
- **Base model licence:** MIT (Copyright Microsoft Corporation; `LICENSE` and `license: mit` in the base model's files). Its `NOTICE.md` also carries a third-party notice for flash-attention (BSD 3-Clause). The merged export includes both files.

## eval2

150 documents built from packages not used in training or dev: human text with injected errors. 45 have no errors, 90 have one and 15 have two. Besides the training kinds, it has two kinds the human-text training data never had: swapped adjacent words and wrong word forms. `seen_kinds_only=false` marks the 36 documents with at least one of those two (some also contain other kinds); `true` includes the 45 documents with no errors. Single run, no tuning afterwards.

Mean score from the project's scorer, with 95% bootstrap intervals (1,000 resamples):

| Subset (n) | Base | v1c adapter | v2 adapter |
|---|---|---|---|
| All (150) | 0.1067 [0.0723, 0.1486] | 0.5501 [0.4756, 0.627] | 0.7583 [0.6972, 0.8167] |
| No edits needed (45) | 0.0 [0.0, 0.0] | 0.8222 [0.7111, 0.9111] | 0.8889 [0.8, 0.9778] |
| Edits needed (105) | 0.1524 [0.1029, 0.2106] | 0.4334 [0.3475, 0.5255] | 0.7024 [0.6262, 0.7778] |
| seen_kinds_only=true (114) | 0.0756 [0.0424, 0.1137] | 0.5896 [0.5037, 0.6691] | 0.8304 [0.7654, 0.8904] |
| seen_kinds_only=false (36) | 0.205 [0.1026, 0.318] | 0.4248 [0.2847, 0.5602] | 0.5301 [0.3843, 0.6759] |
| Edits needed, seen kinds only (69) | 0.125 [0.0735, 0.1936] | 0.4379 [0.3322, 0.5484] | 0.7923 [0.6981, 0.8756] |

Answering "no changes" every time (not a model) scores 0.3 on all 150.

| | Base | v1c | v2 |
|---|---|---|---|
| Valid JSON | 96.7% | 99.3% | 100.0% |
| **Spurious-edit rate** (proposes edits when none are needed) | 97.8% | 17.8% | 11.1% |

Paired differences on the same documents:

| Subset | v2 minus base | v2 minus v1c |
|---|---|---|
| All | 0.6516 [0.5742, 0.7208] | 0.2083 [0.1405, 0.2708] |
| No edits needed | 0.8889 [0.8, 0.9778] | 0.0667 [-0.0222, 0.1778] |
| seen_kinds_only=false | 0.3251 [0.1671, 0.4886] | 0.1053 [-0.0046, 0.2164] |

**Unseen kinds:** on the 36 documents with unseen error kinds, v2's lead over v1c is **not significant** (the interval includes 0). The same is true on documents that need no edits.

v2 replies scoring below 1.0: 43. By category (one reply can be in several): extra edit 21, wrong replacement 17, missing edit 14, ambiguous quote 8, invalid JSON 0, quote not found 0.

## Held-out set (for information only)

A frozen, Claude-drafted held-out set of 50 tasks, **not human-reviewed**, with only **8 or 9 examples per task**. It had already been used once (base and v1c) before v2 was run on it once. Nothing was tuned or chosen with the v2 result. The intervals are unpaired, so comparing them is not a significance test.

The v2 column has the adapter **on for all six tasks**. The scoped server does not work that way: for every task except `suggest_edits` it runs the base, so the base column is the one that matches served behaviour for those tasks.

| Task (n) | Base | v1c adapter | v2 adapter |
|---|---|---|---|
| suggest_edits (8) | 0.4062 [0.1562, 0.6875] | 0.4688 [0.1562, 0.7812] | 0.5938 [0.2812, 0.875] |
| summarize (8) | 0.1383 [0.005, 0.305] | 0.075 [0.0, 0.225] | 0.2 [0.0, 0.475] |
| agents_md (8) | 0.4375 [0.1875, 0.75] | 0.3125 [0.0625, 0.5625] | 0.4375 [0.1875, 0.6875] |
| architecture_md (8) | 0.875 [0.625, 1.0] | 0.75 [0.5, 1.0] | 0.75 [0.5, 1.0] |
| critique (9) | 0.8895 [0.821, 0.9463] | 0.8617 [0.7852, 0.9309] | 0.7432 [0.5358, 0.8963] |
| rewrite (9) | 0.7778 [0.5556, 1.0] | 0.7778 [0.4444, 1.0] | 0.7778 [0.5556, 1.0] |
| **overall (50)** | 0.5972 [0.4579, 0.7121] | 0.5521 [0.4243, 0.6752] | 0.5908 [0.4616, 0.7063] |

Overall, v2 did not score higher than the base on this set. On `suggest_edits`, 7 of the 8 examples need edits (v2 0.5357, base 0.4643) and 1 needs none.

## Overlap checks

Checker: word 5-grams, threshold 0.4.

- **Training data against the held-out set:** `OK: no overlap (2000 training vs 50 held-out)`.
- **Training data against eval2: the checker did not report OK.** It reported `OVERLAP: 2977 hits`. All compare one gold answer with another. With the fixed `reason` sentences blanked, 501 remain, all matches of short identical edits. No hit involves a document; the highest share of an eval2 document's 5-grams found in one training document is 3.6%.

## Merged export

`docLM-v2-merged` is the adapter merged into the bf16 base. Against base plus adapter on the 100 dev2 documents: 94 replies identical (94%), 1 document with a different score, mean score 0.8708 (adapter) and 0.8808 (merged), mean absolute score difference 0.01. dev2 chose the checkpoint, so these two means show how closely the models match; they are **not** a performance figure. eval2 and held-out numbers were measured on base plus adapter, not on the merged weights.

The merged weights are one model with the adapter always on. They are **not** scoped: use them for `suggest_edits` only.

## Caveats

- **Same distribution:** eval2 uses the same kind of text from the same machine, and mostly the same error injector, as the human training data. It does not show performance on other text or on errors people actually make. The earlier v1c adapter scored far higher on its own dev set than on the held-out set.
- **Correlated documents:** several eval2 documents can come from one package, and the bootstrap ignores this, so the intervals may be too narrow. Subset intervals are not corrected for the number of comparisons.
- **Unverified clean documents:** documents with "no errors" were filtered for spelling, format and article use only. They may contain the authors' own grammar mistakes, so some "spurious" edits may be correct.
- **Few errors per document:** no eval2 document has more than two injected errors.
- **Cap departures in training:** typo and agreement took over the unused tense share, and the v1c part raises the combined doubled-word share.

## Intended use and limitations

- **Intended use:** local, experimental suggestions for mechanical errors in short English technical prose, **reviewed by a person** before being applied.
- **Not for:** the other five tasks, automatic application of edits, or any use where a wrong or missed edit matters.
- **Untested:** long or multi-paragraph documents, code, lists, tables, non-English text and non-technical writing.
- **In Coedit (early preview):** the "Fix mistakes" button in documents, off unless `DOCLM_URL` is set. Nothing is applied until a person accepts it. If docLM fails, `DOCLM_FALLBACK=none` (the default) shows an error and sends the document nowhere else. With a provider set there, the document goes to that third-party API, with the user's own key, only for an API request that carries `allow_fallback: true`; the editor does not send it yet. The founder survey also needs `DOCLM_URL`, but its simulated respondents run on the **untuned base** with the adapter off.

## Known limitations

- **A suggestion can be wrong and still apply cleanly.** In a 20-sentence regression run on 2026-11-29 ([results](../FIX_FIXTURE_RESULTS.md)), 19 results matched; in the other (`fix-10`), accepting the suggestion would have **deleted a word** ("apiary needs a extra hive" became "apiary needs a hive"). Those sentences are short, AI-written and close to the training errors, so 19 of 20 is not a measure of quality.
- **It can propose edits to correct text** (11.1% of clean eval2 documents).
- **Weaker on error kinds it was not trained on** (0.530 on that subset; gain over the previous adapter not significant), and eval2 has no tense errors.
- **Only machine-injected errors were measured**, on documentation-style English. Nothing measures errors people actually make.
- **The held-out set is Claude-drafted, not human-reviewed, and small.**
- **Long documents:** Coedit sends only the first 4,000 characters, and the model replies with at most 512 tokens. Long or multi-paragraph quality is untested.
- **Placing an edit:** Coedit applies a suggestion only when it can tell which words are meant (whole words, plus the model's sentence number when there are several). Otherwise it is shown as ambiguous.
- **The merged export was not served in Coedit.** The provided servers need an adapter folder or sharded weights, and the export is a single file.

## docLM v3 (passed the rule, not deployed)

v3 passed all five criteria of its [pre-registered rule](V3_PLAN.md). It is **not deployed**: the app and the model server still use v2. Same recipe as v2, with 628 more training documents (328 with five added error kinds, 300 hard negatives). Full results: [V3_REPORT.md](V3_REPORT.md).

| Measure | v2 | v3 | v3 − v2, paired 95% bootstrap interval |
|---|---|---|---|
| eval3 mean score, 150 new documents | 0.673 | 0.753 | +0.080 [+0.039, +0.125] |
| eval3, the five error kinds added in v3 (35) | 0.647 | 0.786 | +0.139 [+0.043, +0.253] |
| eval3, kinds v2 already trained on (35) | 0.827 | 0.879 | +0.052 [−0.034, +0.146] (includes 0) |
| eval3, kinds neither trained on (35) | 0.268 | 0.336 | +0.068 [+0.007, +0.157] (see below) |
| eval2, kinds neither trained on (36) | 0.530 | 0.444 | −0.086 [−0.183, +0.009] |
| eval2, all 150 | 0.758 | 0.771 | +0.013 [−0.032, +0.058] (no detectable difference) |
| eval3 clean documents changed, of the same 45 | 5 | 2 | not established (clean-score difference [0.000, +0.156]) |
| Held-out overall, adapter on for all six tasks | 0.591 | 0.665 | +0.075 [−0.017, +0.173] (includes 0); `suggest_edits` tied |

**What this supports:** v3 is better at the error kinds added to its training.

**No claim of better generalization to unseen kinds.** The registered test for that claim on eval3 did pass (+0.068, interval above 0), but a breakdown made after seeing the result shows it is not convincing evidence: 31 of the 35 documents scored the same, most of the summed gain is four documents of one kind (`number_noun`), and without the five documents containing that kind the difference is +0.013 [0.000, +0.033]. On eval2's 36 documents with unseen kinds, v3 scored **lower** (−0.086, interval −0.183 to +0.009, which includes 0).

**Spurious edits:** v3 changed no more clean documents than v2 on eval3 (2 against 5) or eval2 (4 against 5). **An improvement is not established.**

**Limits of eval3:**

- **Low power on unseen kinds:** 35 documents, 4 to 12 errors per kind; per-kind results are not corrected for the number of comparisons.
- **Uneven newly-seen group:** `modal_form` is in 20 of its 35 documents. `adverb_form`, `missing_to` and `verb_s` have 3 each, and v3 scores 0 on `missing_to` although it was trained (12 training errors).
- **Noisy clean documents:** at least 3 of 10 checked hold the author's own mistakes, so some "spurious" edits are correct ones.
- **Same kind of text** as the training data (mostly man pages) with machine-injected errors. No errors people actually made.
- **Package licences unchecked:** the added text comes from Ubuntu packages whose licences were not reviewed. Neither the data nor the weights are published here.

**Other:** merged export `docLM-v3-merged` matched the adapter's reply on 174 of 176 dev3 documents.

**CPU:** the Q4_K_M (GGUF) version scored 0.698 against the unquantized 0.753 on eval3: **failed, cause not yet diagnosed**. A later diagnostic found no fault in tokenization, chat template or settings and points to, but does not prove, accuracy lost in the Q4_K_M quantization itself; why it shows on eval3 and not on dev3 is unknown. In that diagnostic a larger Q8_0 file passed the same checks (0.7525). No CPU model is used by Coedit, and v2 has no CPU result. See [CPU_SERVING.md](CPU_SERVING.md).
