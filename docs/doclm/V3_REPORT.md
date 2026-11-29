# docLM v3 report

**Interim (2026-11-29). Verdict: none. v3 has not been trained or evaluated, so there are no v3 results. v2 stays by default.** This is not a negative result: the pre-registered rule has not been applied. This file is to be replaced after the GPU run.

## Why it stopped

The v2 demo server was still running and held about 10.5 of 12 GB of GPU memory. Stopping it was denied by Claude Code's auto-mode permission check. It was left running.

## What exists

| Set | Content |
|---|---|
| eval3, frozen | 150 documents: 45 clean, 35 old-kind, 35 newly-seen, 35 truly-unseen. 100 Ubuntu source packages that gave nothing to the v2 pool |
| train3 | 2,628 documents, 904 empty (34.4%): v2's 2,000 rows, 328 newly-seen, 300 hard negatives |
| dev3 | 176 documents |

- **New kinds, trained:** verb_s, modal_form, missing_to, extra_apostrophe, adverb_form.
- **New kinds, eval3 only:** missing_article, number_noun, pronoun_case, intro_comma, relative_pronoun.
- **Overlap:** no train3 document overlaps eval3, eval2 or held-out. Reference-only hits (fixed reason sentences, short identical edits) exist against eval3 and eval2; none against held-out.
- Rule, splits, hyperparameters and all changes: [V3_PLAN.md](V3_PLAN.md). Packages: [V3_PACKAGES.md](V3_PACKAGES.md). Hashes: [EVAL3_HASH.txt](EVAL3_HASH.txt).

## Weaknesses already known

- **Short of plan:** 328 newly-seen training documents, not 500; only 12 `missing_to` training errors; dev3 has 46 newly-seen documents, not 50.
- **Newly-seen is narrow:** 20 of its 35 eval3 documents contain `modal_form`.
- **Small groups per kind:** missing_article 4, pronoun_case 4, number_noun 5 errors in eval3.
- **Noisy clean set:** at least 3 of 10 checked clean documents hold the author's own mistakes, so spurious rates are likely overstated for every model. This affects rule (b) and the CPU gate's 15% limit.
- **Labels partly checked:** Claude read 40 of 150 eval3 rows (all gold edits on the 30 errored ones were correct). The user's own check is open.
- **Same kind of text:** mostly man pages, like v2's data. Injected errors only.

## Not verified

`eval3_run.py` has run only with a fake model; switching among four adapters on real weights is untested. Licences of the downloaded packages were not reviewed. C5 was not run, and no llama.cpp, GGUF tooling or earlier CPU gate was found.
