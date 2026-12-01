# First eval (history)

**Run on commit `4236fc4`, before later changes to the retrieval code.** `results.json` is the
unchanged output of that single run. It does not describe the current code.

- The files here were moved, not edited. The paths inside `FROZEN.sha256` are those of
  `4236fc4`; to check or rerun, use that commit.
- Its threshold (0.34, cosine only, chosen on 24 questions) wrongly refused 11 of 46
  answerable questions. That led to the second eval, which uses new calibration and test sets
  and reuses none of these questions (see `../PROTOCOL.md`).
