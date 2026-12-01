# Eval 3 protocol: a low similarity floor, and the model decides

Written and committed **before** the eval 3 questions and before any eval 3 calibration or
comparison run. This file is frozen with the code; deviations go in `DEVIATIONS.md`.

## Design being measured
The similarity gate only skips a model call when retrieval is clearly irrelevant. Otherwise
the model gets the 6 retrieved chunks and decides whether they answer the question, and may
abstain. Verifying that each quote is really in a cited source stays mandatory.

The system prompt is made explicit about abstaining (sources on the topic that do not contain
the answer mean `{"found": false}`). It stays a constant.

## Floor criterion
On the **calibration set**, meaning the existing 153 questions of `calibration.txt`, unchanged
(87 answerable, 66 unanswerable, 6 workspaces):
- The gate's score is the largest cosine similarity among the 6 chunks the app would send.
  Below the floor, no model is called. No full-text signal.
- Floors tried: 0.00 to 1.00 in steps of 0.01.
- **Choose the highest floor that wrongly refuses at most 5% of the answerable questions**,
  pooled: at most floor(0.05 x 87) = 4.
- Report how many unanswerable questions score at or above it: they **reach the model**.

## Embedder comparison (calibration set only)
- Candidates: `all-MiniLM-L6-v2` (current) at `1110a243`, and `bge-small-en-v1.5` at
  `5c38ec7c`. The loser is never run on the eval set.
- bge settings, decided now from its model card: CLS-token pooling, L2 normalised, 512 tokens,
  and the card's suggested instruction `Represent this sentence for searching relevant
  passages: ` added to **questions only**. MiniLM: mean pooling, 256 tokens, no instruction.
  No other variant is tried.
- Each gets its own floor by the criterion above.
- **Better = fewer unanswerable questions reach the model. A tie keeps MiniLM.**
- Also reported, used for no choice: each candidate's recall@1 and MRR on calibration, and its
  wrong refusals when the floor is chosen with one workspace left out and applied to that
  workspace (does 5% hold on unseen workspaces?). The calibration workspaces have about 6
  chunks, so this compares how well the gate separates, not retrieval at scale.

## Eval set
`eval.txt`: new workspaces, **at least 30 chunks each**, new questions, answerable and
unanswerable (marked "near" the workspace's topics or "unrelated"). No question repeats one
from eval 1, eval 2 or calibration (`run.py check`: equal after lowercasing and dropping
punctuation, or 80% or more shared words). Written and hashed (`FROZEN_EVAL.sha256`) before
calibration.

## The run
Once, after the code with the chosen embedder and floor is committed and hashed
(`FROZEN.sha256`). Nothing is retuned or rerun because of what it shows. A run that crashes
before writing results may be repeated after fixing the crash; that goes in `DEVIATIONS.md`.

- Through the real `/ask` route. **No language model:** a script quotes the retrieved sentence
  nearest to the question. **It never abstains**, so every refusal comes from the floor or the
  citation check, and how often a real model would abstain is not measured.
- Settings that do not change retrieval: daily cap raised to 10,000, each workspace's
  hosted-answers switch on, a price of zero for the script.
- Reported, with 95% Wilson intervals: wrong refusals (split: below the floor, or refused by
  the citation check); unanswerable questions that reach the model (all, near, unrelated);
  recall@1, 3, 6, 10 and MRR@20 beside the score of random picks; citation accuracy; leaks.
  Also a check that the app's gate and this rule agree on every question.

## Limits known in advance
- The floor is chosen on workspaces of about 6 chunks and tested on ones of 30 or more. The
  gate sees only the 6 chunks ranked by the combined score, so the 5% bound need not carry
  over; the eval's wrong-refusal count is the test of it.
- One author wrote the code, the data and the questions.
- Questions in one workspace are not independent, so the intervals are likely too narrow.
