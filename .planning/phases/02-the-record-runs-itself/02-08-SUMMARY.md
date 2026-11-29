---
phase: 02-the-record-runs-itself
plan: "08"
subsystem: lock-workflow
tags: [github-actions, ledger, lock, schedule, workflow_call, concurrency, rehearsal-isolation]
status: partial
requires:
  - phase: 02-03
    provides: scripts/verify_ledger.py with --check-rules-files
  - phase: 02-05
    provides: collector foundation (cli.py collect/runs block, left intact)
provides:
  - "nowcast predict --ticker (repeatable) and --skip-expired"
  - "lock.yml: schedule (Tue 06:00 UTC), workflow_call, LOCKS_ENABLED gate, explicit-input-first resolution, job-level queue-max ledger concurrency, verify before and after append, explicit commit paths"
  - "scripts/git_push_retry.py (push, rebase on rejection, proofs-only conflict resolution)"
  - "tests/scripts/gha_expr.py expression evaluator, reused by Plan 02-09"
  - "rehearsal-isolation proof at four layers (D-19 guardrail 1)"
affects: [02-09, 02-10, 02-11, 02-14]
key-files:
  created:
    - scripts/git_push_retry.py
    - tests/scripts/gha_expr.py
    - tests/scripts/test_lock_input_resolution.py
    - tests/scripts/test_git_push_retry.py
  modified:
    - nowcaster/src/nowcaster/lock.py
    - nowcaster/src/nowcaster/cli.py
    - nowcaster/src/nowcaster/exit_codes.py
    - .github/workflows/lock.yml
    - data/src/calledit_data/db/settings.py
    - tests/scripts/test_lock_workflow.py
    - tests/ledger/test_predict_e2e.py
    - tests/ledger/test_lock_guard.py
    - tests/ledger/test_skeleton_e2e.py
decisions:
  - "A ticker that is not an enabled company exits 2 (usage) with a fixed message before anything is read from the database; a new EXIT_USAGE = 2 constant names it, the four documented exit codes are unchanged"
  - "--skip-expired skips only past_earliest_plausible_reveal; nothing appended with only skips is exit 0 and prints 'nothing to lock'; a skipped company never hides a gap or another refusal"
  - "The record commit step commits only when something is staged (git diff --cached --quiet), so a weekly run that locks nothing stays green instead of failing on an empty commit"
  - "Guard uses bash [[ =~ ]] under LC_ALL=C for ticker and quarter so a value with an embedded newline cannot pass a line-oriented grep"
metrics:
  duration: "about 2 hours"
  completed: 2026-11-30
  tasks_completed: "2 of 3 fully; Task 3 script part done, GitHub branch rehearsal and main merge NOT done (see Blocked)"
estimate:
  tokens: 150000
actuals:
  tokens: 21000
  tasks: 2
  commits: 3
plan_head_before: 719c250b5cc85d175eafabf0cfccd32bb05ab661
plan_head_after: 9a87882
---

# Phase 02 Plan 08: lock.yml unattended locks, push retry and rehearsal-isolation proof Summary

`lock.yml` can now run the weekly lock unattended behind `LOCKS_ENABLED`, be called by thin final-lock workflows whose explicit inputs always beat the schedule defaults, and cannot be displaced from the `ledger` concurrency queue. `nowcast predict` gained `--ticker` and `--skip-expired`. The branch rehearsal on GitHub (second half of Task 3) was NOT run: the repository's pre-push preflight blocks any push from this worktree.

## What was built

**Task 1 (tracer, commit 8d380e6).** `run_lock` takes keyword-only `tickers` and `skip_expired`. A skipped outcome status and `<TICKER> SKIPPED <reason>` line were added. Exit logic: records appended with a gap or refusal is 3; nothing appended with any refusal is 4; nothing appended with only skips is 0. Defaults are byte-for-byte the old behaviour. lock.py still reads only the four GitHub environment variables. The tracer gate re-ran `uv run pytest tests/ledger -q -m "not postgres"` (249 passed) before expanding.

**Task 2 (commit 4058442).** lock.yml rewritten in place:
- triggers: dispatch (four old inputs byte-identical, plus kind and ticker), workflow_call (typed inputs, required `DATABASE_URL` secret), schedule `0 6 * * 2`;
- the workflow-level concurrency block is gone; the group is declared once, at job level, with `cancel-in-progress: false` and `queue: max`;
- job-level `if` admits non-schedule events, and a schedule event only when `vars.LOCKS_ENABLED == 'true'` or the explicit input mode is `rehearsal`;
- env resolution: explicit input, then schedule default, then fixed default; quarter is input, then `vars.LOCK_QUARTER`, then `Q3FY27`;
- Guard: exact `rehearsal` or `live` MODE (`mode must be rehearsal or live`), action, kind, ticker and quarter shape, ticker required for final, live on schedule needs `LOCKS_ENABLED == true`, other live needs `confirm_live == LIVE`, live needs main; prints one `resolved:` line;
- verify_ledger.py runs before the append (with `--check-rules-files` for predict; a missing live ledger refuses) and again after export, before any `git add`;
- the pre-predict proof upgrade step is removed; `git add -A` is gone; the lock commit adds only `ledger.jsonl` and `snapshots`, the stamp step only the new proof, the upgrade action only `proofs/`; every push is `python3 scripts/git_push_retry.py --repo-dir "$COMMIT_DIR" --branch "$PUSH_REF"`.
`settings.py` gained the one rehearsal rule: a ledger directory equal to or inside the live `ledger/` is refused with a fixed message. `LOCKS_ENABLED` was not set.

**Task 3, script part (commit 9a87882).** `scripts/git_push_retry.py` (stdlib only, no environment read, fixed messages, never prints the remote URL). Rebases on rejection, resolves a conflict to the upstream copy only when every conflicted path is `ledger/proofs/<n>.ots`, aborts the rebase and exits 1 on anything else, bounded attempts (default 3). 8 tests against local bare repositories.

## Rehearsal isolation (D-19 guardrail 1): the schedule+rehearsal carve-out was proved safe at four layers

1. Expression matrix (`test_lock_input_resolution.py`): event x mode input x LOCKS_ENABLED (2 x 6 x 5) through the evaluator, with a model of the Guard (exact strings only) and of Prepare (live targets only for exact `live`).
2. Structure (`test_lock_workflow.py`): the Prepare step is split at its top-level if/else/fi; the else branch writes exactly the five scratch values, `CALLEDIT_ENV` is assigned only twice in the file, every push takes its branch from `PUSH_REF`.
3. Guard run under bash: the real Guard script executed in a subprocess for 9 bad modes, 6 switch values and the live/dispatch/ticker/quarter cases; no sentinel `DATABASE_URL` value ever appears in output. **The bash cases ran locally** (Git Bash found and probed); they fail rather than skip when `CI` is set.
4. Settings (`test_skeleton_e2e.py`): schema sweep (only `calledit_rehearsal` accepted) and ledger-directory sweep (`ledger`, `ledger/`, `./ledger`, `ledger/proofs`, the absolute path refused without echoing path or URL; `rehearsal/ledger` accepted).

Mutation checks (all performed, restored afterwards):

| Mutation | Command | Mutated exit | Restored exit |
|---|---|---|---|
| (1) job `if` carve-out widened to `inputs.mode != 'live'` | `pytest tests/scripts -k rehearsal_isolation` | 1 | 0 |
| (2) PUSH_REF in the else branch set to main | same | 1 | 0 |
| (3) rehearsal ledger-directory rule removed from settings.py | `pytest tests/ledger/test_skeleton_e2e.py -k rehearsal_isolation` | 1 | 0 |
| (4) KIND expression evaluates the schedule default first | `pytest tests/scripts/test_lock_input_resolution.py` | 1 | 0 |

`-k rehearsal_isolation` selects 159 tests across the matrix, structure, Guard-run and Settings layers.

The matrix proves lock.yml's expressions under GitHub's DOCUMENTED semantics. That a real callee sees the caller's schedule event and `vars` (RESEARCH A4) is only confirmable on GitHub, by Plan 02-14's scratch scheduled-caller rehearsal.

## Deviations from Plan

### Test assertions replaced or changed deliberately (as the plan required)

- `tests/scripts/test_lock_workflow.py`: the Phase 1 substring assertion `"group: ledger\n  cancel-in-progress: false" in TEXT` (a workflow-level block) was replaced by the stricter, job-level, exactly-once test `test_the_ledger_concurrency_group_is_declared_once_at_job_level` (also asserts no other workflow declares the group). Every other existing assertion is unchanged and passes.
- `tests/ledger/test_lock_guard.py::test_predict_has_no_time_override_option`: expected option sets widened to `{quarter, kind, ticker, skip_expired}` / `{quarter, kind, ticker, skip-expired}`; the time-word and clock-name checks over every name are untouched.
- `tests/ledger/test_predict_e2e.py`: `test_predict_help_lists_the_exit_codes_and_only_two_options` renamed `..._only_the_allowed_options`, expected set `{--quarter, --kind, --ticker, --skip-expired}`.

### Auto-fixed

**1. [Rule 2 - Missing critical] Empty-commit guard in the record step.** A weekly run with `--skip-expired` that locks nothing exports an unchanged ledger; a bare `git commit` would fail the run. The step now commits and pushes only when something is staged.
**2. [Rule 1 - Bug] Guard ticker/quarter checks use `[[ =~ ]]`, not `grep -E`.** grep matches per line, so `Q3FY27\nQ4FY27` would pass; covered by a bash-run test.
**3. [Rule 3 - Blocking] Credential-like test sentinel.** The first sentinel URL host (`sentinel-host.invalid`) tripped `scripts/preflight_publish.py`; it now uses the allowlisted `example.invalid`. The two task commits were re-created (soft reset of my own unpushed commits) so the credential-like text is not in history.

## Blocked: Task 3 GitHub validation and main merge were NOT done

The plan's second half (push branch `phase-02-lock-workflow`, dispatch `rules` and `predict weekly` rehearsals, check lock_kind weekly and `result: PASS` in the logs, discard scratch, fast-forward main, see ci-postgres green) was not executed.

- Reason: every `git push` from this worktree runs the repo pre-push preflight, which reports `current branch is not main` (any worktree branch) and a pre-existing credential-like finding in Plan 02-05's `tests/data/test_collect_cli.py:266` (`SECRET_URL` host `db.secret-host.example` is not in the preflight allowlist; first seen in commit e938f80). Hooks are on and `--no-verify` is forbidden, so no push was attempted past the hook. Nothing was pushed or dispatched; no remote state changed.
- Also by instruction, the orchestrator owns merging to main, so I did not fast-forward or push main.
- Preconditions verified: `gh variable list` is empty (no `LOCKS_ENABLED`), `gh api repos/KASHITOp/called-it/branches/rehearsal-ledger` is 404.
- Live ledger SHA-256 before and after (this plan changed nothing under `ledger/`): `f226643c3fc1ea95305d8c091ee324d08c55fe906195da128a026ed98d150893`.
- Needed from the orchestrator or user: either allowlist the 02-05 test host (or change it to an allowlisted one) and run the branch rehearsal from a context where the preflight passes, or run the two rehearsal dispatches on the merged branch before enabling anything. Because lock.yml reaches main with an inert schedule (`LOCKS_ENABLED` unset) this is safe to merge first, but Task 3's "validated on GitHub before main sees it" acceptance is unmet until the rehearsals run (`rules`, then `predict` with `kind=weekly`, quarter Q3FY27, mode rehearsal).

## Verification run here

- `uv run pytest -q -m "not postgres"`: 1249 passed (full suite, before the last sentinel edit); after it, `tests/scripts` and `tests/ledger`: 581 passed.
- `uv run ruff check .` clean; `ruff format --check` clean on nowcaster, tests, data, scripts.
- `tests/leakage/test_no_ambient_clock.py`: 25 passed.
- `uv run nowcast predict --help` lists `--quarter`, `--kind`, `--ticker`, `--skip-expired` and the four exit codes.
- Acceptance greps on lock.yml: `mode must be rehearsal or live` 1, `resolved:` 1, `queue: max` 1, `LOCKS_ENABLED` 6, `workflow_call` 3, workflow-level `concurrency:` 0, the cron line 1; `cannot use the live ledger directory` in settings.py 1.
- `git diff --exit-code 1f4c9a3 -- PREREGISTRATION.md config/universe.toml`: exit 0.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model (T-02-29, 30, 31, 32, 33, 34, 35, 57, 61 mitigations are implemented and tested; T-02-31 push retry tested against local bare repositories only).

## Self-Check: PASSED

Commits 8d380e6, 4058442, 9a87882 exist on the branch; created files exist (`scripts/git_push_retry.py`, `tests/scripts/gha_expr.py`, `tests/scripts/test_lock_input_resolution.py`, `tests/scripts/test_git_push_retry.py`).
