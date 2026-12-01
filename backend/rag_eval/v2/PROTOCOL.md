# Eval 2 protocol: choosing the refuse/answer rule

Written and committed **before** the eval 2 questions, the calibration set and any
calibration run. Changes after that are listed under "Deviations", with their commit.

## Question
Should the full-text signal take part in the decision to answer or to refuse before any model
is called? The first eval's gate used cosine similarity only and wrongly refused 11 of 46
answerable questions.

## Data
- **Calibration** (`calibration.txt`): at least 150 questions, answerable and unanswerable, over
  at least 6 synthetic workspaces. Used to choose the rule.
- **Eval** (`eval.txt`): other synthetic workspaces on other topics, with new questions. It is
  written and hashed (`FROZEN_EVAL.sha256`) before calibration, and run once.
- No question text may repeat between the first eval, calibration and eval (checked by
  `run.py check`: equal after lowercasing and dropping punctuation, or 80% or more shared words).
- Unanswerable questions are marked "near" (on the workspace's topics) or "unrelated".

## Signals (over the 6 chunks that would be sent to the model)
- `s_i`: cosine similarity of chunk i.
- `r_i`: `ts_rank_cd(..., 32)` of chunk i for the OR of the question's words (0 to 1).
- `c_i`: coverage, the share of the question's distinct lexemes found in chunk i.

## Rule families
| | Answer if | Grid |
|---|---|---|
| A, cosine only | max s_i >= t | t 0.00 to 1.00 by 0.01 |
| B, blend with rank | max (s_i + w r_i) >= t | w 0.05 to 0.50 by 0.05; t 0.00 to 1.50 by 0.01 |
| C, blend with coverage | max (s_i + w c_i) >= t | same as B |
| D, either | max s_i >= t, or max c_i >= k | t as A; k in 0.34, 0.50, 0.67, 0.75, 0.80, 1.00 |

## Criterion
**Fewest wrongly refused answerable questions, subject to refusing at least 85% of the
unanswerable ones** (all pooled).

- **Parameters within a family:** apply the criterion. Ties: more unanswerable refused, then less
  weight on full text (smaller w, larger k), then the higher t.
- **Between families:** leave one calibration workspace out at a time, fit each family on the
  rest by the criterion, apply it to the one left out, and pool the held-out decisions.
  A family is eligible if its pooled held-out refusal of unanswerable questions is at least 85%.
  Among eligible families take the fewest held-out wrong refusals. **A full-text family (B, C or
  D) replaces A only if it is strictly better; any tie goes to A.** Ties among B, C and D go in
  that order.
- **If no family is eligible:** take the family with the most held-out unanswerable refusals,
  then the fewest wrong refusals, with the same preference for A on ties.
- The chosen family is then refitted on all calibration questions. That rule goes into the code.
- If no parameter setting at all reaches 85% on some fit, that fit uses the setting with the most
  unanswerable refused.

Reported with the choice: for each family, the held-out counts, and on all calibration data the
fewest wrong refusals reachable at 60, 70, 80, 85, 90 and 95% unanswerable refusal.

## The eval run
Once, after the code with the chosen rule is committed and hashed (`FROZEN.sha256`, which also
covers the eval and calibration files, this protocol, the runner and the retrieval code).
Nothing is changed or rerun because of what it shows. A run that crashes before writing results
may be repeated after fixing the crash; that is then listed under "Deviations".

- Through the real `/ask` route with the real embedder. **No language model:** a script quotes
  the retrieved sentence nearest to the question, so it answers whenever the rule lets it.
- Settings for the run, which do not change retrieval: the daily question cap raised to 10,000,
  each eval workspace's hosted-answers switch on, and a price of zero for the scripted answerer.
- Reported: wrong refusals; unanswerable refused (all, near, unrelated); recall@1, 3, 6, 10 and
  MRR@20 beside the score of random picks; citation accuracy of the scripted answerer; leaks.
  Proportions with 95% Wilson intervals.
- **Secondary, decided now, used for no choice:** the same eval questions scored by the gate
  alone under (a) family A as fitted on all calibration data and (b) the first eval's rule
  (cosine >= 0.34).

- **Second secondary, added after the eval questions were written and before any calibration:**
  the workspaces are small (the eval set has 35 chunks, 8 to 10 each) and the gate uses a
  maximum over chunks, so size should matter. The same questions are also scored by the gate
  with all eval documents put in one workspace. It is used for no choice.

## Limits known in advance
One author wrote the code, both data sets and all questions, in one style, so calibration and
eval resemble each other more than either resembles real use. Questions in one workspace are
not independent, so the intervals are likely too narrow.

## Deviations
None yet.
