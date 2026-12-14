# Handoff, unattended run of 2026-12-11

## Stage 1: lock-path leakage gap (status block 1)
- Done: `run_lock(..., reader_factory=PointInTimeReader)` in `nowcaster/src/nowcaster/lock.py`
  (default unchanged; the guard's refuse-only reader is not injectable, RUN-LOG D2).
- New test `tests/leakage/test_lock_snapshot.py`: real lock path, scratch DB and scratch ledger dir;
  planted (a) available_at == now, (b) available_at > now, (c) ingested after now; control row.
- Bare runs, exit codes (2026-12-11, local, SQLite + Postgres scratch schema):

  | Run | Result | Exit |
  |---|---|---|
  | `uv run pytest tests/leakage -q` | 182 passed | 0 |
  | `--reader=leaky-le` | 15 failed (2 in test_lock_snapshot) | 1 |
  | `--reader=leaky-nofilter` | 25 failed (2 in test_lock_snapshot) | 1 |
  | `--reader=leaky-period` | 24 failed (2 in test_lock_snapshot) | 1 |
  | `--reader=leaky-ingested` | 8 failed (2 in test_lock_snapshot) | 1 |

- `01-10-SUMMARY.md` written from 105a86d, cbef68c, 3fe21cb, 96b0e60.
- Commit: `1f4d91f`. Push and CI: see the Stage 1/2 push block below.

## Stage 2: 02-14 go-live prep (status block 2)
- `tests/scripts/test_weekly_schedule_path.py` (9 passed) and `tests/ledger/test_weekly_rehearsal.py`
  (6 passed on SQLite): weekly path proven without a live write.
- `docs/OPERATIONS.md`: full fire-time list and observed scheduler delays.
- `.planning/phases/02-the-record-runs-itself/02-14-EVIDENCE.md`, `docs/GO-LIVE-CHECKLIST.md`.
- STATE.md and ROADMAP.md: 02-14 AWAITING HUMAN SIGN-OFF. LOCKS_ENABLED not set.
- Commit: `4a9553e`; blockers `39dd200` (`.planning/BLOCKERS.md`).

## Invariants
`ledger/` unchanged (seq 0-3, head 5ce23711...ef7ed2); LOCKS_ENABLED unset.

## 02-14 rehearsal close-out (status block 8, 2026-12-13/14; `main`)
(Status blocks 3-7 are on branch `phase-3`; this file on `main` had blocks 1-2 only.)
Owner-authorized rehearsal dispatches and temporary rehearsal callers on `main`; evidence in
`.planning/phases/02-the-record-runs-itself/02-14-EVIDENCE.md` section 6.
- Scratch chain recreated: one rehearsal rules record (run 49031470923), owner-approved; no live rules.
- A4 CONFIRMED: probe run 49094180424 (event schedule), `resolved: event=schedule action=predict
  mode=rehearsal kind=weekly ticker= quarter=Q3FY27`, success, rehearsal seq 5-7, PASS. It fired
  11h21m after the first eligible slot, once in about 21h.
- Storm: 49032422328 / 49032428197 / 49032432634, serialised in group `ledger`, all success, seq 1-3.
- Pair: lock 49032737079 (seq 4) + watchdog upgrade 49032743390 (`ledger-proofs`, overlapped),
  both success. The watchdog `check` job was red only because the empty scratch schema had no
  collector runs (issue #3); closed by collect 49033327211 + watchdog 49033756513.
- Scratch chain at `rehearsal-ledger` 910c013: PASS, 8 records, head seq 7 `b4b490eb...89f8`.
- Temporary callers: added b8b93db, removed fbd2251. Gate test `1 passed`; workflow list is the
  six production workflows.
- Final-lock margin: not preregistered. Branch `final-lock-margin` (commit 49365cf; CI
  49035474017 green): A 138h43m / B 96h13m before reveal, watchdog final alert 112h. NOT merged;
  the owner decides (checklist step 1.4), before Fri 25 Dec 23:47 UTC if adopted.
- Dropped `calledit_test_01ce6869951d` (test schema, no dependants). Another leftover test schema
  `calledit_test_b3782b020320` exists, not touched.

### Needs the owner
1. Merge `final-lock-margin` or not (checklist step 1.4).
2. R7: confirm the GitHub failure emails arrived (the rehearsal watchdog's red run on
   2026-12-12 22:11 UTC and issue #3 are recent examples).
3. Then the go-live variables per docs/GO-LIVE-CHECKLIST.md (LOCKS_ENABLED last). Still unset.
4. Optionally drop `calledit_test_b3782b020320`, `calledit_rehearsal` and branch `rehearsal-ledger`.

## Invariants (checked 2026-12-13 19:25 UTC)
`ledger/` byte-identical (ledger.jsonl SHA-256 f226643c...0893, tree dde5b0f0; seq 0-3, head
5ce23711...ef7ed2); no repository variables set; LOCKS_ENABLED unset locally; `phase-3` / PR #2 untouched.

## Go-live (status block 9, 2026-12-14; `main`)
Owner-authorized (everything except setting `LOCKS_ENABLED`).
- R7 closed: owner confirmed the failure email from the 30 Nov watchdog rehearsal (issue #1)
  arrived. Recorded in `02-14-EVIDENCE.md` sections 3 and 5.
- `final-lock-margin` fast-forwarded into `main` (ab76337); CI on main (run 49188399468): all four
  jobs success. Final crons now A 138h43m / B 96h13m before reveal; watchdog final alert 112h.
- Checklist step 1 on clean main: verifier PASS (4 records, head seq=3 `5ce23711...ef7ed2`);
  `rehearsal_caller_absent` with the switch in env `1 passed`; `gh workflow list --all` shows
  exactly ci-postgres, collect, final-lock-a, final-lock-b, lock, watchdog, all active.
- Variables set: `LOCK_QUARTER=Q3FY27`, `WEEKLY_LOCKS_FROM=2026-12-15`. `LOCKS_ENABLED` still absent.
- Dropped `calledit_test_b3782b020320` (empty, no cross-schema dependants, rolled-back dry run
  clean) with `nowcast db drop-scratch`. Kept `calledit_rehearsal` and branch `rehearsal-ledger`
  (910c013). `calledit` untouched (6 tables).
- Firing list: docs/OPERATIONS.md "Every scheduled lock firing". First: weekly Tue 15 Dec 06:00 UTC
  (11:30 IST); first final lock A DMART Fri 25 Dec 23:47 UTC.

### Needs the owner
1. Set `LOCKS_ENABLED=true` before Tue 15 Dec 06:00 UTC, or use `WEEKLY_LOCKS_FROM=2026-12-22`.
2. Watch the first live weekly run, then final-lock-a DMART on 25 Dec.

## Invariants (checked 2026-12-14)
`ledger/` byte-identical (ledger.jsonl SHA-256 f226643c...0893, tree dde5b0f0; seq 0-3, head
5ce23711...ef7ed2); `LOCKS_ENABLED` unset; `phase-3` / PR #2 untouched.
