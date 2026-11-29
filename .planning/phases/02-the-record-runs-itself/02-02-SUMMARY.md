---
phase: 02-the-record-runs-itself
plan: "02"
subsystem: database
tags: [point-in-time-store, forward-collection, append-only, alembic, sqlite, postgres, leakage]
status: complete

requires:
  - phase: 01-first-baseline-only-lock
    provides: point-in-time store (migration 0002), PointInTimeReader, append-only trigger pattern, db check, leakage suite and leaky readers
provides:
  - forward_collected source kind and collector_fetch_time availability basis (observations only)
  - forward ingest-lag invariant 0 <= ingested_at - available_at <= 30 minutes (FORWARD_MAX_INGEST_LAG)
  - insert-only collector_runs table (migration 0003) with SQLite and Postgres append-only triggers, RLS and revokes
  - CollectorRunIn and insert_collector_run, the validated run-log writer (fixed error codes, failed runs write no rows)
  - nowcast db check coverage of the three SQLite and two Postgres collector_runs protections
affects: [02-05 collectors, 02-06 Play wrapper, 02-10 watchdog and nowcast runs, Phase 3/4 feature builders reading forward series]

actuals:
  tokens: 15200
  tasks: 3
  commits: 3
plan_head_before: 21de27f2968d8a507e7362e8b2537b0092a0399b
commits: 3
plan_head_after: f53eeab13a03e271a73eb369e507f6f599aa74f0

tech-stack:
  added: []
  patterns:
    - "Observations validate against OBSERVATION_BASES; reveal events and the seed loader keep AVAILABILITY_BASES (the shared basis helper takes an allowed set)"
    - "Forward rows: source_kind and basis go together, vintage first_reported, ingest lag 0..30 min, validated for every row before any insert"
    - "Run log error is a code (^[a-z][a-z0-9_]{0,63}$), never text; period_date is derived (IST date of finished_at), never supplied"

key-files:
  created:
    - data/migrations/versions/0003_collector_runs.py
    - data/src/calledit_data/store/runs.py
    - tests/data/test_forward_store.py
    - tests/data/test_collector_runs.py
    - tests/leakage/test_forward_series.py
  modified:
    - data/src/calledit_data/calendar/reveal.py
    - data/src/calledit_data/store/writer.py
    - data/src/calledit_data/db/schema.py
    - data/src/calledit_data/db/check.py
    - tests/ledger/test_migrations.py
    - tests/ledger/test_db_check_pg_logic.py
    - tests/postgres/test_pg_store_and_check.py

key-decisions:
  - "A same-day rerun is a new row by design: content_hash already includes available_at and value, so it was left unchanged and the reader's latest-vintage rule orders it (RESEARCH A10)"
  - "event_early_bound returns a collector_fetch_time instant unchanged; events cannot reach it because _check_event still validates against AVAILABILITY_BASES"
  - "collector_runs timestamps must be offset +00:00 (stricter than the store writer, which normalises); started_at/finished_at are caller-supplied, no clock is read"
  - "source and subject are validated as short printable text only; the error code vocabulary is the regex, collectors choose the codes"

requirements-completed: [DATA-04]

duration: 55min
completed: 2026-11-29
---

# Phase 2 Plan 02: Forward store and collector run log Summary

**The point-in-time store now accepts forward-collected observations (real fetch time as `available_at`, refused if back-dated or future-dated beyond a 30-minute ingest lag), and an insert-only `collector_runs` log (migration 0003) records every run with a fixed error code and no rows on failure, enforced by triggers on SQLite and Postgres and covered by `nowcast db check`.**

## Performance

- **Duration:** about 55 min
- **Tasks:** 3 of 3
- **Commits:** 3 task commits (plus this summary commit)

## Accomplishments

- **Task 1 (tracer), cdae719.** `OBSERVATION_BASES` is `AVAILABILITY_BASES` plus `collector_fetch_time`; `AVAILABILITY_BASES` itself is unchanged, so reveal events and the seed loader still refuse the new basis (tested, including the seed loader's existing message). The writer gained `forward_collected`, the kind/basis pairing rule, the `first_reported`-only rule and `FORWARD_MAX_INGEST_LAG`; every row is validated before any insert. The tracer test travels writer, migrated SQLite and the live and backtest readers: live at T+2 s does not see a row ingested at T+5 s, T+10 s does, backtest at T+1 s does.
- **Task 2, 9f3da7d.** Hand-written migration 0003 (no batch mode) with `collector_runs_no_update/no_delete/no_replace` on SQLite and `collector_runs_no_update_delete`/`collector_runs_no_truncate` (ENABLE ALWAYS) plus RLS and the guarded revoke on Postgres; downgrade refused. `store/runs.py` enforces every impossible-state rule. `db/schema.py` and `db/check.py` list the new triggers; `nowcast db check` on a fresh SQLite file prints `triggers: ok` with the three collector_runs names, head is 0003, and a second upgrade is a no-op.
- **Task 3, f53eeab.** Postgres cases (mutation refusals, db-check FAIL on a disabled trigger and on RLS off, production-writer inserts, head 0003 with ten ENABLE ALWAYS triggers). `tests/leakage/test_forward_series.py` (explicit cases in both modes, a control, and a short hypothesis budget) fails under all four leaky readers.

## Verification

| Check | Result |
|-------|--------|
| `pytest tests/data/test_forward_store.py tests/data/test_store.py tests/data/test_seed_loader.py` | pass (existing contract untouched) |
| `pytest tests/data/test_collector_runs.py tests/ledger/test_migrations.py tests/ledger/test_triggers_sqlite.py tests/ledger/test_db_check_pg_logic.py` | 77 passed |
| `pytest tests/leakage tests/postgres -m "not slow"` | 176 passed, 43 skipped (Postgres, no TEST_DATABASE_URL) |
| `pytest tests/leakage --reader=leaky-le` | exit 1 (suite still has teeth); each of the four leaky readers fails the new forward test |
| `pytest tests/meta` (all four leaky readers in subprocesses) | 7 passed, 128 s |
| `pytest -m "not postgres"` (whole suite) | 748 passed |
| `pytest tests/ledger/test_hashed_files_bytes.py`, `nowcast universe` | pass, unchanged |
| `ruff check .` | clean |
| `alembic upgrade head` twice on a temp SQLite file, then `nowcast db check` | `triggers: ok`, `result: OK`, head 0003 |

## Deviations from Plan

None - plan executed as written. Tests that asserted the old head `0002`, the old trigger count (8) and the exact `PG_PROTECTED_TABLES` tuple were updated to the new reality (the plan names `test_migrations.py` and the Postgres file; `test_db_check_pg_logic.py` needed the same count update, a direct consequence of adding the table).

Two environment notes, not deviations: (1) the Postgres tests in `tests/postgres` could not run locally (no `TEST_DATABASE_URL`, no local Postgres), so the new Postgres cases are written and lint-clean but unexecuted here; they run in the Postgres CI job where `CALLEDIT_REQUIRE_PG=1` turns a skip into an error. (2) `ruff format --check .` reports unformatted Python snippets inside `.planning/**/*.md` research files; these predate this plan and are out of scope.

## Known Stubs

None.

## Threat Flags

None. No new network endpoint, auth path or schema outside the plan's threat model; T-02-04 to T-02-07 mitigations are implemented and tested, T-02-08 accepted and tested (same-day rerun is a new row).

## Self-Check: PASSED

- Files exist: `0003_collector_runs.py`, `store/runs.py`, `test_forward_store.py`, `test_collector_runs.py`, `test_forward_series.py` (all FOUND).
- Commits cdae719, 9f3da7d, f53eeab are ancestors of HEAD.
- `PREREGISTRATION.md` and `config/universe.toml` untouched; STATE.md and ROADMAP.md not modified (orchestrator owns them).
