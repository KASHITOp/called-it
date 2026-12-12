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

## Stage 1/2 push (status block 3)
- `main` pushed to 95eab09 (preflight clean). CI run 48781328920: all four jobs success
  (SQLite suite and web tests, Postgres 17 service suite, OTS import, standalone verifier).
- Local gate: SQLite only, 1695 passed, 370 skipped (RUN-LOG D9: Supabase DNS flaky locally).

## Stage 3 progress (status block 4, interim; branch `phase-3`, not pushed)
- 03-CONTEXT (PROVISIONAL), 03-RESEARCH, five plans: 07564db.
- 03-05 GST 2.0 DRAFT: 28b8f7a, summary 9ced8bb.
- 03-01 GST and Trends collectors (SYNTHETIC-proven only, layout unverified B-05): merged f180fdf;
  tests/data + tests/leakage 647 passed, 254 skipped (SQLite).
- 03-02 feature builder: IN PROGRESS in worktree `.claude/worktrees/agent-ad60cc888b7f10fad`
  (tracer committed db19ea5; uncommitted features.py and tests). Stopped by the usage limit
  (resets 03:20 IST); the executor is resumed from where it stopped.
- 03-03 backtest harness, 03-04 ridge + report: not started.

## Stage 3 progress (status block 5, 2026-12-12; branch `phase-3`, not pushed)
Merged plans on `phase-3`:
- 07564db plans + research; 28b8f7a / 9ced8bb 03-05 GST 2.0 DRAFT + summary.
- f180fdf merge 03-01 (GST + Trends collectors; commits 4cc3f33, 177f6c6, de06cdd, 06caa2d).
- 5a9203b merge 03-02 (feature builder; commits db19ea5, 9fe1977, d02d79f, fa280e5).
- 03-03 backtest harness: executor running in its own worktree, base 5a9203b.
- 03-04 ridge + report: not started.

Leakage suite at 5a9203b, SQLite only (`TEST_DATABASE_URL=`, `tests/leakage -p no:randomly`):

| Reader | Result | Exit |
|---|---|---|
| default | 163 passed, 28 skipped | 0 |
| leaky-le | 13 failed | 1 |
| leaky-nofilter | 20 failed | 1 |
| leaky-period | 19 failed | 1 |
| leaky-ingested | 7 failed | 1 |

(28 skipped = Postgres variants; counts differ from the 182 of Stage 1 because that run included
Postgres. CI must show the Postgres leakage tests ran.)

Open PROVISIONAL decisions (03-CONTEXT.md P-01..P-14) plus executor choices:
- P-03 GST availability at 1st of M+1 23:59:59 IST (rule:date_eod_ist); live: EOD of later of that
  and the fetch date; changed value = `restated` row at EOD of fetch date.
- P-04/P-05 Trends from manual CSV only, available at export time, so missing in the backtest;
  new basis `export_time` + source_kind `trends_csv_export`; one export per YoY.
- P-06 seven features; Trends week belongs to the quarter of its first day, compared with -364 d;
  date break flagged when after start of Q-4 and <= end of Q; tied vintages make GST missing.
- P-07 backtest lock instant = earliest plausible reveal - 72h43m.
- P-10 ridge: median impute + scale + Ridge per fold, alpha {0.1,1,10,100}, ties to larger.
- P-13 real seed gives zero folds (8 quarters/company); harness proven on SYNTHETIC only.
- P-14 GST 2.0 flag-not-adjust, draft only; GST layout `gst-statewise-1` unverified (B-05).
- RUN-LOG D10: openpyxl 3.1.5 / scikit-learn 1.9.1 approved from CLAUDE.md stack.
