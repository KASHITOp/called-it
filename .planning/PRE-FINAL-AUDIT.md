# Pre-final-lock audit

Run 2026-12-23 (UTC evening of 22 Dec) against `main` 59b487b. Read-only on the repository, GitHub
and the live ledger; every append below happened in a scratch SQLite store and scratch ledger
folders that are not in this repository.

> **Update, 23 December 2026, 01:10 UTC: F-1 and F-2 are fixed on `main`** (eed2b74 and 7939eba, owner
> authorized). The text below is the audit as it stood before the fixes. Rechecked on 7939eba:
> - 30 of 30 trigger replays PASS again; the table is unchanged.
> - F-1: on the replayed seq 0 to 19 chain, days with `proof_check_failed` between 23 Dec and 19 Jan went
>   from 19 to 0. Seq 17, 18 and 19 are now bound by 6 Jan 18:30 UTC. (Block times were simulated as
>   lock time plus 3 hours; the real proofs do not exist yet.)
> - F-2: two overlapping runs in scratch clones. Before: the second exits 1, nothing pushed. After: it
>   pushes at the first attempt and the published ledger verifies with both records.
> - Rehearsal dispatch 51215568719 (scratch schema and branch only): green, seq 8 to 10.
> - New, small: a lock records the commit that triggered it (`GITHUB_SHA`). With `ref: main`, a queued
>   run may use newer code than it records if someone pushes code in between. Do not push code to
>   `main` while a lock is queued or running.
> - Still true: do not press "Re-run jobs" on a lock run. It would push now, but it appends new records.

## Verdict

**All six final triggers PASS at every delay tested (30 of 30).** Nothing found stops a lock.
Two checks FAIL. Neither can lose, change or void a lock; both have a proposed fix below that is
**not applied**.

| # | Check | Result |
|---|---|---|
| 1 | Six final triggers x five delays (30 replays) | PASS |
| 2 | Every remaining scheduled lock in order, on one chain | PASS |
| 3 | Watchdog `final_missing` windows | PASS |
| 4 | Watchdog proof check on Eternal's final proofs | **FAIL (F-1)**: false alarm from about 1 Jan |
| 5 | Two lock runs that overlap both reach `main` | **FAIL (F-2)**: unlikely, recoverable |
| 6 | `site.yml` rebuilds after final-lock-a and final-lock-b | PASS |
| 7 | The site and the live-ledger tests accept the future ledgers | PASS |
| 8 | OpenTimestamps upgrade path for new proofs | PASS |
| 9 | Repository variables | PASS (one rule: do not change `LOCK_QUARTER` before 6 Jan 18:30 UTC) |
| 10 | Cron years and the year boundary | PASS |

## 1. Final triggers

How each replay worked: the real `plan` script from the workflow file ran under bash with only
"now" replaced; its outputs went through the real `with:` and `env:` expressions of `lock.yml`,
using the live variable values; the real Guard script ran; the real append script ran with `uv`
stubbed to capture the exact command. That command was then run for real, with the clock moved,
on a copy of the live chain (seq 0 to 9). The result was exported and checked with
`verify_ledger.py --check-rules-files`.

PASS means all of: the plan proceeds for the right company, Guard exits 0, exactly one `final`
prediction is appended, the old bytes are an untouched prefix, `locked_at` is the start time and
is before the earliest plausible reveal, the rules binding equals seq 0, the verifier passes, and
`official.py` picks the new record.

Exact commands: `nowcast predict --quarter Q3FY27 --kind final --ticker DMART` (or `TITAN`,
`ETERNAL`). Guard line, same for all but the ticker:
`resolved: event=schedule action=predict mode=live kind=final ticker=DMART quarter=Q3FY27`.
Rules binding is `rules_seq` / first 12 characters of `rules_hash`
(full hash `c480a9aa620de46995ac4833e26d4f64f48fa10078558cafe5a47d8f82633643`).

| Trigger | Company | Delay | Run starts | Gating window | Plan | Guard | Rules | Would append | Time left to earliest reveal | Result |
|---|---|---|---|---|---|---|---|---|---|---|
| A | DMART | 0 | 2026-12-25 23:47 UTC | 2026-12-25 23:47 UTC to 2026-12-28 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 21031.59 | 5 days, 18:43:00 | PASS |
| A | DMART | 13m | 2026-12-26 00:00 UTC | 2026-12-25 23:47 UTC to 2026-12-28 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 21031.59 | 5 days, 18:30:00 | PASS |
| A | DMART | 20h | 2026-12-26 19:47 UTC | 2026-12-25 23:47 UTC to 2026-12-28 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 21031.59 | 4 days, 22:43:00 | PASS |
| A | DMART | 36h | 2026-12-27 11:47 UTC | 2026-12-25 23:47 UTC to 2026-12-28 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 21031.59 | 4 days, 6:43:00 | PASS |
| A | DMART | 71h | 2026-12-28 22:47 UTC | 2026-12-25 23:47 UTC to 2026-12-28 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 21031.59 | 2 days, 19:43:00 | PASS |
| A | TITAN | 0 | 2026-12-26 23:47 UTC | 2026-12-26 23:47 UTC to 2026-12-29 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 35298.09 | 5 days, 18:43:00 | PASS |
| A | TITAN | 13m | 2026-12-27 00:00 UTC | 2026-12-26 23:47 UTC to 2026-12-29 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 35298.09 | 5 days, 18:30:00 | PASS |
| A | TITAN | 20h | 2026-12-27 19:47 UTC | 2026-12-26 23:47 UTC to 2026-12-29 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 35298.09 | 4 days, 22:43:00 | PASS |
| A | TITAN | 36h | 2026-12-28 11:47 UTC | 2026-12-26 23:47 UTC to 2026-12-29 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 35298.09 | 4 days, 6:43:00 | PASS |
| A | TITAN | 71h | 2026-12-29 22:47 UTC | 2026-12-26 23:47 UTC to 2026-12-29 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 35298.09 | 2 days, 19:43:00 | PASS |
| A | ETERNAL | 0 | 2026-12-31 23:47 UTC | 2026-12-31 23:47 UTC to 2027-01-03 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 28978.03 | 5 days, 18:43:00 | PASS |
| A | ETERNAL | 13m | 2027-01-01 00:00 UTC | 2026-12-31 23:47 UTC to 2027-01-03 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 28978.03 | 5 days, 18:30:00 | PASS |
| A | ETERNAL | 20h | 2027-01-01 19:47 UTC | 2026-12-31 23:47 UTC to 2027-01-03 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 28978.03 | 4 days, 22:43:00 | PASS |
| A | ETERNAL | 36h | 2027-01-02 11:47 UTC | 2026-12-31 23:47 UTC to 2027-01-03 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 28978.03 | 4 days, 6:43:00 | PASS |
| A | ETERNAL | 71h | 2027-01-03 22:47 UTC | 2026-12-31 23:47 UTC to 2027-01-03 23:47 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 28978.03 | 2 days, 19:43:00 | PASS |
| B | DMART | 0 | 2026-12-27 18:17 UTC | 2026-12-27 18:17 UTC to 2026-12-30 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 21031.59 | 4 days, 0:13:00 | PASS |
| B | DMART | 13m | 2026-12-27 18:30 UTC | 2026-12-27 18:17 UTC to 2026-12-30 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 21031.59 | 4 days, 0:00:00 | PASS |
| B | DMART | 20h | 2026-12-28 14:17 UTC | 2026-12-27 18:17 UTC to 2026-12-30 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 21031.59 | 3 days, 4:13:00 | PASS |
| B | DMART | 36h | 2026-12-29 06:17 UTC | 2026-12-27 18:17 UTC to 2026-12-30 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 21031.59 | 2 days, 12:13:00 | PASS |
| B | DMART | 71h | 2026-12-30 17:17 UTC | 2026-12-27 18:17 UTC to 2026-12-30 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 21031.59 | 1 day, 1:13:00 | PASS |
| B | TITAN | 0 | 2026-12-28 18:17 UTC | 2026-12-28 18:17 UTC to 2026-12-31 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 35298.09 | 4 days, 0:13:00 | PASS |
| B | TITAN | 13m | 2026-12-28 18:30 UTC | 2026-12-28 18:17 UTC to 2026-12-31 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 35298.09 | 4 days, 0:00:00 | PASS |
| B | TITAN | 20h | 2026-12-29 14:17 UTC | 2026-12-28 18:17 UTC to 2026-12-31 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 35298.09 | 3 days, 4:13:00 | PASS |
| B | TITAN | 36h | 2026-12-30 06:17 UTC | 2026-12-28 18:17 UTC to 2026-12-31 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 35298.09 | 2 days, 12:13:00 | PASS |
| B | TITAN | 71h | 2026-12-31 17:17 UTC | 2026-12-28 18:17 UTC to 2026-12-31 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 35298.09 | 1 day, 1:13:00 | PASS |
| B | ETERNAL | 0 | 2027-01-02 18:17 UTC | 2027-01-02 18:17 UTC to 2027-01-05 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 28978.03 | 4 days, 0:13:00 | PASS |
| B | ETERNAL | 13m | 2027-01-02 18:30 UTC | 2027-01-02 18:17 UTC to 2027-01-05 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 28978.03 | 4 days, 0:00:00 | PASS |
| B | ETERNAL | 20h | 2027-01-03 14:17 UTC | 2027-01-02 18:17 UTC to 2027-01-05 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 28978.03 | 3 days, 4:13:00 | PASS |
| B | ETERNAL | 36h | 2027-01-04 06:17 UTC | 2027-01-02 18:17 UTC to 2027-01-05 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 28978.03 | 2 days, 12:13:00 | PASS |
| B | ETERNAL | 71h | 2027-01-05 17:17 UTC | 2027-01-02 18:17 UTC to 2027-01-05 18:17 UTC | proceed=true | exit 0 | 0/c480a9aa620d | seq 10, 28978.03 | 1 day, 1:13:00 | PASS |

Values equal seq 7 to 9 because the inputs have not changed. Outside the 72h window the plan is a
clean skip; `tests/scripts/test_final_lock_schedule.py` covers -1 second, +73h and +1 year.

Limits: the replay uses SQLite, not the live Supabase database (the 22 Dec lock used the same code
on Supabase and worked), and it cannot prove that GitHub will start a scheduled run at all. GitHub
documents that scheduled runs can be delayed or dropped. That is why there are two triggers per
company, plus the weekly lock.

## 2. Everything still scheduled, in order, on one chain

| Fires | Workflow | For | Appends | Exit |
|---|---|---|---|---|
| 2026-12-25 23:47 UTC | final-lock-a.yml | DMART | seq 10 DMART final | exit 0, verify 0 |
| 2026-12-26 23:47 UTC | final-lock-a.yml | TITAN | seq 11 TITAN final | exit 0, verify 0 |
| 2026-12-27 18:17 UTC | final-lock-b.yml | DMART | seq 12 DMART final | exit 0, verify 0 |
| 2026-12-28 18:17 UTC | final-lock-b.yml | TITAN | seq 13 TITAN final | exit 0, verify 0 |
| 2026-12-29 06:00 UTC | lock.yml | weekly | seq 14 DMART weekly, seq 15 ETERNAL weekly, seq 16 TITAN weekly | exit 0, verify 0 |
| 2026-12-31 23:47 UTC | final-lock-a.yml | ETERNAL | seq 17 ETERNAL final | exit 0, verify 0 |
| 2027-01-02 18:17 UTC | final-lock-b.yml | ETERNAL | seq 18 ETERNAL final | exit 0, verify 0 |
| 2027-01-05 06:00 UTC | lock.yml | weekly | seq 19 ETERNAL weekly | exit 0, verify 0 |
| 2027-01-12 06:00 UTC | lock.yml | weekly | nothing (every company past its deadline, clean exit) | exit 0, verify 0 |
| 2027-01-19 06:00 UTC | lock.yml | weekly | nothing (every company past its deadline, clean exit) | exit 0, verify 0 |
| 2027-01-26 06:00 UTC | lock.yml | weekly | nothing (every company past its deadline, clean exit) | exit 0, verify 0 |

**The official call will probably be a weekly record, not a final one.** The rule is "the last
valid lock before the reveal". With no delays that is seq 14 for DMART and seq 16 for TITAN (weekly,
29 Dec) and seq 19 for ETERNAL (weekly, 5 Jan). This is what PREREGISTRATION.md section 8 says, and
the values are the same, but the record labelled `final` is not special when picking the call.

## 3. Watchdog windows

| Company | `final_missing` from | `final_missing_overdue` from | Stops |
|---|---|---|---|
| DMART | 27 Dec 02:30 UTC | 29 Dec 18:30 UTC | 7 Jan 18:30 UTC |
| TITAN | 28 Dec 02:30 UTC | 30 Dec 18:30 UTC | 8 Jan 18:30 UTC |
| ETERNAL | 2 Jan 02:30 UTC | 4 Jan 18:30 UTC | 13 Jan 18:30 UTC |

Simulated twice a day (04:23 and 12:23 UTC) from 24 Dec to 14 Jan:
- all locks land: no lock alert on any day;
- no final lock at all: `final_missing` on the first run inside each window, then overdue;
- only the B triggers land: one alert day per company, which clears by itself;
- the weekly locks are missing: `weekly_missing` from the first run after 09:00 UTC that Tuesday.

A lock that is merely late looks missing until it lands. That is what issue #5 is.

## 4. F-1 (FAIL): Eternal's proofs will fail the watchdog's proof check

`scripts/proof_status.py` checks every proof against one date: the earliest plausible reveal in the
whole ledger, 2026-12-31 18:30 UTC (DMART's). Eternal's final locks are made after that date, on
31 Dec 23:47, 2 Jan and 5 Jan, and are valid until 6 Jan 18:30 UTC. Their Bitcoin blocks can never be
earlier than 31 Dec 18:30, so the check returns "failed" as soon as each proof completes.

- Seen in scratch: `ots_explorer_check.py` on 6.ots exits 0 with the current limit and 1 with a
  limit earlier than its block. For seq 17, 18 and 19 the lock time itself is after the limit.
- Effect: `proof_check_failed`, a red watchdog run and an open issue every day from about 1 or 2 Jan,
  with no end. The locks, the proofs, the ledger and the site are not affected. The danger is that a
  real alarm gets lost in a permanently red one.
- Until it is fixed: treat `proof_check_failed` for an **Eternal** proof (seq made after
  31 Dec 18:30 UTC) as this bug. For any other seq, treat it as real.
- Proposed fix, NOT applied: in `proof_status()`, give each proof the earliest reveal among the
  predictions it newly covers (records after the previous proof, up to its own seq), and keep the
  ledger-wide minimum only when it covers no prediction. In scratch this gives 6 Jan 18:30 UTC for
  seq 17 to 19 and stays at or before each company's own limit for the rest. One test pins the old behaviour on
  purpose and must change with it:
  `tests/scripts/test_proof_status.py::test_the_before_bound_is_the_ledger_wide_minimum_for_every_proof_including_rules`.

## 5. F-2 (FAIL): two overlapping lock runs cannot both push

`lock.yml` checks out the commit that was newest when the run was **created**. If a second lock run
is created before the first has pushed, it waits its turn but still works from the old ledger file.
Its record is appended to the database correctly, but its push conflicts on `ledger.jsonl`, and
`git_push_retry.py` refuses to guess (by design). Reproduced with two scratch clones: exit 1,
"rebase conflict outside ledger/proofs: aborted, nothing pushed".

- How likely: the planned times are at least 5h43m apart and a run takes about a minute, so this
  needs GitHub to release two delayed runs within about a minute of each other. Delays of 7h to 20h
  have been seen here, so it is unlikely but possible.
- Effect: a red run, and `git_behind_db` from the watchdog after 3 hours. The record is safe in the
  database. The next successful lock exports the whole ledger and publishes it.
- **Do not press "Re-run jobs"** on such a run. A re-run uses the same old commit, so it conflicts
  again, and it appends one more record each time.
- Proposed fix, NOT applied (it edits a workflow on `main`): add `ref: main` to the `actions/checkout`
  step of `lock.yml`, as `site.yml` already does. The checkout happens after the queue, so the second
  run would then see the first run's push.

## 6 to 8. Site, tests and proofs

- `site.yml` listens for completed runs of `lock`, `final-lock-a`, `final-lock-b` and `watchdog` on
  `main`. Those names match the workflow files, and it checks out `ref: main`. Observed on 22 Dec:
  lock 51065276899, then site 51065455223, green. The final-lock files have never run live, so their
  link is confirmed by name only.
- The 15 live-ledger tests pass on the replayed ledger with one new lock (head seq 10) and with all
  ten (head seq 19), so a new lock cannot turn the site build red.
- One unrelated red run: site 51093117622 (22 Dec 15:15 UTC) failed because Chrome did not start on
  the runner within 20 seconds. The paper stayed online from the 13:08 build.
- Proofs: `lock.yml` stamps the head at two or more calendars; the daily watchdog `upgrade` job
  completes it and commits only `ledger/proofs/<n>.ots`, in its own queue. Seen working on 6.ots:
  stamped 16 Dec 01:43 UTC, upgraded 16 Dec 15:30 UTC. 9.ots is pending; it becomes an alert only
  after 48 hours (24 Dec 13:08 UTC).

## 9 and 10. Configuration

- `LOCKS_ENABLED=true`, `LOCK_QUARTER=Q3FY27`, `WEEKLY_LOCKS_FROM=2026-12-15`. All seven workflows
  are active.
- **Leave `LOCK_QUARTER` alone until Eternal's last lock, 6 Jan 18:30 UTC.** The final locks read it.
  Changing it to Q4FY27 earlier would make Eternal's final lock a Q4 lock.
- After 6 Jan the weekly lock appends nothing and exits 0 until `LOCK_QUARTER` moves on.
- Each final trigger names its full date, so the same cron in December 2027 or January 2028 is a clean
  skip. Eternal's trigger A, due 31 Dec 23:47 UTC, locks correctly when it starts on 1, 2 or 3 January.
