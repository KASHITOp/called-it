---
phase: 02-the-record-runs-itself
plan: "12"
subsystem: ci-full-suite
tags: [ci, postgres, pytest-fixtures, scratch-guard, ledger-verify, ops-03, d-18]
status: complete-locally-awaiting-github-evidence

requires:
  - phase: 02-the-record-runs-itself
    provides: scripts/verify_ledger.py (02-03), the scratch-schema guard and tests/postgres (Phase 1, 02-02), the concurrency inventory with its ci*.yml exception (02-11)
provides:
  - tests/pg_support.py: the scratch-schema guard, guarded factory, URL reading and qualified_table, shared by the root conftest and tests/postgres
  - tests/conftest.py: session guard self-test (whole session), pg_scratch_factory, migrated_db (sqlite and postgres params), db_backend
  - tests/ledger/test_table.py converted to migrated_db as the tracer
  - ci-postgres.yml: the postgres job now runs `uv run pytest -q -rs` unfiltered; a new ledger-verify job
  - tests/scripts/test_ci_workflow.py: structural guards on the four jobs
affects: [02-13 conversion of the remaining DB-backed tests, 02-14 go-live pre-flight]

requirements-completed: []
requirements-partial: [OPS-03]

actuals:
  tokens: 45000
  tasks: 2
  commits: 2
plan_head_before: f523247596dd72b85bcafc49f70414d7ba4b04b1
commits: 2
plan_head_after: fb72a0c78f7e1a7f7f63f65f74a9e96cf04ce48e

key-files:
  created:
    - tests/pg_support.py
    - tests/test_pg_support.py
    - tests/scripts/test_ci_workflow.py
  modified:
    - tests/conftest.py
    - tests/postgres/conftest.py
    - tests/ledger/test_table.py
    - .github/workflows/ci-postgres.yml

key-decisions:
  - "pg_support.py does not import tests.conftest (the root conftest imports pg_support, so the old `from tests.conftest import REPO_ROOT, alembic_config` would be circular); it computes REPO_ROOT and builds the Alembic Config itself."
  - "The Postgres variant of migrated_db asks for pg_scratch_factory through request.getfixturevalue inside the postgres branch only, so the sqlite variant never touches the Postgres fixtures and a missing URL skips (or, with CALLEDIT_REQUIRE_PG=1, errors) only the postgres variant."
  - "Raw SQL is spelled through qualified_table(engine, name), which reads the schema from the engine's schema_translate_map and runs assert_scratch_schema on it, so a Postgres engine on `calledit` or with no map is refused before any SQL is built."
  - "The stored-representation check in test_decimal_money_round_trips_quantised states each backend's exact query and the SAME expected tuple on both; nothing was loosened."

metrics:
  duration: one session
  completed: 2026-11-30
---

# Phase 2 Plan 12: CI full suite on SQLite and Postgres, and the verifier job Summary

**The mechanism is built and proven locally; the Postgres half is NOT proven, because this run had no Postgres and was forbidden to push or dispatch. Nothing in the plan's CI evidence (the ci-full-suite branch run, the green main run) exists yet. See "What remains for the human".**

## What was built

- **Task 1 (tracer), a07e26e.** `tests/pg_support.py` holds SCRATCH_RE, REFUSED_NAMES, ScratchSchemaError, assert_scratch_schema, the URL reading (environment first, then the git-ignored `.env`, never printed), require_pg, ScratchDb, ScratchFactory with `verify_gone`, the guard self-test body (`check_guard_refuses_protected_names`, ending in `pytest.exit`) and `qualified_table`. `tests/postgres/conftest.py` is now a thin re-export plus the `pg_scratch` and `fresh_scratch` fixtures; the three existing `from tests.postgres.conftest import ...` users are unchanged. The root `tests/conftest.py` gained the session-scoped autouse `_scratch_guard_selftest` (now for the whole session), `pg_scratch_factory`, `migrated_db` (params `sqlite` and `postgres`, the latter carrying the `postgres` marker), and `db_backend`. `migrated_sqlite` is unchanged. `tests/ledger/test_table.py` uses `migrated_db`, so each of its 5 tests has a sqlite and a postgres variant. The Postgres job's test step is now `uv run pytest -q -rs` (timeout 30 minutes); TEST_DATABASE_URL and CALLEDIT_REQUIRE_PG are unchanged. Extra: `tests/test_pg_support.py` (12 tests, no database) pins `qualified_table`: sqlite untouched, scratch schema qualified, `calledit`, `calledit_rehearsal`, `public`, `calledit_ci` and a missing translate map refused, bad table names refused.
- **Task 2, fb72a0c.** A `ledger-verify` job in ci-postgres.yml: ubuntu-24.04, SHA-pinned checkout with persist-credentials false, one step `python3 scripts/verify_ledger.py ledger/ledger.jsonl --check-rules-files PREREGISTRATION.md config/universe.toml`, no uv and no install. Job names `sqlite`, `postgres`, `ots-smoke` are unchanged. `tests/scripts/test_ci_workflow.py` (14 tests, regex over the file, comments stripped where a comment could trip a check) pins: exactly the four jobs; permissions contents read and no `contents: write`; no `secrets.` text anywhere; every checkout has persist-credentials false; every `uses` is a 40-hex pin; the postgres job uses the `postgres:17` service, TEST_DATABASE_URL on localhost, CALLEDIT_REQUIRE_PG `"1"`, and its only pytest command is exactly `uv run pytest -q -rs` (no -m, -k, path, --deselect or --ignore); no protected schema or live/rehearsal env in the workflow (the one fixed schema is the existing `calledit_ci` FOUND-04 step); the sqlite job runs ruff, unfiltered pytest and `npm test --prefix web` and sets neither Postgres variable; ledger-verify runs only the verifier and installs nothing; ots-smoke unchanged; every job has a pinned runner and a timeout.

## Verification run here

| Check | Result |
|---|---|
| `uv run pytest -q -m "not postgres"` after Task 1 | 1659 passed, 2 skipped, 48 deselected (Phase 1 baseline was 651; only the deselected count grew from the conversion) |
| Same, in the CI environment (dummy TEST_DATABASE_URL, CALLEDIT_REQUIRE_PG=1), after Task 2 | 1673 passed, 2 skipped, 48 deselected: no test misbehaves when those two variables are set (the wave-5 point of this plan) |
| `uv run pytest -q tests/ledger/test_table.py` without a URL | 5 passed, 5 skipped ("TEST_DATABASE_URL not set") |
| Same with CALLEDIT_REQUIRE_PG=1 and no URL | 5 passed, 5 errors "refusing to skip" (T-02-51 holds) |
| `uv run ruff check .` | clean |
| `uv run pytest tests/data/test_scratch_guard.py tests/postgres -m "not postgres"` | passed (the guard tests still refuse `calledit` and `calledit_rehearsal`) |
| `uv run pytest tests/leakage -q --reader=leaky-le` | 10 failed (the suite still has teeth) |
| `npm test --prefix web` | 41 passed |
| `python scripts/verify_ledger.py ledger/ledger.jsonl --check-rules-files PREREGISTRATION.md config/universe.toml` | PASS, 4 records, exit 0 |

## Portability causes for Plan 02-13 (found by inspection, NOT yet confirmed by a Postgres run)

No Postgres was available (no docker, psql or server on this machine; the live Supabase URL is deliberately not reachable from a worktree), so the postgres variant of the tracer has never executed. The causes below are what reading the code and the 02-13 conversion pattern turned up. Treat each as a prediction until the first CI run; the first Postgres log may add more.

1. **Raw SQL bypasses `schema_translate_map`.** Any `exec_driver_sql` or `text` naming `predictions` (or any table) must go through `qualified_table(engine, name)`. Fixed in the tracer for the one raw query. In 02-13: grep each converted file for `exec_driver_sql`, `sa.text`, and f-string SQL.
2. **Stored representation differs by backend.** SQLite stores quantised decimal text and `%Y-%m-%dT%H:%M:%S.%fZ` text; Postgres stores `NUMERIC(20, 2)` and `timestamptz`. The tracer's raw check renders Postgres through `baseline_cr::text` and `to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')` and asserts the identical tuple `("18123.46", "2026-11-28T11:30:00.000000Z")`. Unconfirmed on Postgres: the `to_char` format string (a literal `"T"` and `"Z"` in double quotes) and that psycopg passes the SQL through `exec_driver_sql` untouched (it contains no `%`).
3. **Tests that read SQLite internals** (`sqlite_master`, PRAGMA, trigger SQL, `INSERT OR REPLACE`) are SQLite-only by nature: keep them on `migrated_sqlite`; the Postgres equivalents already live in tests/postgres.
4. **Fixture-level, already handled:** the postgres variant sets DATABASE_URL, CALLEDIT_ENV=test and CALLEDIT_DB_SCHEMA through monkeypatch, so a CLI invocation inside a test reaches the same scratch schema; the autouse `_isolated_env` scrub runs first and does not touch TEST_DATABASE_URL, and the CI-environment simulation above shows that is harmless.
5. **Not yet exercised on Postgres:** `lock_env` in tests/ledger/conftest.py takes `migrated_sqlite`; switching it to `migrated_db` is the first multiplier in 02-13 (it fans out to every lock test), and `test_lock_guard`, `test_predict_e2e`, `test_skeleton_e2e` use CLI runs that read DATABASE_URL and CALLEDIT_DB_SCHEMA from the environment.

## Deviations from Plan

- **[Scope] No `ci-full-suite` branch, no push, no `gh workflow run`.** The dispatch said not to push or dispatch workflows. Work is on the worktree branch; the plan's branch-and-dispatch loop is all in "What remains".
- **[Rule 2 - extra tests] `tests/test_pg_support.py`** (not in the plan's file list) pins the new `qualified_table` guard, because it is the one new piece of code that decides which schema raw SQL touches.
- **[Rule 3] `pg_support.py` computes REPO_ROOT and the Alembic Config itself** instead of importing them from tests.conftest (circular import once the root conftest imports pg_support). `get_test_database_url` replaces the old private `_test_database_url`; nothing else imported it.

No assertion was weakened, deleted or skipped; the one backend-specific assertion keeps the same expected value on both backends.

## What remains for the human (nothing below was done)

1. Push this branch under the name `ci-full-suite` (or any branch) and dispatch: `gh workflow run ci-postgres.yml --ref ci-full-suite`. On the push-triggered or dispatched run, read `gh run view --log` and confirm in the postgres job that `tests/ledger/test_table.py` shows five passed `[postgres]` variants and no skips (`-rs` prints any).
2. If the postgres variants fail, the likeliest causes are items 1 and 2 above; fix in the fixture or the test, never the assertion, record each distinct cause here for Plan 02-13, and iterate on the branch.
3. When both the sqlite and postgres jobs are green on the branch, rebase on main if it advanced, fast-forward main, push, and confirm the main run is green on all four jobs (sqlite, postgres, ots-smoke, ledger-verify). That is ROADMAP criterion 5 and the plan's second verify command.
4. Record the last red and first green run ids in this file (the plan asked for them; there are none yet).
5. OPS-03 stays open until Plan 02-13 has converted the remaining DB-backed tests (about 15 files use `migrated_sqlite`).

## Known Stubs

None.

## Threat Flags

None. No new endpoint, auth path or schema; the workflow still references no secret and the Postgres job talks only to its own service container (structural test).

## Self-Check: PASSED

- tests/pg_support.py, tests/test_pg_support.py, tests/scripts/test_ci_workflow.py present; commits a07e26e and fb72a0c are on the branch.
- The Postgres half of the success criteria (CI log of the postgres variant, green main run) is explicitly NOT claimed above.
