---
phase: 02-the-record-runs-itself
plan: "13"
status: branch-green-not-merged
escalation: none
requirements-partial: [OPS-03]
---

# Plan 02-13: Postgres test conversion (branch pg-test-conversion green, main not yet updated)

Branch `pg-test-conversion` is pushed through the preflight and hook (the preflight was fixed for feature branches in main 11332f6). Last CI run on the branch: 47580706543, all four jobs green. Postgres job: 2046 passed, 1 skipped (the LOCKS_ENABLED go-live gate, not a Postgres variant). SQLite job: 1685 passed. Batches: tests/ledger (runs 47577789381 red, 47578297450 red, 47578723526 green), tests/data + tests/leakage + collectors (47579659102 red, 47580143284 green), tests/nowcaster (47580706543 green).

## Portability ledger (cap 5 fixes, 3 per batch, 2 relocations)
| # | Cause | Dir | Fix |
|---|---|---|---|
| 1 | raw SQL with an unqualified table | ledger | qualified_table() |
| 2 | SQLite literals in expectations (refusal wording, db check label) | ledger | expectation keyed by backend |
| 3 | live-mode Settings inherited CALLEDIT_DB_SCHEMA from the Postgres variant (16, then 12 call sites) | ledger | db_schema=None in the two live helpers |
| 4 | stored value text is a Decimal on Postgres | data | str() comparison |
| 5 | row-count helper used raw SQL and the inspector (public schema) | nowcaster | count via metadata tables (applied pre-emptively, not confirmed necessary) |

Fixes 5 of 5 (batch 1: 3, batch 2: 1, batch 3: 1). Relocations 1 of 2 (INSERT OR REPLACE, twin already in tests/postgres). `escalation: none`.

## Remaining migrated_sqlite users (all inspect SQLite internals or are SQLite-specific by design)
tests/conftest.py (definition); test_collector_runs.py and test_store.py (trigger/PRAGMA/sqlite_master tests only); ledger/test_export.py (broken-chain cases rewrite sqlite_master), test_migrations.py, test_triggers_sqlite.py, test_skeleton_e2e.py (SQLite-only cases); postgres/test_pg_ledger.py (explicit SQLite round-trip twin). Gap: no Postgres twin of "export refuses a broken chain".
