# Operations runbook

How the record keeps running while nobody is at the keyboard, and what a person does when it does
not. This file is not hashed into the ledger. Later plans append the watchdog and go-live sections.

## Final-lock schedule

The official Q3 FY27 call for each company is its last valid lock made before the company's
earliest plausible reveal (quarter end plus the company's reveal offset, at 00:00 IST). To make
sure a lock exists even if the developer is away, each company is locked twice by two independent
workflow files:

- `.github/workflows/final-lock-a.yml` (trigger A)
- `.github/workflows/final-lock-b.yml` (trigger B)

Each file is a thin caller of `lock.yml`. It runs `predict` with `--kind final` for ONE company,
in live mode. Each trigger is safe to run alone. If both run, the second one sees the first and
appends a later record, and that later record becomes the official call (last valid lock).

Both triggers of every company fall at least 48 hours before that company's earliest plausible
reveal. A is about 72h43m ahead, B about 54h13m ahead. The pair are 18h30m apart, so they can never
be queued at the same time. The schedule contract test (`tests/scripts/test_final_lock_schedule.py`)
recomputes the earliest plausible reveals from `config/universe.toml` and the fiscal calendar on
every run, so a change to a reveal offset that breaks the margin fails CI.

| Company | Trigger | Fires (UTC) | Fires (IST) | Lead before earliest plausible reveal | Margin before the 48h deadline | Pair separation |
|---|---|---|---|---|---|---|
| DMART | A | Mon 28 Dec 2026 17:47 | Mon 28 Dec 23:17 | 72h43m | 24h43m | 18h30m |
| DMART | B | Tue 29 Dec 2026 12:17 | Tue 29 Dec 17:47 | 54h13m | 6h13m | 18h30m |
| TITAN | A | Tue 29 Dec 2026 17:47 | Tue 29 Dec 23:17 | 72h43m | 24h43m | 18h30m |
| TITAN | B | Wed 30 Dec 2026 12:17 | Wed 30 Dec 17:47 | 54h13m | 6h13m | 18h30m |
| ETERNAL | A | Sun 3 Jan 2027 17:47 | Sun 3 Jan 23:17 | 72h43m | 24h43m | 18h30m |
| ETERNAL | B | Mon 4 Jan 2027 12:17 | Mon 4 Jan 17:47 | 54h13m | 6h13m | 18h30m |

The earliest plausible reveals are DMART 31 Dec 2026 18:30 UTC, TITAN 1 Jan 2027 18:30 UTC and
ETERNAL 6 Jan 2027 18:30 UTC. The 48-hour deadlines are therefore:

| Company | Deadline for the last final lock (UTC) |
|---|---|
| DMART | 29 Dec 2026 18:30 |
| TITAN | 30 Dec 2026 18:30 |
| ETERNAL | 4 Jan 2027 18:30 |

Each cron fires on a fixed date. The plan job in each file maps the cron string to a company and to
the year it is meant for, so the same cron firing again in December 2027 is a clean skip, not a lock.

The scheduled path also needs the repository variable `LOCKS_ENABLED` set to `true` (it is set in
Plan 02-14). While it is unset, a scheduled run does nothing. `lock.yml` checks the switch a second
time, so the gate is double.

## The shared scheduler risk

Both triggers run on the same GitHub Actions scheduler. A GitHub-wide cron outage, or a disabled
workflow, defeats both of them at once. Two files protect against a mistake in one file, a failed
run, or a single dropped event. They do not protect against GitHub itself, and nothing here pretends
otherwise. No external scheduler is used.

GitHub may also start a scheduled run late, by 5 to 60 minutes or more. `locked_at` in the ledger is
always the real clock time of the lock, never the cron time. B keeps about 6 hours of margin before
its deadline for exactly this.

The daily watchdog (Plans 02-10 and 02-11) checks that every expected lock exists by its deadline and
raises an alert issue if one is missing. It is the early warning for a scheduler failure.

### Manual fallback

If a final lock is missing and its 48-hour deadline has not passed, dispatch it by hand:

```
gh workflow run final-lock-b.yml -f ticker=<TICKER> -f confirm_live=LIVE
```

The same works for `final-lock-a.yml`. These files have no mode option, so a manual dispatch is
always a live lock, and `lock.yml` refuses it unless `confirm_live` is exactly `LIVE`. Dispatch it
before the deadline of that company (table above). A dispatch after the deadline is still a valid
lock as long as it lands before the earliest plausible reveal (a lock at or after it is refused),
but it falls inside the 48-hour window the schedule exists to protect, so treat it as a last resort
and note it in the alert issue.

## Production callers

Both final-lock files hard-code live: the reusable-workflow call passes `mode: live` as a bare
literal, with no expression and no input, and neither file has a mode dispatch input. A rehearsal
never uses these files. The dry run and the scheduled-caller rehearsal use a separate temporary
scratch-only caller that writes only to the scratch schema and the scratch branch and is deleted
before go-live (Plan 02-14). A production caller is never switched to rehearsal.

The schedule contract test fails if either file has any other mode, a mode input, or a third
production caller (`final-lock-*.yml`) that breaks the same rule. The daily watchdog alerts if
either file is missing, disabled or not literally live (Plans 02-10 and 02-11).

The callers declare no concurrency of their own. The queue that keeps locks in order is declared
once in the repository, in `lock.yml`'s lock job. A caller and a callee that share a queue deadlock.

## No catch-up

A missed or failed lock is never caught up and never backfilled (D-04). The watchdog raises an alert
and the next scheduled lock proceeds normally. A late manual dispatch (above) is a new lock at the
real time it runs, never a lock dated in the past.
