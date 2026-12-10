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
