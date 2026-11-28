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
| OPS-03 | CI SQLite and Postgres jobs (Plan 02-12 mechanism; Plan 02-13 converts the remaining DB-backed tests under a capped portability-fix budget) | structural+CI | `uv run pytest tests/scripts/test_ci_workflow.py -q` | ❌ W0 | ⬜ pending |

## Wave 0 Requirements

- [ ] new test files listed in the table, plus `tests/fixtures/forward/` recorded responses
- [ ] backend-parametrised DB fixture in root `conftest.py`, with its shared guard module `tests/pg_support.py`
- [ ] dependency installs: respx, tenacity, google-play-scraper, protego; `uv lock`
- [ ] `config/sources.toml` (collector configuration, unhashed)
- [ ] `docs/OFFICIAL-CALL.md` (how the official call is derived, Plan 02-04)
- [ ] `docs/FORWARD-SOURCES.md` (per-source terms status, availability basis, fallback, Plan 02-06)
- [ ] `docs/OPERATIONS.md` (final-lock schedule, watchdog, rehearsal procedure, go-live runbook; Plans 02-09, 02-11, 02-14)

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Rehearsal: two callers back to back both run; lock plus upgrade both complete | OPS-02 | needs real GitHub concurrency | run the rehearsal checklist against the scratch ledger |
| First scheduled collect run | DATA-08 | needs the Actions schedule | check the Actions tab after merge |
| Scheduled caller to reusable workflow path (RESEARCH A4): a temporary scratch-only scheduled caller fires lock.yml and the lock job's `resolved:` line shows explicit inputs winning over schedule defaults | LEDG-06, OPS-02 | a schedule event cannot be dispatched | Plan 02-14 Task 2 part three; evidence R9 |
| First real weekly lock (lock.yml's direct schedule path), checked before 28 Dec 2026 | LEDG-06 | only the first real scheduled run proves the direct schedule resolution | Plan 02-14 Task 4 human-check |

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] No 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
