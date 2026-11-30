# docLM v3 report

**2026-11-29/30. Verdict under the pre-registered rule: ADOPT v3.** All five criteria pass. **v3 is not served: Coedit still runs v2**, and switching needs the owner's approval. The CPU (Q4_K_M) version of v3 **failed** its gate; a later diagnostic passed a Q8_0 version on the same checks: [CPU_SERVING.md](CPU_SERVING.md).

Read the verdict together with [How much the generalisation result bears](#how-much-the-generalisation-result-bears): it is much weaker than "SUPPORTED" sounds.

Rule, splits, hyperparameters and every change: [V3_PLAN.md](V3_PLAN.md) (pre-registered in 97517c1, before any data). Evaluation ran at commit b47b7e7. All numbers are aggregates. Scores are the mean per-document score of `scoring.py` (unchanged), greedy decoding, bf16 base; intervals are percentile bootstrap 95% (1,000 resamples, seed 5), resampling documents one by one.

## The rule

| Criterion | Result | |
|---|---|---|
| a. eval3, paired v3 − v2 interval above 0 | +0.0803 [+0.0392, +0.1245] | pass |
| b. eval3 spurious, v3 ≤ v2, same 45 clean documents | v3 2, v2 5 | pass |
| c. v3 valid JSON 100% | eval3 100%, eval2 100% | pass |
| d. eval2 v3 ≥ 0.7383 | 0.7708 (v2 0.7583) | pass |
| e. held-out (adapter on, all six tasks), v3 not below v2 | overall 0.6654 vs 0.5908; suggest_edits 0.5938 vs 0.5938 | pass |

Before eval3 was run, the harness gave base, v1c and v2 their recorded eval2 means again exactly.

## eval3 (150 new documents)

| Group (documents) | base | v1c | v2 | v3 | paired v3 − v2 |
|---|---|---|---|---|---|
| all (150) | 0.088 | 0.464 | 0.673 | 0.753 | +0.080 [+0.039, +0.125] |
| clean (45) | 0.000 | 0.689 | 0.889 | 0.956 | +0.067 [0.000, +0.156] |
| with errors (105) | 0.125 | 0.367 | 0.581 | 0.667 | +0.086 [+0.034, +0.140] |
| old kinds (35) | 0.130 | 0.444 | 0.827 | 0.879 | +0.052 [−0.034, +0.146] |
| newly seen, trained in v3 (35) | 0.123 | 0.444 | 0.647 | 0.786 | +0.139 [+0.043, +0.253] |
| truly unseen (35) | 0.123 | 0.214 | 0.268 | 0.336 | +0.068 [+0.007, +0.157] |

The clearest gain is on the kinds v3 was trained on.

## How much the generalisation result bears

The plan registered a separate claim: v3 generalises better to truly-unseen kinds only if that paired interval is above 0. It is, so **under the registered test the claim is SUPPORTED**. The following breakdown was done **after** seeing the result and changes no verdict.

- **31 of the 35 documents scored the same** for v3 and v2. v3 was higher on 4, v2 on none.
- **Most of the gain is one kind.** Of the summed difference of 2.38 over the 35 documents, 2.00 comes from four documents whose only kind is `number_noun` (11 `relative_pronoun` documents give the other 0.38). Without the five documents containing `number_noun` (one is mixed and scored the same), the difference is **+0.013 [0.000, +0.033]** on 30 documents.
- **No progress on others:** `intro_comma` and `missing_article` score 0 for v1c, v2 and v3 (base is 0 or near it); `pronoun_case` is 0.5 for v2 and v3.
- **eval2 points the other way.** Its 36 documents with kinds neither v2 nor v3 trained on (`swap_words`, `word_form`) give v3 − v2 = **−0.086 [−0.183, +0.009]**: v2 higher on 5 documents, v3 on 1; `word_form` fell from 0.94 to 0.79 (17 documents). This was not a rule criterion, and the interval includes 0, but it bears directly on the goal.

**Plain reading:** v3 is better at the five kinds added to its training. There is no good evidence that it handles new kinds of error better in general.

## Spurious edits, against v2 on the same clean documents

| Set | clean documents | v2 changed | v3 changed | paired clean-score difference |
|---|---|---|---|---|
| eval3 | 45 | 5 | 2 | +0.067 [0.000, +0.156] |
| eval2 | the same 45 for both | 5 | 4 | +0.022 [0.000, +0.067] |

v3 is no worse on either set. Both intervals touch 0, so an improvement is **not established**. The clean sets are noisy (see Limits), so the percentages (4.4% and 11.1% on eval3) are not absolute error rates.

## eval2 (re-check, not a tuning set)

| | base | v1c | v2 | v3 |
|---|---|---|---|---|
| all (150) | 0.107 | 0.550 | 0.758 | 0.771 |
| seen kinds only (114) | 0.076 | 0.590 | 0.830 | 0.874 |
| with unseen kinds (36) | 0.205 | 0.425 | 0.530 | 0.444 |
| valid JSON | 96.7% | 99.3% | 100% | 100% |

Paired v3 − v2 on all 150: +0.013 [−0.032, +0.058], so no detectable difference.

## Held-out (50 tasks, Claude-drafted, not human-reviewed)

Overall 0.6654 against v2's 0.5908: paired +0.075 [−0.017, +0.173], which includes 0. `suggest_edits` (8 tasks) is a **tie** at 0.5938. v3 ran with its adapter on for all six tasks, as v2's saved replies were produced. That is not how the app serves a docLM adapter (only `suggest_edits`), so the other five tasks say nothing about the app.

## Training and checks

- v2's recipe with `train_lora.py` unchanged: 4-bit QLoRA, 2,628 training and 176 dev rows, 2 epochs, 330 steps, seed 5. Best dev3 loss 0.0341 at step 300 of 330, so the **3-epoch variant did not trigger** and only one model was trained.
- **Wall-clock:** 1,113 s training (1,122 s with model loading), 23:02:54 to 23:21:36 on 2026-11-29.
- **Peak VRAM:** torch 6,321 MiB allocated, 6,746 MiB reserved; whole GPU sampled once a second, 7,346 MiB, which includes about 336 MiB used by the desktop.
- **Evaluation:** about 32 minutes for eval2, eval3 and held-out.
- **Four-adapter smoke test** (dev3 only, about 32 minutes, before training): with v2's adapter in v3's slot, 0 of 176 v3 replies differed from v2's; adding the fourth adapter changed 0 of 176 replies for base, v1c and v2; v2 differed from base on 176 and from v1c on 109, so switching took effect.
- **Merged export** `~/doclm-models/docLM-v3-merged`: on dev3, 174 of 176 replies identical to the adapter's; 1 document scored differently (mean 0.8728 adapter, 0.8671 merged). `MERGE_CHECK.json` carries a note naming "dev2": that string is fixed in the script; dev3 was used. dev3 chose the checkpoint, so these are not performance figures.

## Limits

1. **Low power on unseen kinds:** 35 documents; between 4 and 12 errors per kind (`intro_comma` 12, `relative_pronoun` 11, `number_noun` 5, `missing_article` 4, `pronoun_case` 4); per-kind intervals are not corrected for the number of comparisons.
2. **Uneven newly-seen group:** `modal_form` is in 20 of its 35 documents (it rose from 0.84 to 0.95). `adverb_form`, `missing_to` and `verb_s` have 3 each; `missing_to` scores 0 for v3 although trained (12 training errors). train3 got 328 newly-seen documents, not the planned 500.
3. **Noisy clean documents:** at least 3 of 10 checked clean eval3 documents hold the author's own mistakes, so some "spurious" edits are correct ones. This affects every model.
4. **Same kind of text:** mostly man pages, like v2's data, with machine-injected errors. No other text domain and no errors people really made.
5. **Package licences unchecked:** the new text comes from downloaded Ubuntu packages whose licences were not reviewed. The data and packages are not committed or published; do not publish them without that review.

Also: documents are resampled one by one although several can share a source package. Claude read 40 of the 150 eval3 rows before the freeze; the owner's own label check (`~/doclm-data/v3/eval3_review.csv`) is not recorded as done.

**eval3 has now been used three times** (the adoption run, the Q4_K_M gate, and the Q8_0 confirmation in the CPU diagnostic), aggregates only. Do not use it again for any decision.
