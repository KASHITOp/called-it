---
phase: 02-the-record-runs-itself
plan: "10"
subsystem: watchdog
tags: [watchdog, ops, lock-caller-guard, rehearsal-caller-guard, proofs, collectors, d-19]
status: complete

requires:
  - phase: 02-the-record-runs-itself
    provides: load_ledger (02-04), run-log pairs and the collectors (02-05, 02-06), lock.yml and the --ticker/--skip-expired predict (02-08), final-lock callers (02-09)
provides:
  - nowcaster/watchdog.py: pure evaluate(), Finding, WatchdogInput, render_report, findings fingerprint, caller_mode, check_lock_callers, check_rehearsal_callers, PRODUCTION_LOCK_CALLERS
  - nowcast watchdog command (real database read, ALERT lines, report file, exit 0 or 1)
  - collectors/forward.py expected_runs(plan), the single source of the expected run-log pairs
  - scripts/proof_status.py: explorer-check exit and commit time per proof, as JSON
affects: [02-11 watchdog.yml (wires, pins and runs these guards over the real files), 02-14 rehearsal and go-live pre-flight]

requirements-completed: [OPS-02]

actuals:
  tokens: 26600
  tasks: 3
  commits: 3
plan_head_before: c34ad80234c5ed4f3eeb922e27514e91cd955e2b
commits: 3
plan_head_after: 2dce52dd0c078a09a570c4346a913602e96c4c44

key-files:
  created:
    - nowcaster/src/nowcaster/watchdog.py
    - scripts/proof_status.py
    - tests/nowcaster/test_watchdog.py
    - tests/nowcaster/conftest.py
    - tests/scripts/test_proof_status.py
  modified:
    - nowcaster/src/nowcaster/cli.py
    - data/src/calledit_data/collectors/forward.py

key-decisions:
  - "Alerts are never downgraded to warnings: anything wrong fails the run; notes are for pending proofs under 48h and for checks that could not run"
  - "Thresholds are named constants asserted at both sides of every boundary: weekly due 3h after Tue 06:00, window 20h, final alert 66h, deadline 48h, collector 36h, head lag 3h, proof missing 24h, pending 48h (all strictly greater, except the due and window edges which are inclusive)"
  - "A lock-caller or rehearsal-caller finding names the file only; subjects are limited to letters, digits and ._- so no URL, path or secret can reach the public report"
  - "The database is read with a real query on every run; an unreachable or missing database is an alert carrying only the exception class name, never a fallback and never a created SQLite file"
  - "expected_runs is defined in the collectors package and used by both sides; a contract test runs run_forward against mocked healthy sources and pins that the written pairs equal it (16 pairs today)"

metrics:
  duration: one session
  completed: 2026-11-30
---

# Phase 2 Plan 10: The watchdog's brain Summary

**`nowcast watchdog` evaluates a pure function over the public ledger, a real database read, the collector run log, proof states, workflow states, the `LOCKS_ENABLED` switch and a fixed instant. It prints every problem as `ALERT <code> <subject>: <message>`, exits 1 on any alert, and cannot read a missing input as green. It also guards D-19: every production lock caller must exist, be active and carry the literal `mode: live`, and no rehearsal or scratch caller of `lock.yml` may remain once the switch is true.**

## Accomplishments

- **Task 1 (tracer), 7377983.** `watchdog.py` with the frozen `Finding`, `WatchdogInput` (keyword-only), `Evaluation`, the database-versus-git head rule (`git_behind_db` after 3h, `db_behind_git`, `head_hash_mismatch`), the final-lock rule and `db_unreachable`. `nowcast watchdog` loads the ledger through `load_ledger` (a chain failure is an alert, not a crash), reads the database head with a real query, prints, writes the report and exits 0 or 1. Four tests over a real chain in a temp SQLite store with the SYNTHETIC seed.
- **Task 2 (TDD), 3ff0f1f.** The full rule set: weekly missing and gap per ticker and Tuesday, the switch (`locks_switch_off`, `weekly_from_unset`), final windows, collector failed, stale and missing, proofs (missing, pending overdue, check failed, pending note), inactive workflows, verifier failed or not run, injected failure, unreadable inputs; the report and the findings fingerprint (SHA-256 over sorted code and subject pairs only); `expected_runs(plan)`; `caller_mode`, `check_lock_callers` (D-19 guardrail 3) and `check_rehearsal_callers` (D-19 deletion backstop); the CLI options `--sources`, `--proof-status`, `--workflow-states`, `--verifier-exit`, `--locks-enabled`, `--weekly-from`, `--workflows-dir`. 130 tests in `test_watchdog.py`.
- **Task 3 (TDD), 2dce52d.** `scripts/proof_status.py`: per proof the explorer-check exit and the git commit time, written to one sorted JSON file. Thirteen offline tests with a stub explorer and a temp git repository.

## Mutation checks (acceptance criteria)

Each guard was broken on purpose in `watchdog.py`, the focused test selection run, then the file restored:

| Mutation | Command | Exit with mutation | Exit restored |
|----------|---------|--------------------|---------------|
| `check_rehearsal_callers` ignores the switch | `pytest tests/nowcaster/test_watchdog.py -k rehearsal_caller` | 1 (7 failed) | 0 |
| `check_rehearsal_callers` skips names containing rehearsal | same | 1 | 0 |
| `check_lock_callers` treats mode rehearsal as healthy | `pytest tests/nowcaster/test_watchdog.py -k lock_caller` | 1 | 0 |

`grep -c rehearsal_caller_present watchdog.py` prints 1 and `grep -c lock_caller_not_live` prints 2 (both at least 1).

## Verification

| Check | Result |
|-------|--------|
| `pytest tests/nowcaster/test_watchdog.py -q` | 130 passed |
| `pytest tests/nowcaster/test_watchdog.py -k lock_caller` / `-k rehearsal_caller` | pass (the rehearsal selection has 30 tests, above the required 7) |
| `pytest -q -m "not postgres"` (full suite) | 1513 passed, 43 deselected (Postgres, not run locally; this plan adds none) |
| `pytest tests/nowcaster tests/scripts -m "not postgres"` | 638 passed |
| `pytest tests/nowcaster/test_watchdog.py tests/data -m "not postgres"` | 550 passed |
| `pytest tests/scripts/test_proof_status.py` | 13 passed |
| `pytest tests/leakage/test_no_ambient_clock.py` | 25 passed (watchdog.py never reads the clock; the CLI injects `now_utc`) |
| `ruff check .` | clean |
| `git diff --exit-code 1f4c9a3 -- PREREGISTRATION.md config/universe.toml` | unchanged |
| Real run `scripts/proof_status.py --ledger-dir ledger` (two public explorers, once) | proofs 0 and 3 both exit 0 (Bitcoin-confirmed) |
| `nowcast watchdog --quarter Q3FY27 --proof-status build/proof-status.json --verifier-exit 0` on this machine | no proof alert; the only alert is `db_unreachable` (no local database in the worktree), with the note that collectors and the head comparison were not evaluated |
| The two real caller files, read with `caller_mode` (information only, not a test) | `live` for both; `check_rehearsal_callers(real directory, "true")` returns nothing today |

## Tests worth naming

- Every threshold is asserted on both sides: weekly due at 3h (exactly and one second before), the 20h window edges, final alert at 66h, overdue at 48h, end at 7 days, collector 36h, lag 3h, proof missing 24h, pending 48h.
- The lock-caller guard has 15 not-live variants (rehearsal, expression, quoted, single quoted, trailing comment, upper case, missing key, key twice, comment only, plan job only, env block only, other workflow, empty file, no jobs, flow-style `with`), each giving exactly one `lock_caller_not_live` for that file; disabled and not live gives two findings; results are identical for every switch value and for far-apart clocks.
- The rehearsal guard is silent for the switch false, unset, empty, `no`, `1`, `0`, `off`; alerts for `true`, `True`, ` TRUE `; flags the four scratch names and a differently named caller by content (also as a list item); ignores a call that only sits in a comment; never flags the production callers or `lock.yml`.
- CLI: a temp directory with a scratch caller prints `ALERT rehearsal_caller_present rehearsal-dispatch-caller.yml` with `--locks-enabled true` and nothing with `false`; an unlistable workflows directory gives two `lock_caller_missing` alerts and no crash.
- The contract test runs `run_forward` over mocked healthy Apple, Play and careers sources and requires the 16 written `(source, subject)` pairs to equal `expected_runs(plan)`.

## Deviations from Plan

1. **[Rule 3] A shared fixture import.** `tests/nowcaster/conftest.py` (new, 5 lines) re-exports the `lock_env` fixture from `tests/ledger/conftest.py`, because the plan builds its CLI tests on `LockEnv` and the fixture is not visible from `tests/nowcaster`. No test or production code changed.
2. **[Rule 2] Two extra alert codes for missing information.** The plan's rule that the watchdog never claims green on missing information needs a code for inputs the CLI was told about but cannot use: `input_unreadable` (a `--sources`, `--proof-status` or `--workflow-states` file that is missing or malformed; the subject is the input name) and `proof_commit_unknown` (a pending proof whose commit time is unknown, so its age cannot be judged). `ledger_unreadable` also covers an empty git ledger. These are alerts, never silent notes. Plan 02-11 needs no change for them.
3. **Collector rows in the CLI tests.** The plan says the tracer tests skip collector checks with a note because the config lists no subjects. With the real universe and the real `config/sources.toml` the subjects are always listed, so the CLI tests insert one healthy run row per expected subject (16, through the production `insert_collector_run`) instead. The note path (`no expected collector subjects`) is covered by the evaluator tests.
4. **Switch rule compares exactly.** `locks_switch_off` and `weekly_from_unset` use exact `true` (as `lock.yml` and both callers do in bash), while the rehearsal-caller backstop is case-insensitive after stripping, as specified (GitHub's `==`). A value such as `True` therefore alerts on the switch rule, which is the safe direction.
5. **Rehearsal-caller content match is slightly lenient.** A `uses: ./.github/workflows/lock.yml` line followed by a trailing comment or quotes still counts as a call; the plan's exact-line wording would have let that evade the backstop. A line only inside a comment never matches.

No architectural change, no package installed, `PREREGISTRATION.md` and `config/universe.toml` untouched, STATE.md and ROADMAP.md not modified (the orchestrator owns them).

## What remains for the human or later plans

- `watchdog.yml` (Plan 02-11) must feed this command: run `scripts/verify_ledger.py` and pass its exit code, run `scripts/proof_status.py`, write the workflow states JSON (file name to state, for example from `gh api repos/{owner}/{repo}/actions/workflows`, using the base name of each path), pass `--locks-enabled "${{ vars.LOCKS_ENABLED }}"` and `--weekly-from`, check out with `fetch-depth: 0` so commit times exist, and upsert the issue keyed on the fingerprint line of the report. Plan 02-11 also pins the two guards over the real workflow directory.
- Plan 02-14 deletes the two scratch callers before `LOCKS_ENABLED` is set; from then on `rehearsal_caller_present` is live.
- Nothing was pushed and no workflow was dispatched.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-02-41, T-02-42, T-02-43, T-02-44, T-02-63 and T-02-65 are mitigated and tested (calendar-based expectations with boundary tests; real query with class-name-only failure and no fallback; every unevaluated check is a note or an alert; no http, at sign, path or exception text in any output; the lock-caller and rehearsal-caller guards with mutation checks). No package was installed (T-02-SC).

## Self-Check: PASSED

- Created files exist: `watchdog.py`, `proof_status.py`, `test_watchdog.py`, `test_proof_status.py`, `tests/nowcaster/conftest.py`.
- Commits 7377983, 3ff0f1f and 2dce52d are ancestors of HEAD.
- `PREREGISTRATION.md`, `config/universe.toml`, STATE.md and ROADMAP.md untouched.
