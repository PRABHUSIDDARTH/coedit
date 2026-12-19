# Load tests L1-L4

Scripts for tests L1-L4 of `docs/SCALE_AUDIT.md`. **Staging only**: they create documents, hold thousands of
sockets and, for L1, hammer the API. Never point them at production, and never at a stack whose data you keep.

```
cd sync && npm ci
export ORIGIN=https://staging.example SYNC_URL=wss://staging.example/sync   # SYNC_URL: see scripts/smoke.ts
export LOAD_EMAIL=load@example.com LOAD_PASSWORD=...  LOAD_REGISTER=1       # register once, then drop LOAD_REGISTER

npx tsx scripts/load/l1_api.ts    --users 500  --seconds 120
npx tsx scripts/load/sync_load.ts --sockets 2000 --docs 200 --seconds 120 --edit-hz 0.1            # L2
npx tsx scripts/load/sync_load.ts --sockets 50   --docs 1   --seconds 60  --edit-hz 2              # L3 (hot doc)
npx tsx scripts/load/sync_load.ts --sockets 200  --docs 200 --seed-kb 200 --seconds 600 --edit-hz 0.2   # L4
```

Each prints latency percentiles and PASS/FAIL against the pass lines in the audit. Notes:
- Raise `RATE_LIMIT_*` on staging for L1; sign-in is limited per address and the script logs in once.
- Run the loader on its own machine for real numbers. One host's clock is used for edit-to-peer latency, so
  keep all sockets in ONE loader process; for more than ~10k sockets run several loaders against different
  document sets and add the results.
- L4 prints nothing about the database. Read write volume yourself over the same window:
  `select pg_stat_reset()` and `select pg_current_wal_lsn()` before, then `n_tup_upd` of `doc_states`
  and `pg_wal_lsn_diff(pg_current_wal_lsn(), '<before>')` after.

## First measurement (sandbox, 4 cores, loader and stack on one host: indicative only)

| Run | Result |
|---|---|
| L1, 50 users, 10 s | 211 req/s, tree p95 75 ms, 0 errors |
| L2-style, 500 sockets on 50 documents, 30 s | 500/500 synced, connect p95 35 ms, edit-to-peer p95 2 ms, no closes |
| L4-style, 10 documents of 100 KB (random text), one edit/s each, 30 s | 23 `doc_states` writes, **5.4 MB of WAL**: about 180 KB of WAL for each flush of a ~100 KB document, whatever the size of the edit |

The last row is audit gap G1 measured: at that rate 2,000 active 100 KB documents flushing every 10 s would
write ~36 MB/s of WAL, ~3 TB a day, for typing. Sockets are not the first limit; whole-state writes are.
