---
phase: 02-the-record-runs-itself
plan: "13"
subsystem: ci-full-suite
tags: [ci, postgres, test-conversion, ops-03]
status: stopped-at-publish-blocker
escalation: publish-blocker (not a portability-cap escalation; see "Stop details")
requirements-completed: []
requirements-partial: [OPS-03]
---

# Phase 2 Plan 13: Postgres test conversion Summary (STOPPED after Task 1 local work)

**Nothing is pushed and no CI run exists.** Task 1's code is committed locally on branch `pg-test-conversion` (worktree `C:\called-it\.claude\worktrees\agent-a95d830e7207da5d8`, head `7983bd0`, based on origin/main `0d2b949`). The first `git push origin pg-test-conversion` was refused by the pre-push preflight (the hook ran, was not bypassed). Tasks 2 and 3 were deliberately not started: the plan forbids starting the next batch before the current one is green in CI, and no CI is reachable until the push question below is decided.

## Stop details

`git push origin pg-test-conversion` ran `.githooks/pre-push` -> `scripts/preflight_publish.py` and printed:

```
FINDING: current branch is not main
FINDING: fresh clone: current branch is not main
preflight: 2 finding(s); do not push
```

Two independent causes, both inside `scripts/` (which this plan forbids touching):

1. **Check 5 hard-codes `main`.** The hook calls the script with no arguments, so `--branch` defaults to `main` and any other current branch fails (working copy and fresh clone).
2. **Passing `--branch pg-test-conversion` by hand is not enough.** `uv run python scripts/preflight_publish.py --branch pg-test-conversion` then reports four findings: `credential-like text in history: 47f0952 tests/ledger/test_skeleton_e2e.py` and `ced118d tests/ledger/test_skeleton_e2e.py` (working copy and fresh clone). These are old commits already on origin/main; the main push skips them because `pushed_base()` returns `origin/main` and only newer commits are scanned. A brand-new branch has no `origin/pg-test-conversion`, so the whole history is scanned and the reviewed placeholder URLs in the `test_bad_url_refusal_never_echoes_the_url` fixtures (`hunter2`, `pooler.example.com`) trip it. After a first push of the branch the ranged scan would work, but the first push is exactly what is blocked.

Not done, on purpose: `--no-verify`, widening the allowlist, editing `scripts/` or `.githooks/`, creating the ref through the GitHub API (that would also route around the hook), pushing to main.

Decision needed from the orchestrator or user (options, none taken):

- A. Authorise one reviewed change: the hook passes the current branch (`--branch "$(git rev-parse --abbrev-ref HEAD)"`) and `pushed_base` falls back to `origin/main` when `origin/<branch>` does not exist (so a new branch scans only commits not already on main). This keeps every scan and only fixes the base of the range; it is a change under `scripts/` and `.githooks/`, so it needs your explicit go.
- B. Authorise a one-off push of this branch with the hook skipped, after you have read the diff (`git diff origin/main..pg-test-conversion`, tests only).
- C. Drop the branch loop: land the batches on main directly, one commit per batch, with the CI run after each push (the plan's own "never push red to main" rule then cannot be honoured, so this is the weakest option).

## Task 1 (local only): tests/ledger converted, unconfirmed on Postgres

Commit `7983bd0`: `tests/ledger/conftest.py` (`lock_env` now requests `migrated_db`, which carries `test_predict_e2e.py`, `test_lock_guard.py`, `test_rules_record.py`), `test_chain.py`, `test_export.py`, `test_skeleton_e2e.py`.

Local check: `uv run pytest -q -m "not postgres" tests/ledger` = 264 passed, 88 deselected; `uv run ruff check .` clean; `ruff format --check tests` clean (three pre-existing `.planning/*.md` files are reported by `ruff format --check .`, unrelated and untouched; CI runs only `ruff check`).

### Portability ledger (predicted from reading the code; the Postgres variants have NEVER run, so each row is a prediction until a CI log confirms it)

| # | Cause | Directory | Call sites | Fix | Files | Counts |
|---|---|---|---|---|---|---|
| 1 | Raw SQL (`sa.text`) names an unqualified table, bypassing `schema_translate_map` | tests/ledger | 4 (`test_chain._count`, `test_skeleton_e2e` rules export read, dry-run count, raw mutations) | `qualified_table(engine, "predictions")` from tests/pg_support.py | test_chain.py, test_skeleton_e2e.py | fix 1 |
| 2 | A test hard-codes SQLite's literal in an expectation: the DB refusal wording (`UNIQUE`) and the `db check` label `backend: sqlite` | tests/ledger | 3 refusal sites in test_chain + 1 `db check` | expectation keyed by backend (`DB_REFUSAL[dialect]`, `db_backend`); the SQLite expectation is unchanged and the "never says postgresql" check still runs on SQLite | test_chain.py, test_skeleton_e2e.py | fix 2 |

Relocation: `INSERT OR REPLACE ...` (SQLite-only syntax) moved out of `test_raw_mutations_are_refused` into `test_raw_insert_or_replace_is_refused` on `migrated_sqlite`; its Postgres twin already exists as the `upsert` case of `test_mutation_is_blocked` in tests/postgres/test_pg_ledger.py, so no new twin was written. (relocation 1 of 2)

Not converted, by design (one-line reasons): `test_export.py` `throwaway_copy` and the `test_export_refuses_a_broken_chain` cases stay on `migrated_sqlite` (they back the file up with `sqlite3` and delete the triggers from `sqlite_master`); `test_triggers_sqlite.py` and `test_migrations.py` untouched. Observation for the orchestrator: there is no Postgres twin of "export refuses a broken chain"; building one would mean disabling a trigger inside a scratch schema, which I did not do.

Cap counters after Task 1 (local, unconfirmed): fixes 2 of 5, this batch 2 of 3, relocations 1 of 2.

### Audit: `grep -rl migrated_sqlite tests --include=*.py` at the start (24 files; the plan's expected set was 16)

Besides the plan's list, the grep also finds `tests/data/test_collectors_apple.py`, `test_collectors_careers.py`, `test_collectors_http.py`, `test_collectors_play.py`, `test_robots.py` (Task 2 scope, "whatever the grep finds"). Final audit after Task 3: not reached.

### CI run ids

None. No red and no green run exists for this plan.

## Deviations from Plan

- **[Blocker, not a Rule 1-3 fix] The branch-and-dispatch loop cannot start**: see Stop details. No commit was pushed, no workflow dispatched.
- Commit protocol note: the commit was made on `pg-test-conversion` (created on purpose as the plan and dispatch require), not on an `agent-*` branch; it is not a protected branch.

## Known Stubs

None.

## Self-Check: PASSED (for what is claimed)

- `tests/ledger/test_chain.py`, `test_export.py`, `test_skeleton_e2e.py`, `conftest.py` modified; commit `7983bd0` is on local branch `pg-test-conversion`.
- Not claimed: any Postgres result, any CI run, Tasks 2 and 3.
