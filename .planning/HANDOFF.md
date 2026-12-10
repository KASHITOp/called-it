# Handoff, run of 2026-12-11 (stopped early: usage limit)

## Stage 1: lock-path leakage gap — code done, NOT pushed
- `nowcaster/src/nowcaster/lock.py`: `run_lock(..., reader_factory=PointInTimeReader)`; default unchanged.
- `tests/leakage/test_lock_snapshot.py`: plants (a) available_at==now, (b) >now, (c) ingested after now;
  control row. 4 passed clean (SQLite + Postgres); `--reader=leaky-le|nofilter|period|ingested` on this
  file: each exit 1 (2 failed, 2 passed, failing on "a planted row leaked into the lock").
- Full `tests/leakage` clean run: exit 0. Full leaky-* runs were still running when the run stopped
  (logs in the session scratchpad); re-run them before pushing.
- `01-10-SUMMARY.md` written from 105a86d, cbef68c, 3fe21cb, 96b0e60.
- Not done: preflight, push, CI.

## Stage 2: partial, NOT pushed
- `tests/scripts/test_weekly_schedule_path.py` (9 passed), `tests/ledger/test_weekly_rehearsal.py`
  (6 passed on SQLite): weekly lock replayed on the real live chain into scratch, verify_ledger PASS,
  OTS stamp input formed (not submitted), four guard refusals.
- Final-lock fire times re-checked in UTC/IST: match docs/OPERATIONS.md.
- Not done: OPERATIONS fire-time list, 02-14-EVIDENCE.md, GO-LIVE-CHECKLIST.md, STATE.md mark.
- See RUN-LOG D5 and the schedule-delay RISK.

## Stages 3 and 4: not started.

## Invariants
ledger/ untouched (seq 0-3, head 5ce23711…ef7ed2); LOCKS_ENABLED unset; nothing pushed.
