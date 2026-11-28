---
phase: "02"
slug: the-record-runs-itself
status: draft
nyquist_compliant: false
wave_0_complete: false
created: "2026-11-27"
---

# Phase 2 — Validation Strategy

> Source of truth for the test map: `02-RESEARCH.md` § Validation Architecture.

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest 9.2.0, hypothesis, time-machine, respx 0.23.1 (new) |
| **Config file** | `pyproject.toml` `[tool.pytest.ini_options]` |
| **Quick run command** | `uv run pytest -q -x -m "not postgres and not slow" tests/data tests/nowcaster tests/scripts` |
| **Full suite command** | `uv run pytest -q` (Postgres job sets `TEST_DATABASE_URL`, `CALLEDIT_REQUIRE_PG=1`) |
| **Estimated runtime** | ~120 seconds |

## Sampling Rate

- **After every task commit:** quick run command plus `uv run ruff check .`
- **After every plan wave:** `uv run pytest -q` and `npm test --prefix web`
- **Before `/gsd-verify-work`:** full suite green on SQLite and Postgres; rehearsal signed off
- **Max feedback latency:** 120 seconds

## Per-Task Verification Map

| Requirement | Behavior | Test Type | Automated Command | File Exists | Status |
|-------------|----------|-----------|-------------------|-------------|--------|
| DATA-04 | collector_runs insert-only, failed source writes no rows | unit+trigger | `uv run pytest tests/data/test_collector_runs.py tests/ledger/test_migrations.py -q` | ❌ W0 | ⬜ pending |
| DATA-05 | Apple rank and rating count | unit (respx) | `uv run pytest tests/data/test_collectors_apple.py -q` | ❌ W0 | ⬜ pending |
| DATA-06 | Play app details | unit | `uv run pytest tests/data/test_collectors_play.py -q` | ❌ W0 | ⬜ pending |
| DATA-07 | careers collectors and robots, all three companies `unavailable` | unit | `uv run pytest tests/data/test_collectors_careers.py tests/data/test_robots.py -q` | ❌ W0 | ⬜ pending |
| DATA-08 | collect.yml structure | structural | `uv run pytest tests/scripts/test_collect_workflow.py -q` | ❌ W0 | ⬜ pending |
| LEDG-06 | lock.yml schedule and official derivation | structural+unit | `uv run pytest tests/scripts/test_lock_workflow.py tests/nowcaster/test_official.py -q` | ❌ W0 | ⬜ pending |
| LEDG-06, OPS-02 | lock.yml input resolution (explicit inputs beat schedule defaults) for direct schedule, called-from-schedule, dispatch and called-from-dispatch; caller `with:` composed into lock.yml | unit (expression evaluator) | `uv run pytest tests/scripts/test_lock_input_resolution.py tests/scripts/test_final_lock_schedule.py -q` | ❌ W0 | ⬜ pending |
| LEDG-11 | verifier PASS/FAIL on byte flip | unit+property | `uv run pytest tests/scripts/test_verify_ledger.py -q` | ❌ W0 | ⬜ pending |
| OPS-02 | final-lock schedule, watchdog | structural+unit | `uv run pytest tests/scripts/test_final_lock_schedule.py tests/nowcaster/test_watchdog.py -q` | ❌ W0 | ⬜ pending |
| LEDG-06, OPS-02 | D-19 guardrail 1 (02-08): rehearsal mode can only reach the scratch schema and branch, even through the schedule+rehearsal carve-out: expression matrix, Prepare-step parse, Guard run under bash, Settings sweep | unit+structural | `uv run pytest tests/scripts tests/ledger/test_skeleton_e2e.py -q -k rehearsal_isolation` | ❌ W0 | ⬜ pending |
| OPS-02 | D-19 guardrail 2 (02-09): production callers hard-code the literal `mode: live`, no mode input, over the glob `final-lock-*.yml` | structural | `uv run pytest tests/scripts/test_final_lock_schedule.py -q -k hard_coded_live` | ❌ W0 | ⬜ pending |
| OPS-02 | D-19 guardrail 3 (02-10): watchdog lock-caller evaluator (`lock_caller_missing` / `_disabled` / `_not_live`) over SYNTHETIC caller texts, fixed clock | unit | `uv run pytest tests/nowcaster/test_watchdog.py -q -k lock_caller` | ❌ W0 | ⬜ pending |
| OPS-02 | D-19 guardrail 3 (02-11): the same rule over the REAL final-lock files and their in-memory mutations, `PRODUCTION_LOCK_CALLERS` equals the glob, workflow-states and checkout wiring | structural | `uv run pytest tests/scripts/test_watchdog_lock_callers.py -q -k lock_caller` | ❌ W0 | ⬜ pending |
| OPS-02 | D-19 deletion backstop (02-10): `rehearsal_caller_present` evaluator (scratch name or non-production caller of lock.yml, only while the switch is true in any casing; silent before go-live; unlistable directory is a note), SYNTHETIC listings, fixed clock, plus the CLI case | unit | `uv run pytest tests/nowcaster/test_watchdog.py -q -k rehearsal_caller` | ❌ W0 | ⬜ pending |
| OPS-02 | D-19 deletion backstop (02-11): rule over the real directory and in-memory additions, scratch-only check for any rehearsal-named workflow (literal mode rehearsal, no concurrency key, no inherited secrets), live-branch `--locks-enabled` wiring, and the env-gated rehearsal-caller-deleted test | structural | `uv run pytest tests/scripts/test_watchdog_lock_callers.py -q -k rehearsal_caller` | ❌ W0 | ⬜ pending |
| OPS-02 | D-19 go-live gate (02-14 Task 4 pre-flight, before any repository variable is set): no rehearsal or scratch workflow exists on main | structural (env-gated) | `LOCKS_ENABLED=true uv run pytest tests/scripts/test_watchdog_lock_callers.py -q -k rehearsal_caller_absent` (must pass, not skip) and `git ls-files ".github/workflows/*rehearsal*" ".github/workflows/*scratch*"` (empty) | ❌ W0 | ⬜ pending |
| OPS-03 | CI SQLite and Postgres jobs (Plan 02-12 mechanism; Plan 02-13 converts the remaining DB-backed tests under a capped portability-fix budget) | structural+CI | `uv run pytest tests/scripts/test_ci_workflow.py -q` | ❌ W0 | ⬜ pending |

## Wave 0 Requirements

- [ ] new test files listed in the table, plus `tests/fixtures/forward/` recorded responses
- [ ] backend-parametrised DB fixture in root `conftest.py`, with its shared guard module `tests/pg_support.py`
- [ ] dependency installs: respx, tenacity, google-play-scraper, protego; `uv lock`
- [ ] `config/sources.toml` (collector configuration, unhashed)
- [ ] `docs/OFFICIAL-CALL.md` (how the official call is derived, Plan 02-04)
- [ ] `docs/FORWARD-SOURCES.md` (per-source terms status, availability basis, fallback, Plan 02-06)
- [ ] `docs/OPERATIONS.md` (final-lock schedule, watchdog, rehearsal procedure, go-live runbook and pre-flight; Plans 02-09, 02-11, 02-14)
- [ ] D-19 test files and filters named in the table: `tests/scripts/test_lock_input_resolution.py` and the `-k rehearsal_isolation` tests (02-08), the `-k hard_coded_live` test (02-09), `tests/scripts/test_watchdog_lock_callers.py` with the `-k lock_caller` and `-k rehearsal_caller` tests (02-11), and the matching tests in `tests/nowcaster/test_watchdog.py` (02-10)

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Rehearsal queue proof through a temporary scratch dispatch caller (`rehearsal-dispatch-caller.yml`: dispatch-only, mode hard-coded to rehearsal, no concurrency key, deleted before go-live): three runs back to back (one running, two pending) all complete, serialised, none dropped; a lock plus the watchdog proof upgrade fired together both complete. The production callers are verified structurally only (the `-k hard_coded_live` and schedule-contract tests) and are never dispatched in the rehearsal | OPS-02 | needs real GitHub concurrency | Plan 02-14 Task 2 parts zero to two; evidence R2, R3 and R10 (`gh run list --workflow final-lock-a.yml --event workflow_dispatch` empty, same for b) |
| First scheduled collect run | DATA-08 | needs the Actions schedule | check the Actions tab after merge |
| Scheduled caller to reusable workflow path (RESEARCH A4): a temporary scratch-only scheduled caller (`rehearsal-sched-caller.yml`, mode rehearsal) fires lock.yml and the lock job's `resolved:` line shows explicit inputs winning over schedule defaults. This proves lock.yml's schedule-event resolution through a caller of the same shape; the production callers' own first scheduled firing is the real 28 Dec 2026 trigger A, since D-19 forbids rehearsing them | LEDG-06, OPS-02 | a schedule event cannot be dispatched | Plan 02-14 Task 2 part three; evidence R9 |
| Both temporary scratch callers are deleted from main before LOCKS_ENABLED is set, and stay deleted | OPS-02 | the variable lives outside git | Plan 02-14 Task 2 part four and Task 3 (deletion checks), then the Task 4 pre-flight (local tree, `gh api` remote listing, `LOCKS_ENABLED=true` run of the env-gated test); after go-live the daily watchdog raises `rehearsal_caller_present` if one reappears |
| First real weekly lock (lock.yml's direct schedule path), checked before 28 Dec 2026 | LEDG-06 | only the first real scheduled run proves the direct schedule resolution | Plan 02-14 Task 4 human-check |

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] No 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
