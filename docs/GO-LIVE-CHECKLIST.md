# Go-live checklist: switching on the unattended locks

For the owner only. Nothing here was run by the 2026-12-11 automation: `LOCKS_ENABLED` is unset
and stays unset until you run step 3 yourself. Read `.planning/phases/02-the-record-runs-itself/02-14-EVIDENCE.md`
first; it lists what has been proven and what has not.

## 1. Before you set anything

Run these on a clean checkout of `main`, from the repository root.

1. The ledger is intact and still bound to the committed rules files:

   ```powershell
   python scripts/verify_ledger.py ledger/ledger.jsonl --check-rules-files PREREGISTRATION.md config/universe.toml
   ```

   Expect `result: PASS (4 records, head seq=3 hash=5ce23711442c7b7f77c67919d50aea4c30cca77e4fa7c7786aad274332ef7ed2)`
   (more records if a lock ran since).

2. No rehearsal or scratch caller of `lock.yml` is on `main` (the D-19 go-live gate). The test
   only runs with the switch set in its environment:

   ```powershell
   $env:LOCKS_ENABLED = "true"; uv run pytest tests/scripts/test_watchdog_lock_callers.py -q -k rehearsal_caller_absent; Remove-Item Env:LOCKS_ENABLED
   ```

   Expect `1 passed` (not `skipped`). Also list the remote workflows and check that only
   `ci-postgres`, `collect`, `final-lock-a`, `final-lock-b`, `lock` and `watchdog` exist:

   ```powershell
   gh workflow list --all
   ```

3. Actions failure notifications are on for your account
   (github.com/settings/notifications, Actions). The watchdog and failed scheduled runs only reach
   you by email.

4. Decide on the scheduler-delay risk (`docs/OPERATIONS.md`, "Observed scheduler delays"):
   scheduled runs on this repository have started 11 to 19 hours late (worst 18h38m). On `main`,
   trigger B keeps only 6h13m before each 48-hour deadline. Branch `final-lock-margin` (CI green,
   not merged) moves A to 138h43m and B to 96h13m before each reveal, so each keeps more than 24h
   even at the worst delay, and widens the watchdog's final alert to 112h. Details:
   02-14-EVIDENCE.md section 6.5. Choose one:
   - merge it before Fri 25 Dec 2026 23:47 UTC (its first trigger, DMART A):

     ```powershell
     git switch main; git merge --ff-only origin/final-lock-margin
     ```

     (`--ff-only` fails if `main` moved on; then rebase the branch first.) Push, wait for CI green,
     and watch the first A run.
   - or keep `main`'s crons and watch the Mon 28 Dec 17:47 UTC A run; if it has not started within
     a few hours, dispatch the final lock by hand.

   The schedule-to-`workflow_call` path itself is confirmed on GitHub (A4, evidence 6.1), and the
   storm and the lock-plus-upgrade pair passed (6.2, 6.3).

## 2. Set the three repository variables (in this order, LOCKS_ENABLED last)

The first weekly lock is Tuesday 15 Dec 2026 06:00 UTC (11:30 IST). Set these before that time.

```powershell
gh variable set LOCK_QUARTER --body Q3FY27
```

```powershell
gh variable set WEEKLY_LOCKS_FROM --body 2026-12-15
```

If you set them after Tue 15 Dec 06:00 UTC, use `2026-12-22` for `WEEKLY_LOCKS_FROM` instead.

```powershell
gh variable set LOCKS_ENABLED --body true
```

Check:

```powershell
gh variable list
```

The value must be exactly `true` (lower case); anything else keeps the scheduled locks off.

## 3. After the first weekly run (Tue 15 Dec 2026, cron 06:00 UTC)

GitHub may start it hours late. Then:

```powershell
gh run list --workflow lock.yml --event schedule --limit 3
```

1. The newest run's conclusion is `success`, not `skipped`. Its log has the line
   `resolved: event=schedule action=predict mode=live kind=weekly ticker= quarter=Q3FY27`.
2. `main` has a bot commit `ledger: predict live head seq 6 (run <id>)` and a stamp commit.
   Pull it and verify:

   ```powershell
   git pull --ff-only
   ```

   ```powershell
   python scripts/verify_ledger.py ledger/ledger.jsonl --check-rules-files PREREGISTRATION.md config/universe.toml
   ```

   Expect PASS with head seq 6: seq 4, 5 and 6 are DMART, ETERNAL and TITAN, each with
   `lock_kind` `weekly`, `rules_seq` `0` and `rules_hash`
   `c480a9aa620de46995ac4833e26d4f64f48fa10078558cafe5a47d8f82633643`.
3. `ledger/proofs/6.ots` exists, and seq 0 to 3 are byte-identical to before (the verifier's
   chain check covers this).
4. The next daily watchdog run (cron 04:23 UTC Wednesday) is green and no `watchdog` issue is open.

If the run is red with exit 3, a company got a gap or was refused: read the gap reason in the
ledger. Records that were appended stay; nothing is retried or backfilled (D-04).

## 4. Kill switch and rollback

Pause every unattended lock (weekly and both final-lock files) at once:

```powershell
gh variable set LOCKS_ENABLED --body false
```

Deleting the variable has the same effect:

```powershell
gh variable delete LOCKS_ENABLED
```

What this does and does not do:

- Scheduled `lock.yml`, `final-lock-a.yml` and `final-lock-b.yml` runs are skipped from the next
  firing on. A run already in progress finishes.
- Records already in the ledger stay. The ledger is append-only and is never rolled back; a lock
  you think is wrong stays in the record, and a later lock (the last valid lock is the official
  call) is the only correction.
- Manual dispatches still work with `confirm_live=LIVE` (the manual fallback in
  `docs/OPERATIONS.md`).
- The watchdog raises `locks_switch_off` if locks were due while the switch was off. That is
  expected during a pause.

To resume, set `LOCKS_ENABLED` to `true` again. Missed locks are not caught up.

A stronger stop, if a workflow itself misbehaves:

```powershell
gh workflow disable lock.yml
```

The watchdog then raises `workflow_not_active` daily until you run `gh workflow enable lock.yml`.
