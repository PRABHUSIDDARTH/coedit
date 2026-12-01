# Second eval (history)

**The set ran at commit `0a03b59`** (code frozen at `f4faf6c`). `results.json` is the unchanged
output of that single run. It does not describe the current code.

- The files were moved here unedited. Paths inside `FROZEN.sha256` are those of `0a03b59`; to
  check or rerun, use that commit.
- Its calibration set, `../calibration.txt`, is unchanged and is used again by eval 3. Its rule
  module and runner are in git history at that commit.
- Rule chosen: cosine similarity >= 0.43, to refuse at least 85% of unanswerable questions
  before any model call. Result: 31 of 63 answerable questions wrongly refused. Eval 3 changes
  the design (see `../PROTOCOL.md`).
- One deviation is not listed in `PROTOCOL.md`: its second secondary measure (all eval
  documents in one workspace) was added after the protocol's first commit, in `ca59000`, before
  any calibration, and was used for no decision.
