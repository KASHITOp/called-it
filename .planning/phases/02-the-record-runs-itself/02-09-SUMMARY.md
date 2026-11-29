---
phase: 02-the-record-runs-itself
plan: "09"
subsystem: final-lock-callers
tags: [github-actions, ledger, final-lock, schedule, workflow_call, d-19, contract-test]
status: complete
requires:
  - phase: 02-08
    provides: lock.yml workflow_call interface, tests/scripts/gha_expr.py evaluator
provides:
  - "final-lock-a.yml and final-lock-b.yml: live-only thin callers of lock.yml, three per-company crons each"
  - "tests/scripts/test_final_lock_schedule.py: schedule contract, caller-to-callee composition, plan script run under bash, hard-coded-live test over the final-lock-*.yml glob"
  - "docs/OPERATIONS.md: final-lock schedule, shared scheduler risk, manual fallback, production callers, no catch-up"
affects: [02-10, 02-11, 02-14]
key-files:
  created:
    - .github/workflows/final-lock-a.yml
    - .github/workflows/final-lock-b.yml
    - tests/scripts/test_final_lock_schedule.py
    - docs/OPERATIONS.md
  modified: []
decisions:
  - "The cron minutes follow the plan (A 17:47 UTC, B 12:17 UTC), giving real leads of 72h43m and 54h13m, a pair separation of 18h30m and 6h13m of margin for B before the 48h deadline"
  - "An unknown cron string in the plan job is a hard failure (exit 1), never a skip: a cron with no company mapping is a bug that must be red"
  - "A dispatch run skips the LOCKS_ENABLED check in the caller (a person is present) and relies on lock.yml's Guard, which demands confirm_live == LIVE for any non-schedule live run"
  - "The plan's 'no two final triggers share the same minute and hour' is read as 'no two share the same instant': all three A triggers legitimately share 17:47 UTC on different days, so the test asserts six distinct instants at least 60 minutes apart"
metrics:
  duration: "about 1 hour"
  completed: 2026-11-30
  tasks_completed: "2 of 2"
estimate:
  tokens: 75000
actuals:
  tokens: 36000
  tasks: 2
  commits: 2
plan_head_before: e318f22153242a1275ba6143db1770ed56220df1
plan_head_after: d73326e569fc3b26a2f4f109912ad3a746a7b867
---

# Phase 02 Plan 09: Redundant final pre-reveal lock Summary

Two independent, live-only caller workflows now lock each company once per trigger, both at least 48 hours before that company's earliest plausible reveal, and a contract test recomputes every lead from `config/universe.toml` and the fiscal calendar on every run.

## The six triggers, as printed by the contract test

Earliest plausible reveals (computed, Q3FY27): DMART 2026-12-31T18:30Z, TITAN 2027-01-01T18:30Z, ETERNAL 2027-01-06T18:30Z.

| Company | Trigger | Fires (UTC) | Real lead | Latest-allowed (48h deadline) | Pair separation |
|---|---|---|---|---|---|
| DMART | A | 2026-12-28 17:47 | 72h43m | 2026-12-29 18:30 | 18h30m |
| DMART | B | 2026-12-29 12:17 | 54h13m | 2026-12-29 18:30 | |
| TITAN | A | 2026-12-29 17:47 | 72h43m | 2026-12-30 18:30 | 18h30m |
| TITAN | B | 2026-12-30 12:17 | 54h13m | 2026-12-30 18:30 | |
| ETERNAL | A | 2027-01-03 17:47 | 72h43m | 2027-01-04 18:30 | 18h30m |
| ETERNAL | B | 2027-01-04 12:17 | 54h13m | 2027-01-04 18:30 | |

The computed deadlines equal the literal values in CONTEXT D-05 (cross-check asserted).

## What was built

**Task 1 (tracer, commit 05b9837).** `final-lock-a.yml`: schedule with three crons, `workflow_dispatch` with `ticker`, `quarter`, `confirm_live` and no `mode` input, workflow-level `contents: read`. A `plan` job picks the company with a one-arm-per-line case table (`"<cron>") TICKER=<T>; YEAR=<y> ;;`), checks the UTC year and `LOCKS_ENABLED`, and writes `proceed` and `ticker` to `$GITHUB_OUTPUT`. A `lock` job (`needs: plan`, `if` on proceed, its own `contents: write`) calls `./.github/workflows/lock.yml` with `action: predict`, the bare literal `mode: live`, `kind: final`, the quarter (input, else `vars.LOCK_QUARTER`, else `Q3FY27`), `confirm_live` and the plan job's ticker; `DATABASE_URL` is mapped by name.

**Task 2 (commit d73326e).** `final-lock-b.yml`, structurally identical with its own name and crons and no reference to the other file; the pair tests; `docs/OPERATIONS.md`.

**Tests (`tests/scripts/test_final_lock_schedule.py`, 88 cases).** Leads (A at least 70h, B at least 52h, hard floor 48h), coverage and cron shape (no minute 0 or 30), year guard, interface against lock.yml's `workflow_call` (required inputs and secret), gating, isolation (no concurrency key, `contents: write` only in the lock job, no third-party action, no `${{` in a run block), one declaration of the ledger group across all workflows, B later than A, pair separation, collisions (six instants at least 60 minutes apart and from every Tuesday 06:00 UTC weekly lock from 1 Dec 2026 to 31 Jan 2027), independence, 48h deadlines, and the hard-coded-live test.

**Caller-to-callee composition (Test 8).** The caller's `with:` expressions are evaluated with `gha_expr.py` for the scheduled path (each company, `LOCK_QUARTER` set and unset, `LOCKS_ENABLED` unset, false and true) and the dispatch path (confirm_live empty and LIVE, two quarters), then fed as explicit inputs to lock.yml's job env and job-level `if` under the caller's event name. It asserts `ACTION predict`, `KIND final` (the schedule default weekly never wins), `MODE live` on every event, `TICKER` and `QUARTER` as planned, `CONFIRM_LIVE` passed through, and that the job-level `if` admits the scheduled path exactly when `LOCKS_ENABLED` is true. This models GitHub's documented semantics. That a real called workflow sees the caller's schedule event and `vars` (RESEARCH A4) is only confirmable on GitHub, in Plan 02-14's scheduled-caller rehearsal. The shell Guard's refusal of a live dispatch without LIVE is proved by Plan 02-08's Guard-run test.

**Beyond the plan (extra proof).** The plan job's actual shell script is extracted and run under bash for every cron, the wrong year, five wrong switch values, an unknown cron, an unexpected event and seven bad dispatch tickers (a stub `date` fixes the year). These ran locally (Git Bash found) and fail rather than skip when `CI` is set.

## Mutation checks (D-19 guardrail 2), exit codes of `pytest -k hard_coded_live`

| Mutation | File A | File B |
|---|---|---|
| `mode: live` changed to `mode: rehearsal` | 1 | 1 |
| `mode` as an expression over the dispatch inputs | 1 | 1 |
| a `mode` input added under `workflow_dispatch` | 1 | 1 |
| trailing comment on the literal (extra) | 1 | 1 |
| quoted literal (extra) | 1 | 1 |
| restored | 0 | 0 |

`-k hard_coded_live` selects 3 tests: one per caller file plus the glob test.

## Verification run here

- `uv run pytest tests/scripts -q`: 430 passed.
- `uv run pytest tests/scripts/test_final_lock_schedule.py -q -k hard_coded_live`: 3 passed.
- `uv run ruff check .`: clean. `ruff format --check` is clean on every Python file; the only reported files are pre-existing `.planning/*.md` code blocks, not touched here.
- `grep -cE "^ +mode: live *$"` on each caller: 1. `grep -c "hard-code live" docs/OPERATIONS.md`: 1. `grep -c "same GitHub" docs/OPERATIONS.md`: 1.
- lock.yml, PREREGISTRATION.md and config/universe.toml are unchanged (`git diff e318f22` empty).
- Full `uv run pytest -q -m "not postgres"`: 1370 passed, 43 deselected.

## Deviations from Plan

None in the files delivered. Two readings worth recording:

1. The plan's collision rule "no two share the same minute and hour" cannot hold literally (the three A triggers all fire at 17:47 UTC on different days), so the test asserts six distinct instants at least 60 minutes apart instead.
2. The cross-references between the two caller files were removed from their header comments so that "neither references the other" holds for the whole file text, not only the code.

## Not done (needs a push or the human; nothing was pushed or dispatched)

- `gh workflow list` showing `final-lock-a` and `final-lock-b` needs the files on the remote default branch. Their schedules are inert until `LOCKS_ENABLED` is true (set in Plan 02-14).
- The real schedule-to-`workflow_call` behaviour on GitHub (RESEARCH A4) is only confirmable by Plan 02-14's temporary scratch scheduled caller.
- OPS-02 is implemented in code and tests but its live proof is Plan 02-14.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-02-36 is accepted and written in docs/OPERATIONS.md; T-02-37 (leads), T-02-38 (no caller concurrency), T-02-39 (year guard), T-02-40 (secret by name, no inherit, contents write on the lock job only) and T-02-62 (literal live, glob test, mutation proved) are mitigated and tested.

## Self-Check: PASSED

Commits 05b9837 and d73326e exist on the branch; `.github/workflows/final-lock-a.yml`, `.github/workflows/final-lock-b.yml`, `tests/scripts/test_final_lock_schedule.py` and `docs/OPERATIONS.md` exist.
