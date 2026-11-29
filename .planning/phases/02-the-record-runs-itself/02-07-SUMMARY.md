---
phase: 02-the-record-runs-itself
plan: "07"
subsystem: collect-workflow
tags: [github-actions, collect, forward-signals, schedule, rehearsal, structural-test]
status: partial
requires:
  - phase: 02-05
    provides: nowcast collect --forward and nowcast runs
  - phase: 02-06
    provides: Play details and careers decisions sources
  - phase: 02-08
    provides: lock.yml conventions, tests/scripts/gha_expr.py
provides:
  - ".github/workflows/collect.yml (workflow_dispatch only, rehearsal by default, live ready for a schedule event)"
  - "tests/scripts/test_collect_workflow.py (25 structural and Guard-run tests)"
affects: [02-11, 02-14]
key-files:
  created:
    - .github/workflows/collect.yml
    - tests/scripts/test_collect_workflow.py
decisions:
  - "The schedule-event resolution (MODE defaults to live when inputs.mode is empty) is already in the job-level env of the dispatch-only workflow, so enabling the schedule later is a three-line trigger addition and nothing else"
  - "The structural test accepts the workflow with no schedule OR with exactly one cron equal to 0 2 * * *; any other cron fails. After the schedule lands the test is effectively the strict form"
metrics:
  duration: "about 40 minutes"
  completed: 2026-11-30
  tasks_completed: "Task 1 file and Task 2 test done locally; GitHub rehearsal, push and schedule NOT done (see Blocked)"
estimate:
  tokens: 70000
actuals:
  tokens: 14000
  tasks: 1
  commits: 2
plan_head_before: f0380575b5856b42723a9cd1d946c59467a8460a
plan_head_after: cd3d3e1a42df9aa0778a458f2a9624c61e060e33
---

# Phase 02 Plan 07: collect.yml daily forward collection Summary

`collect.yml` exists and is pinned by a structural test, but it has NOT been pushed, dispatched or scheduled: the executor instruction for this run was to do everything local and not push or dispatch workflows. The plan's own prohibition (no schedule on main before a rehearsal smoke run is recorded) is therefore honoured by leaving the schedule trigger out.

## What was built

**Task 1 (commit e426d01), file part only.** `.github/workflows/collect.yml`:
- trigger: `workflow_dispatch` only, inputs `mode` (choice `rehearsal` default or `live`) and `confirm_live`; no schedule yet;
- workflow-level `permissions: contents: read`; own concurrency group `collect`, `cancel-in-progress: false` (never `ledger`); default shell bash; one job on `ubuntu-24.04`, 15-minute timeout;
- job env carries `MODE` (explicit input, then `live` for a schedule event, then `rehearsal`), `CONFIRM_LIVE`, `EVENT`, `GIT_REF` only through env, never `${{ }}` in a run block;
- steps: Guard (mode exact `rehearsal`/`live`; live from a person needs `confirm_live == LIVE`; live always needs `refs/heads/main`; prints one `resolved:` line), checkout (SHA pin identical to lock.yml, `persist-credentials: false`), setup-uv (same SHA as lock.yml), `uv sync --locked`, target-schema step (`CALLEDIT_ENV=$MODE` to `$GITHUB_ENV`), migrate-and-check (`alembic upgrade head`, `nowcast db check`, `DATABASE_URL` step-level env), collect (`nowcast collect --forward`, captures its code, always runs `nowcast runs --limit 30`, then exits with the collect code, else the runs code);
- no `git push`, no ledger directory, no issue write, no retry or catch-up (D-13).

**Task 2 (commit cd3d3e1), test part only.** `tests/scripts/test_collect_workflow.py`, regex style plus the existing `gha_expr.py` evaluator and a bash run of the real Guard: dispatch present and no pull_request/workflow_run/push/workflow_call trigger; at most one cron and it must be `0 2 * * *`; permissions exactly `contents: read`, no write anywhere; concurrency group exactly `collect`, the word `ledger` absent from the code; `DATABASE_URL` only on step-level `env:` lines of exactly the two database steps and absent from the Guard and from the part above `jobs:`; no `${{` in any of the three run blocks; no shell tracing; both `uses` SHA-pinned and a subset of lock.yml's pins; `persist-credentials: false`; Guard text requires `refs/heads/main`; `alembic upgrade head`, `nowcast db check`, `nowcast collect --forward`, `nowcast runs --limit 30` in order; no retry/sleep/continue-on-error; no git write or `gh` write; env expressions evaluated (schedule resolves to live, dispatch to rehearsal by default); Guard cases under bash (9 bad modes, live matrix, rehearsal from any ref; fail not skip under `CI`).

Mutation checks (performed, workflow restored afterwards): adding the `schedule` block with `0 2 * * *` passes (25 passed); changing it to `0 3 * * *` fails `test_the_only_schedule_is_one_daily_cron_at_0200_utc`; changing `contents: read` to `contents: write` fails `test_permissions_are_exactly_contents_read_and_nothing_can_write`.

## Verification run here

- `uv run pytest tests/scripts/test_collect_workflow.py tests/scripts/test_lock_workflow.py -q`: 68 passed.
- `uv run pytest tests/scripts -q`: 342 passed (before the final `ruff format` of the new test file; the 68 above ran after it).
- `uv run ruff check .` clean; `ruff format` applied to the new test.
- `git status --short ledger`: nothing (live ledger untouched). PREREGISTRATION.md and config/universe.toml untouched.

## Blocked: what remains for a human (nothing was pushed or dispatched)

The runner-reachability table the plan requires is NOT available; it needs a real GitHub run. Table to fill in (source, subject, status, rows, error):

| source | subject | status | rows | error |
|---|---|---|---|---|
| Apple RSS chart | in top-free | not run | - | - |
| Apple lookup (rating counts) | each Apple app | not run | - | - |
| Play app details | six packages | not run | - | - |
| careers | three companies (unavailable decisions) | not run | - | - |

Steps, in order (Task 1 remainder, then Task 2 remainder):

1. Merge this branch to main and push it (the repo pre-push preflight must pass; 02-08 recorded that it blocks pushes from worktree branches and flags the `SECRET_URL` host `db.secret-host.example` in `tests/data/test_collect_cli.py:266`). collect.yml is dispatch-only at this point, so merging it is inert.
2. `gh workflow run collect.yml --ref main -f mode=rehearsal`, watch it, `gh run view <id> --log`. Migrate-and-check must succeed; the collect step may succeed or exit 3 (a source unreachable from runner IPs, assumption A1, is an acceptable and informative outcome). Record the `nowcast runs` lines in the table above.
3. Locally with the live `.env`, never printing the URL: `uv run nowcast db drop-scratch --schema calledit_rehearsal`; then `git status --short ledger` must print nothing.
4. Only then enable the schedule: in `.github/workflows/collect.yml` add, directly under the `confirm_live` input block and before `permissions:`:

   ```
     schedule:
       - cron: "0 2 * * *"
   ```

   Nothing else changes: the schedule-event resolution to live is already in the job env and the Guard already needs only the main ref for a schedule event. Run `uv run pytest tests/scripts -q` (the test already accepts exactly this cron), commit, push, and confirm with `gh workflow view collect.yml`.
5. Human check the next morning after 02:00 UTC (first scheduled run about 3 Dec 2026): `gh run list --workflow collect.yml --limit 3` shows an event `schedule` run, and `uv run nowcast runs` with the live `DATABASE_URL` shows that day's rows.

## Deviations from Plan

- **Plan Task 1 push and dispatch, and Task 2 schedule line and `gh workflow view`, not performed** by instruction (no push, no workflow dispatch). The prohibition that the schedule must not reach main before a recorded rehearsal is satisfied by construction.
- **[Rule 2] Test tolerates an absent schedule.** The plan's test asserts exactly one cron; with the schedule deliberately not yet added that would fail, so the cron test is "zero or exactly one, and it must be 0 2 * * *". It becomes strict in effect once the schedule is added.
- **[Rule 1] Exit status.** The collect step exits with the collector's code if non-zero, otherwise with the `nowcast runs` code, so a failing run-log print cannot mask a green collect and a red collect is never swallowed.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-02-26 to T-02-28 mitigations (inputs through env only, secret in step-level env of two steps, read-only permissions, no tracing) are implemented and tested; T-02-25 (unrehearsed schedule) is mitigated by the schedule being absent until the steps above are done.

## Self-Check: PASSED

Commits e426d01 and cd3d3e1 exist on the branch; `.github/workflows/collect.yml` and `tests/scripts/test_collect_workflow.py` exist.
