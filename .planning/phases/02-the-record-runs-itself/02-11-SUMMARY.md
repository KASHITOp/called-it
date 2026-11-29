---
phase: 02-the-record-runs-itself
plan: "11"
subsystem: watchdog-workflow
tags: [watchdog, github-actions, ops, proofs, concurrency, issue-upsert, lock-caller-guard, rehearsal-caller-guard, d-19]
status: complete-locally-awaiting-github-evidence

requires:
  - phase: 02-the-record-runs-itself
    provides: lock.yml and git_push_retry.py (02-08), final-lock callers (02-09), nowcast watchdog, proof_status.py and the two D-19 rules (02-10)
provides:
  - .github/workflows/watchdog.yml: upgrade job (group ledger-proofs, proofs-only commits) then check job (read-only plus issues write), dispatch only
  - scripts/watchdog_issue.py: one issue per persisting problem (create, comment on a changed fingerprint, close on the first clean run), live and rehearsal scoped apart
  - tests: workflow structure with the proofs-only commit step run in bash, the repository concurrency inventory, the watchdog timing against the final-lock triggers, the lock-caller guard and rehearsal-caller backstop over the real files
  - docs/OPERATIONS.md: the watchdog runbook (every alert code, latency, issue lifecycle, notifications, rehearsal commands, the two groups)
affects: [02-12 ci, 02-14 rehearsal and go-live pre-flight]

requirements-completed: []
requirements-partial: [OPS-02]

actuals:
  tokens: 60000
  tasks: 3
  commits: 3
plan_head_before: 9a9766ed73ff43a69c5d9017b12efa8f18c72189
commits: 3
plan_head_after: 3ae6c7acb12e241ca30f3dd999dc31bca527577e

key-files:
  created:
    - .github/workflows/watchdog.yml
    - scripts/watchdog_issue.py
    - tests/scripts/test_watchdog_issue.py
    - tests/scripts/test_watchdog_workflow.py
    - tests/scripts/test_concurrency_groups.py
    - tests/scripts/test_watchdog_schedule_coupling.py
    - tests/scripts/test_watchdog_lock_callers.py
  modified:
    - docs/OPERATIONS.md
    - tests/scripts/test_final_lock_schedule.py
    - tests/scripts/test_lock_workflow.py

key-decisions:
  - "The schedule: block is NOT in watchdog.yml. The plan forbids it before rehearsal dispatches prove the alert path, and this run may not push or dispatch, so that evidence does not exist. The cron test skips until the block is present and then requires exactly the coupling constant (23 4 * * *)."
  - "The proofs-only commit step stages an explicit list built from the proofs glob, resolved relative to the git repository (COMMIT_DIR), and aborts if any staged path is not ledger/proofs/<n>.ots. Running it in bash against throw-away repositories found that a cwd-relative glob stages nothing in the rehearsal worktree layout."
  - "The check job installs the ots group: scripts/proof_status.py runs ots_explorer_check.py, which imports the OpenTimestamps library."
  - "The alert issue is keyed on a hidden fingerprint marker (HTML comment) in the body and in every comment; a missing marker is treated as a changed fingerprint (comment), never as unchanged."

metrics:
  duration: one session
  completed: 2026-11-30
---

# Phase 2 Plan 11: The daily watchdog workflow Summary

**watchdog.yml is written, tested and committed, dispatch-only. An upgrade job in its own concurrency group `ledger-proofs` commits only proof files; a read-only check job verifies the ledger, builds proof status and workflow states, runs `nowcast watchdog` with the real database query, fails the run on any alert and keeps exactly one up-to-date issue. Everything that can be proven locally is proven. The rehearsal on real GitHub infrastructure, and with it the `schedule:` trigger, are NOT done: this run was forbidden to push or dispatch.**

## What was built

- **Task 1 (tracer), c1bdb0f.** `watchdog.yml` check job (dispatch only: inputs mode, inject_failure, confirm_live) and `scripts/watchdog_issue.py` with 40 tests. Steps: Guard, checkout (fetch-depth 0), setup-uv pin, Prepare ledger directory (lock.yml's logic verbatim), `uv sync --locked --group ots`, Verify the public ledger (exit captured, not failed), Proof status, Workflow states (no fallback, `jq -e 'length > 0'`), Run the watchdog (DATABASE_URL in step env only; `--locks-enabled "$LOCKS_ENABLED"` only in the live branch), issue upsert (`if: always()` once there is an exit code), and a last step that exits with the watchdog's code.
- **Task 2 (auto, tdd), bcc5d8a.** The `upgrade` job: group `ledger-proofs`, `cancel-in-progress: false`, `contents: write`, no database, no secret; upgrades each proof, then "Commit only proofs" and a push through `scripts/git_push_retry.py`. The check job is now `needs: upgrade` with `if: always()`. Tests: `test_watchdog_workflow.py` (32), `test_concurrency_groups.py` (7), `test_watchdog_schedule_coupling.py` (15), `test_watchdog_lock_callers.py` (about 40).
- **Task 3 (auto), 3ae6c7a.** The watchdog sections of `docs/OPERATIONS.md` and the cron assertion (skips until a `schedule:` block exists). The schedule itself was withheld (see below).

## Groups inventory (pinned by test)

| Group | Declared in | Job | cancel-in-progress | Notes |
|---|---|---|---|---|
| `ledger` | lock.yml | `lock` | false | `queue: max`; callers declare none |
| `ledger-proofs` | watchdog.yml | `upgrade` | false | never `ledger` |
| `collect` | collect.yml | workflow level | false | |
| `ci-${{ github.ref }}` | ci-postgres.yml | workflow level | true | pull-request CI only; see deviation 2 |

## What did NOT happen, and what remains for the human

This run had no permission to push or to dispatch workflows. Nothing here was run on GitHub. Exactly what remains:

1. **Push the three task commits** (and the SUMMARY commit) to main. watchdog.yml cannot be dispatched until it is on the default branch.
2. **Task 1 rehearsal evidence (acceptance criteria of Task 1).** On the scratch chain: `gh workflow run lock.yml --ref main -f action=rules -f mode=rehearsal`, then `-f action=predict -f mode=rehearsal -f kind=weekly`, then `gh workflow run collect.yml --ref main -f mode=rehearsal`, each waited for. Then dispatch `watchdog.yml -f mode=rehearsal` and expect green (and no `lock_caller_*` or `rehearsal_caller_present` finding in the report); then `-f inject_failure=true` (red, one issue labelled `watchdog` and `rehearsal`, assigned to the owner); again (still one open issue; a comment only if the fingerprint changed); then a clean dispatch (green, the issue closed). Record run ids and the issue number. The exact commands are in docs/OPERATIONS.md under "Rehearsing the alert path". If the first clean run is red, read the report in the log, fix the cause and repeat.
3. **Task 2 rehearsal evidence.** Re-run the normal rehearsal (both jobs green), then dispatch `lock.yml -f action=predict -f mode=rehearsal -f kind=weekly` and the watchdog in rehearsal mode within seconds of each other and confirm both succeed, neither cancelled or skipped. Then discard: `uv run nowcast db drop-scratch --schema calledit_rehearsal` (local .env, never printed), delete the `rehearsal-ledger` branch, confirm `gh issue list --label rehearsal --state open` is empty, `gh api repos/KASHITOp/called-it/branches/rehearsal-ledger` returns 404 and `git status --short ledger` is empty.
4. **Enable the schedule (Task 3), only after 2 and 3.** Add to the `on:` block of watchdog.yml, committed by the OWNER account (GitHub emails whoever last edited the cron lines):
   ```
   on:
     schedule:
       - cron: "23 4 * * *"
     workflow_dispatch:
   ```
   `tests/scripts/test_watchdog_workflow.py::test_the_only_schedule_is_one_daily_cron_equal_to_the_coupling_constant` then stops skipping and passes (verified here with a temporary, uncommitted edit; the file was restored). On a schedule event the mode already resolves to live, inject_failure to empty and the switch, weekly date and quarter to the repository variables. Then `gh workflow view watchdog.yml` should show it active, and after 04:23 UTC the next day `gh run list --workflow watchdog.yml --limit 3` should show an event "schedule" run (the one human check of Task 3; a schedule event cannot be dispatched).

## Mutation checks (acceptance criteria), all local, all restored

| Check | Command | With mutation | Restored |
|---|---|---|---|
| 1. `rehearsal-x.yml` present (uncommitted) | `LOCKS_ENABLED=true pytest tests/scripts/test_watchdog_lock_callers.py -q -k rehearsal_caller_absent` | exit 1 | after deletion exit 0 |
| 1b. same file, variable not set | same without the variable | exit 0 (test skipped) | n/a |
| 2. live branch omits `--locks-enabled` | `pytest ... -k rehearsal_caller` | exit 1 | exit 0 |
| 3. `check_rehearsal_callers` ignores names containing rehearsal | `pytest ... -k rehearsal_caller` | exit 1 (only after adding the name-alone test, see below) | exit 0 |
| 4. final-lock-a.yml `mode: live` changed to `mode: rehearsal` | `pytest tests/scripts/test_watchdog_lock_callers.py -q` | exit 1 | exit 0 |
| 4b. same mutation | `pytest tests/scripts/test_final_lock_schedule.py -q -k hard_coded_live` | exit 1 | exit 0 |
| 5. watchdog.yml group `ledger-proofs` changed to `ledger` | concurrency and workflow tests | 5 failed | restored |

Mutation 3 first PASSED with the mutation (exit 0): the in-memory addition test also contains a `uses: lock.yml` line, so content detection alone flagged it. Added `test_rehearsal_caller_named_file_is_flagged_by_name_alone` (four names, trivial content) and the mutation then fails as required.

## Verification

| Check | Result |
|---|---|
| `pytest -q -m "not postgres"` (full suite) | 1647 passed, 2 skipped, 43 deselected |
| `pytest tests/scripts -q` | 576+ passed, the two skips are the env-gated go-live test and the not-yet-present cron |
| `pytest tests/scripts/test_watchdog_lock_callers.py -q -k rehearsal_caller` | 23 passed, 1 skipped (plan floor: 7) |
| `LOCKS_ENABLED=true pytest ... -k rehearsal_caller_absent` | 1 passed, not skipped (the clean tree) |
| `pytest tests/scripts/test_watchdog_lock_callers.py -q` | passed, one skip (Test 11), far above the plan floor of 12 |
| `ruff check .` | clean |
| `grep -c "ledger-proofs" watchdog.yml` | 1; `grep -c "^  schedule:"` 0 (by design); `grep -c lock_caller_not_live docs/OPERATIONS.md` 1; `grep -c rehearsal_caller_present docs/OPERATIONS.md` 1 |
| workflow YAML | parsed with PyYAML via an ephemeral `uv run --with`, not added to the project |

## Deviations from Plan

1. **[Rule 1 - Bug] Proofs-only commit step staged nothing in rehearsal.** My first version expanded `"$rel"/proofs/*.ots` relative to the process cwd, but `git -C "$COMMIT_DIR"` resolves paths relative to the repository, so the rehearsal worktree layout (`COMMIT_DIR=rehearsal`) staged nothing. Caught by the bash test of the step, fixed by building the list from `"$LOCK_LEDGER"/proofs/*.ots` and stripping `"$COMMIT_DIR"/`. Both layouts are now tested (commit, no-op, refusal when a non-proof path is staged, no proof files).
2. **[Rule 1 - Bug in plan] The inventory is not literally "only three groups, all cancel false".** `ci-postgres.yml` (earlier plan) has the group `ci-${{ github.ref }}` with `cancel-in-progress: true`, correct for pull-request CI. The inventory test allows exactly that exception: a file named `ci*.yml` whose group starts with `ci-`, which must not write (`contents: write`) and must not be scheduled. Every other group is the three named above, each declared once, each with cancel false. Plan 02-12's ci.yml fits the exception if it keeps the `ci-` prefix.
3. **[Rule 3 - Blocking] Two earlier tests matched `group: ledger` as a prefix** and failed once `group: ledger-proofs` existed: `test_final_lock_schedule.py::test_the_ledger_group_exists_in_exactly_one_place_and_it_is_lock_yml` and `test_lock_workflow.py::test_the_ledger_concurrency_group_is_declared_once_at_job_level`. Both now match the whole word (`group: ledger(?![\w-])`). No assertion was weakened.
4. **[Rule 3] The check job syncs the `ots` group** (plan said plain `uv sync --locked`): `proof_status.py` runs `ots_explorer_check.py`, which imports the OpenTimestamps library; without the group every proof would read as failed. A test pins it.
5. **[Rule 2] Proof status path handling.** `proof_status.py` takes absolute ledger paths (`$PWD/$LOCK_LEDGER`) and `--repo-dir "$COMMIT_DIR"`, because it asks git for a proof's commit time with the path relative to `-C`. With a relative path in the rehearsal worktree every proof would read as `proof_commit_unknown`.
6. **[Rule 2] The Proof status step tolerates a failed script on purpose** (no ledger means no status file, and the watchdog then raises `input_unreadable`; it never reads that as healthy). The Workflow states step tolerates nothing, as the plan requires. The upgrade job also runs the whole proof loop before failing on an unexpected `ots upgrade` output, so one odd proof cannot stop the others from being upgraded and committed.
7. **[Rule 2] The issue script refuses** an exit code other than 0 or 1, one that disagrees with the report's alert count, a report without an alert count or fingerprint line, and a malformed `--assignee` (so a refused call never closes an issue). `--assignee` is passed as `--assignee=LOGIN` so a hostile value cannot become an option.
8. **Line endings.** Several of my first test files were written with CRLF by a Windows Python write; normalised to LF (the repository convention) before the Task 2 commit. The Task 1 commit of `test_watchdog_issue.py` is CRLF and is rewritten as LF in the Task 2 commit.
9. **Rehearsal parity** (plan Test 6) is exact text equality of the Prepare ledger step with lock.yml's, in both jobs.

No architectural change, no package added to the project, `PREREGISTRATION.md` and `config/universe.toml` untouched, STATE.md and ROADMAP.md not modified.

## Known limits (stated plainly)

- Nothing was run on GitHub. The jq reduction of the workflow list, `gh api --paginate`, `gh issue` calls, the `if: always() && env.WATCHDOG_EXIT != ''` expressions and `git worktree add --orphan` on a runner are exercised only by the rehearsal of step 2 above. jq is not installed on this machine; the filter was checked by reading only.
- The issue script and the commit step are tested with a fake `gh` and throw-away git repositories; the real `gh issue list --json comments` shape is assumed from the documented fields.
- A rehearsal run made after 28 December also sees the final-lock expectations for the scratch ledger (the rehearsal does not pass the switch, but the final rule is calendar-based); documented in the runbook.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-02-45 (own group, inventory test, `needs`/`always()` order), T-02-46 (permissions asserted per job), T-02-47 (fingerprint, scoping, pure decision function), T-02-48 (explicit proofs list, abort on any other staged path, run in bash), T-02-49 (workflow states reported, only `active` healthy), T-02-64 (states step cannot fail quietly, guard in both modes, Tests 7 and 8, two-parser mutation) and T-02-66 (switch passed in the live branch, Tests 9 to 11, three mutations) are mitigated and tested locally; the GitHub-side confirmation is the rehearsal of step 2. T-02-SC: no package added.

## Self-Check: PASSED

- Created files exist: watchdog.yml, watchdog_issue.py and the five test files.
- Commits c1bdb0f, bcc5d8a and 3ae6c7a are ancestors of HEAD.
- `PREREGISTRATION.md`, `config/universe.toml`, STATE.md and ROADMAP.md untouched.
