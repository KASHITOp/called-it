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
reveal. A is 138h43m ahead, B 96h13m ahead. The pair are 42h30m apart, so they can never
be queued at the same time. The schedule contract test (`tests/scripts/test_final_lock_schedule.py`)
recomputes the earliest plausible reveals from `config/universe.toml` and the fiscal calendar on
every run, so a change to a reveal offset that breaks the margin fails CI.

| Company | Trigger | Fires (UTC) | Fires (IST) | Lead before earliest plausible reveal | Margin before the 48h deadline | Pair separation |
|---|---|---|---|---|---|---|
| DMART | A | Fri 25 Dec 2026 23:47 | Sat 26 Dec 05:17 | 138h43m | 90h43m | 42h30m |
| DMART | B | Sun 27 Dec 2026 18:17 | Sun 27 Dec 23:47 | 96h13m | 48h13m | 42h30m |
| TITAN | A | Sat 26 Dec 2026 23:47 | Sun 27 Dec 05:17 | 138h43m | 90h43m | 42h30m |
| TITAN | B | Mon 28 Dec 2026 18:17 | Mon 28 Dec 23:47 | 96h13m | 48h13m | 42h30m |
| ETERNAL | A | Thu 31 Dec 2026 23:47 | Fri 1 Jan 2027 05:17 | 138h43m | 90h43m | 42h30m |
| ETERNAL | B | Sat 2 Jan 2027 18:17 | Sat 2 Jan 23:47 | 96h13m | 48h13m | 42h30m |

The earliest plausible reveals are DMART 31 Dec 2026 18:30 UTC, TITAN 1 Jan 2027 18:30 UTC and
ETERNAL 6 Jan 2027 18:30 UTC. The 48-hour deadlines are therefore:

| Company | Deadline for the last final lock (UTC) |
|---|---|
| DMART | 29 Dec 2026 18:30 |
| TITAN | 30 Dec 2026 18:30 |
| ETERNAL | 4 Jan 2027 18:30 |

Each cron fires on a fixed date. The plan job in each file maps the cron string to a company and to
the instant it is meant to fire (`FIRE`), and proceeds only while the current UTC time is inside
`[FIRE, FIRE + 72h]`. A run GitHub starts late therefore still locks, even across New Year, and the
same cron firing again in December 2027 is a clean skip, not a lock. The hard stop is unchanged:
lock.yml's Guard refuses any lock at or after the earliest plausible reveal
(`past_earliest_plausible_reveal`).

Year-boundary fix (2026-12-16): until then the plan job compared the bare UTC year at run time
with the year in the case table. Trigger A for ETERNAL (cron 31 Dec 23:47 UTC) would have been a
green "clean skip" if GitHub had started it 13 minutes late or more, and every scheduled run on
this repository has started 11 to 20 hours late. The 72h window replaces that comparison in both
files; `tests/scripts/test_final_lock_schedule.py` runs the real plan script for every trigger at
+0, +13m, +20h, +36h, +71h and +72h (proceeds) and at +72h 1s, +73h and one year later (clean
skip), plus the 1 Jan 00:13 UTC start of ETERNAL's trigger A.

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

## The daily watchdog

`.github/workflows/watchdog.yml` is the heartbeat of the unattended record. It has two jobs.

- `upgrade` upgrades pending OpenTimestamps proofs and commits ONLY `ledger/proofs/<n>.ots`, as
  `github-actions[bot]`, through `scripts/git_push_retry.py`. It is the only job with write access
  to the repository, and it needs no database and no secret.
- `check` is read-only on the ledger. It verifies the public ledger with `scripts/verify_ledger.py`
  (with the rules-file drift gate), builds the proof status with `scripts/proof_status.py` (the
  explorer check of every proof and the commit time of each), lists the state of the five
  workflows, runs `nowcast watchdog` (which also does a real query of the Supabase database, so the
  free project never pauses), and then opens, updates or closes ONE GitHub issue.

Any alert makes the run red, and GitHub emails a red run. The issue is the durable record of what
is wrong; the red run is the nudge.

### Schedule: why 04:23 UTC

The watchdog runs once a day at `23 4 * * *` UTC (09:53 IST). That is two hours after the 02:00 UTC
collection, so the newest collector rows exist, and an hour and a half before the Tuesday 06:00 UTC
weekly lock, so the check never races that lock (a missed Tuesday lock is therefore seen on
Wednesday morning, not on Tuesday). It avoids the busy :00 and :30 marks.
`tests/scripts/test_watchdog_schedule_coupling.py` pins its timing against the real final-lock
schedule on every test run.

The daily schedule is switched on only after rehearsal dispatches proved the alert path (an
injected failure, a repeat, a clean run) and the upgrade job on the scratch ledger. Until the
`schedule:` block is in the file, the workflow runs only when dispatched.

### Detection latency

- A missed Tuesday weekly lock is seen at 04:23 UTC on Wednesday, about 22 hours after it was due.
  A weekly record counts if it was locked within 36 hours of Tuesday 06:00 UTC (`WEEKLY_WINDOW`,
  widened from 20h on 2026-12-16), so a lock that GitHub started late raises `weekly_missing` once
  and the next watchdog run closes the issue. That is what happened on 15-16 Dec: the lock landed
  19h42m late, the 00:35 watchdog opened issue #4, the 15:30 run closed it.
- A missed trigger A is seen at 04:23 UTC on the second day after it, about 28h36m after A was due
  (the alert window opens 112h before the reveal, 26h43m after A, so a run of A that GitHub started
  up to 26h43m late is never reported as missing) and about
  13h54m before that company's trigger B. The watchdog itself has started up to 20h12m late, so
  that alert can arrive after B. A person who reads the alert has time to dispatch B early
  or to fix the cause.
- Any one valid final lock satisfies the watchdog, so if A ran and B did not, nothing is alerted:
  A is then the official call. If BOTH fail, the run after B flags `final_missing_overdue` (for
  DMART that run is about 86 hours before the earliest plausible reveal, still before the 48-hour
  deadline; the run a day later reports `final_missing_overdue` only once the deadline has passed). The 48-hour margin is
  not gone yet at the first alert, and a manual lock is valid until the reveal (see the manual fallback above).
  This is why there are two triggers, and why the first alert must not wait for the second.
- A problem that begins just after 04:23 UTC waits almost a day. The watchdog is a daily check, not
  an on-call pager, and nothing here pretends otherwise.

### The alert codes

Every line the watchdog prints is `ALERT <code> <subject>: <message>`. Subjects contain only
letters, digits and `._- *`, so a public issue never carries a link, a path or a secret. What each
code means and what to do:

| Code | Meaning | What to do |
|---|---|---|
| `injected_failure` | A rehearsal asked for a deliberate failure | Nothing: dispatch a normal run and the issue closes |
| `input_unreadable` | A file the workflow handed to the watchdog (sources, proof status, workflow states) is missing or malformed | Read the log of that step and fix the cause |
| `ledger_unreadable` | The public ledger cannot be loaded, its hash chain does not verify, or it holds no record | Run `python3 scripts/verify_ledger.py ledger/ledger.jsonl` locally; never edit the ledger |
| `ledger_verifier_failed` | `scripts/verify_ledger.py` exited non-zero on the public ledger | Same; the run log has the verifier's own message |
| `verifier_not_run` | The verifier result did not reach the watchdog | Read the "Verify the public ledger" step |
| `db_unreachable` | The live database query failed (only the exception class is shown) | Check the Supabase project (paused or unreachable) and the `DATABASE_URL` secret |
| `db_behind_git` | The database head is older than the git ledger head | A person must compare both; never append by hand |
| `git_behind_db` | The database head is ahead of the git ledger for more than 3 hours: a witness push failed | Re-run `nowcast ledger export`, verify, and commit as the owner |
| `head_hash_mismatch` | The database and the git ledger disagree on the hash of the same seq | Stop and investigate; this is the most serious ledger alert |
| `weekly_missing` | No weekly lock record for a company on an expected Tuesday | A missed lock is never caught up (D-04); read the lock run and fix the cause before next Tuesday |
| `weekly_gap` | The weekly lock ran but wrote a gap record, not a prediction | Read the gap reason in the ledger and fix the source |
| `final_missing` | No final lock yet, inside 112 hours of the earliest plausible reveal and before the 48-hour deadline | Dispatch the final lock by hand (manual fallback above) unless trigger B is still ahead |
| `final_missing_overdue` | No final lock and the 48-hour deadline has passed | Dispatch it now; it is valid until the reveal, and note it in the issue |
| `locks_switch_off` | `LOCKS_ENABLED` is not true while locks were due | Set the variable, or accept that the due locks were missed |
| `weekly_from_unset` | The switch is on but `WEEKLY_LOCKS_FROM` is not set, so weekly locks are not checked | Set the variable |
| `collector_missing` | A collector subject has no run row at all | Dispatch `collect.yml` in live mode with `confirm_live=LIVE` and read its log |
| `collector_stale` | The newest run of a subject is older than 36 hours | Same; a lost day of forward data cannot be recovered |
| `collector_failed` | The latest run of a subject failed on two UTC days in a row (both error codes shown). One failed day is only the note `collector_failed_once` in the report, never an alert; the missing day stays a visible gap and is never backfilled | Read the collect run; the source may have changed or blocked |
| `proof_missing` | The head record has no timestamp proof 24 hours after it was locked | Run the manual stamp (below) |
| `proof_pending_overdue` | A proof has been pending more than 48 hours since its commit | Check the calendars; the upgrade job retries daily |
| `proof_commit_unknown` | A pending proof has no known commit time | Check that the proof is tracked in the repository |
| `proof_check_failed` | The two-explorer check of a completed proof failed | Treat as serious: compare the proof with the ledger line by hand |
| `workflow_not_active` | `collect.yml`, `lock.yml` or `watchdog.yml` is not active (disabled by GitHub after inactivity, or by hand) | `gh workflow enable <file>` |
| `lock_caller_missing` | A production final-lock caller (`final-lock-a.yml` or `final-lock-b.yml`) is missing from the checkout (D-19 guardrail 3) | Restore the file through a commit by the owner |
| `lock_caller_disabled` | A production final-lock caller is not active, or is not listed by GitHub | `gh workflow enable final-lock-a.yml` (or `final-lock-b.yml`) |
| `lock_caller_not_live` | A production final-lock caller no longer carries the literal `mode: live` for its `lock.yml` call (D-19 guardrail 3) | Restore the literal `mode: live` line through a commit by the owner. A production caller is never switched to rehearsal; a rehearsal uses a separate temporary caller |
| `rehearsal_caller_present` | A rehearsal or scratch caller of `lock.yml` exists on main while `LOCKS_ENABLED` is true (D-19 deletion backstop) | Remove that file with `git rm` in a commit by the owner. The rule is silent while the switch is off, so the rehearsal itself never trips it; Plan 02-14's go-live pre-flight proves the temporary callers are gone before the switch is set |

Notes (printed as `NOTE`, never failing the run): `not_evaluated` (a check could not run, with the
reason), `proof_pending` (a proof younger than 48 hours) and `proof_not_checked`.

Guard coverage: the lock-caller guard and the rehearsal-caller rule run in every mode and whatever
the switch says. The workflow-states step has no fallback, so if the workflow list cannot be read
the run goes red instead of treating a production caller as healthy, and
`tests/scripts/test_watchdog_lock_callers.py` pins all of this on the real files. A test also
checks that this table names every code the watchdog can emit.

### The issue lifecycle

- At most one open issue per kind. Live runs use the label `watchdog`; rehearsal runs use
  `watchdog` and `rehearsal`, and a run never sees the other kind, so a rehearsal can never update
  or close a live alert.
- The first red run creates the issue (title `watchdog: N alert(s)`), assigned to the repository
  owner. Its body is the report file the CLI wrote, never interpolated text, plus a hidden
  fingerprint marker.
- The fingerprint is a hash of the alert codes and subjects only. A persisting problem keeps its
  fingerprint, so it adds nothing; a new or resolved alert changes it and adds exactly one comment.
- The first clean run closes the issue with a short fixed comment.
- If the run goes red before the watchdog itself ran (for example the dependency sync fails), there
  is no report and so no issue: the red run and its email are the signal.

### The notification path

GitHub emails the user who last modified the cron lines for a failed scheduled run, and the issue
assignee for issue activity. The cron lines must therefore be committed by the owner account, and
the owner should keep Actions failure notifications on (Settings, Notifications, Actions). The
go-live checklist in Plan 02-14 confirms the emails arrive. No external pager and no extra secret
is used (D-06).

### Fixing a head without a proof

```
gh workflow run lock.yml -f action=stamp -f mode=live -f confirm_live=LIVE
```

The stamp step never overwrites an existing proof for a seq. The upgrade job then completes it on a
later day.

### Rehearsing the alert path (inject_failure)

On the scratch chain (the `rehearsal-ledger` branch and the `calledit_rehearsal` schema):

```
gh workflow run watchdog.yml --ref main -f mode=rehearsal                         # expect green
gh workflow run watchdog.yml --ref main -f mode=rehearsal -f inject_failure=true  # red, one issue
gh workflow run watchdog.yml --ref main -f mode=rehearsal -f inject_failure=true  # still one issue
gh workflow run watchdog.yml --ref main -f mode=rehearsal                         # green, issue closed
gh issue list --label rehearsal --state all
```

Rehearsal runs do not pass the switch or the first weekly date, so calendar expectations never
apply to scratch data; they still read the real production caller files and workflow states. A
rehearsal run made after 27 December also sees the final-lock expectations against the scratch
ledger.

### Two groups, so an upgrade never delays a lock

The proof upgrade has its own concurrency group, `ledger-proofs`; locks use `ledger`; the collector
uses `collect`; no group cancels a run in progress. A proof upgrade that shared the lock queue could
occupy a slot ahead of a pending final lock, which is the one thing that queue must never do.
`tests/scripts/test_concurrency_groups.py` pins the whole inventory. An upgrade commit and a lock
commit that push at the same moment are reconciled by `scripts/git_push_retry.py`: it rebases onto
the upstream branch and, when the only conflict is an `.ots` proof, keeps the upstream copy; any
other conflict, above all in `ledger.jsonl`, aborts and fails loudly.

## Every scheduled lock firing from go-live to the Q3 FY27 reveals

Times are the cron times. GitHub may start a scheduled run late (see the observed delays below);
`locked_at` is always the real time of the lock. Each row needs `LOCKS_ENABLED=true` to do
anything; while it is unset every row is a clean skip.

| Fires (UTC) | Fires (IST) | Workflow and company |
|---|---|---|
| Tue 15 Dec 2026 06:00 | Tue 15 Dec 11:30 | lock.yml weekly (cron `0 6 * * 2`), all three |
| Tue 22 Dec 2026 06:00 | Tue 22 Dec 11:30 | lock.yml weekly, all three |
| Fri 25 Dec 2026 23:47 | Sat 26 Dec 05:17 | final-lock-a DMART |
| Sat 26 Dec 2026 23:47 | Sun 27 Dec 05:17 | final-lock-a TITAN |
| Sun 27 Dec 2026 18:17 | Sun 27 Dec 23:47 | final-lock-b DMART |
| Mon 28 Dec 2026 18:17 | Mon 28 Dec 23:47 | final-lock-b TITAN |
| Tue 29 Dec 2026 06:00 | Tue 29 Dec 11:30 | lock.yml weekly, all three |
| Thu 31 Dec 2026 23:47 | Fri 1 Jan 2027 05:17 | final-lock-a ETERNAL |
| Sat 2 Jan 2027 18:17 | Sat 2 Jan 23:47 | final-lock-b ETERNAL |
| Tue 5 Jan 2027 06:00 | Tue 5 Jan 11:30 | lock.yml weekly: ETERNAL only; DMART and TITAN are past their earliest plausible reveal and reported SKIPPED (`--skip-expired`) |

The weekly cron fires every Tuesday after that too; once every company is past its reveal window a
weekly run locks nothing and exits 0. The final-lock crons are fixed-date and skip cleanly outside
their 72h window (so in any other year).

### Observed scheduler delays (recorded 2026-12-11, updated 2026-12-16)

| Workflow | Cron due (UTC) | Run created (UTC) | Delay | Run |
|---|---|---|---|---|
| lock.yml (schedule, skipped: switch off) | Tue 1 Dec 06:00 | Wed 2 Dec 00:38 | about 18h38m | 46780634540 |
| lock.yml (schedule, skipped: switch off) | Tue 8 Dec 06:00 | Tue 8 Dec 17:23 | about 11h23m | 48117639822 |
| watchdog.yml | 10 Dec 04:23 | 10 Dec 19:57 | about 15h34m | 48634190512 |
| lock.yml (schedule, first live weekly lock, seq 4-6) | Tue 15 Dec 06:00 | Wed 16 Dec 01:42 | about 19h42m | 49695071336 |
| collect.yml | 15 Dec 02:00 | 15 Dec 21:18 | about 19h18m | 49649846235 |
| watchdog.yml | 15 Dec 04:23 | 16 Dec 00:35 | about 20h12m (worst so far) | 49684852377 |

Trigger A of each company leads its 48-hour deadline by 90h43m and trigger B by 48h13m (moved on
branch `final-lock-margin`, 2026-12-13, from 24h43m and 6h13m). Even if each starts as late as the
worst delay observed here (20h12m), A keeps 70h31m and B 28h01m before the deadline, which
`tests/scripts/test_final_lock_schedule.py` pins at 24h or more. The first watchdog run inside each
company's `final_missing` window (04:23 UTC, 110h07m before the reveal) reports 62h07m before the
48h deadline on time and 41h55m before it at a 20h12m start; the same test pins that at 24h or
more. Inside the 72h window a run of B that GitHub started more than 48h13m late would lock after
the 48h deadline but still before the reveal, which the Guard allows; at that point a manual
dispatch should already have been made. The cost is an earlier final lock:
the official call is still the last valid lock, so a later weekly lock before the reveal (Tue
29 Dec 06:00 UTC for DMART and TITAN, Tue 5 Jan for ETERNAL) supersedes the final one, as it did
before. If the first A run has not started within 21 hours of its cron, dispatch the final lock
by hand (manual fallback above).
