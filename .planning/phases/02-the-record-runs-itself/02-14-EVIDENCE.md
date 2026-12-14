# 02-14 Evidence: go-live preparation (awaiting human sign-off)

Collected 2026-12-11. Status: **awaiting human sign-off** (rehearsal items closed 2026-12-13, section 6). `LOCKS_ENABLED` is unset, no
dispatch of any workflow was made in this collection, and `ledger/` is unchanged.

Every GitHub fact below was read with `gh` (read-only) on 2026-12-11; every local fact is a test
run on that day. Run ids link to `https://github.com/KASHITOp/called-it/actions/runs/<id>`.

## 1. The scheduled weekly path (direct schedule event of lock.yml)

### (a) Switch unset: the job is skipped and writes nothing (proven on GitHub)

| Run | Event | Created (UTC) | Job conclusion |
|---|---|---|---|
| 46780634540 | schedule (cron for Tue 1 Dec 06:00) | 2026-12-02T00:38:44Z | skipped |
| 48117639822 | schedule (cron for Tue 8 Dec 06:00) | 2026-12-08T17:23:13Z | skipped |

No ledger commit followed either run (`git log` on `ledger/` shows the last change is
`b8815cb ledger: upgrade proofs live (run 45819685139)` on 2026-11-26 12:26 UTC). The live ledger verifies:
`result: PASS (4 records, head seq=3 hash=5ce23711442c7b7f77c67919d50aea4c30cca77e4fa7c7786aad274332ef7ed2)`.

Offline, `tests/scripts/test_weekly_schedule_path.py` (9 passed) also proves: the only cron is
`0 6 * * 2`; the job is in group `ledger` with `cancel-in-progress: false` and `queue: max`; the
job-level `if` rejects the schedule with the switch unset, empty, `false`, `1` or `yes`; and if
admitted anyway the Guard exits 1 with `a scheduled live lock requires LOCKS_ENABLED == true`.

### (b) Switch on: what the job would do (proven offline, scratch only)

`tests/scripts/test_weekly_schedule_path.py`: with `LOCKS_ENABLED=true` the inputs resolve to
`action=predict mode=live kind=weekly quarter=Q3FY27 ticker=` (empty), the Guard passes with
`resolved: event=schedule action=predict mode=live kind=weekly ticker= quarter=Q3FY27`, and the
record step's own argument lines, run in bash, build exactly
`nowcast predict --quarter Q3FY27 --kind weekly --skip-expired`.

`tests/ledger/test_weekly_rehearsal.py` (6 passed on SQLite; the Postgres variant runs in CI):
the committed live chain (seq 0-3) is replayed byte for byte into a scratch store, the real seed
is loaded with `--require-verified`, and that exact command runs at Tue 15 Dec 2026 06:00 UTC:

- three predictions appended at seq 4, 5, 6: DMART, ETERNAL, TITAN, fiscal quarter Q3FY27,
  `lock_kind` weekly, `rules_seq` 0, `rules_hash`
  `c480a9aa620de46995ac4833e26d4f64f48fa10078558cafe5a47d8f82633643` (the live seq 0 line hash),
  `locked_at` = `data_cutoff` = 2026-12-15T06:00:00Z, before each earliest plausible reveal;
- exported to a pytest temp ledger directory with a snapshot file per prediction;
  `scripts/verify_ledger.py --check-rules-files PREREGISTRATION.md config/universe.toml` exits 0;
- the OpenTimestamps stamp input is formed exactly as lock.yml forms it (`nowcast ledger head
  --write-bytes`) and its SHA-256 equals the head hash; it is NOT submitted to any calendar;
- the repository `ledger/` tree digest is identical before and after.

Guard refusals on the same replayed chain (all in that file, all passing):

| Refusal | Setup | Exit | Appended |
|---|---|---|---|
| `quarter_not_started` | Q4FY27 at 15 Dec 2026 | 4 | nothing |
| `past_earliest_plausible_reveal` | Q3FY27 at 7 Jan 2027 | 4 | nothing |
| `reveal_event_known` | a DMART Q3FY27 event 1h before the lock | 3 | ETERNAL, TITAN only |
| `lock_before_rules` | 1h before the rules record (2026-11-24T22:32:26Z) | 4 | nothing |

## 2. Earlier rehearsal runs on GitHub (scratch schema and rehearsal-ledger branch)

| Run | Started (UTC) | Resolved line | Result |
|---|---|---|---|
| 46494000942 | 2026-11-30T19:19:50Z | `event=workflow_dispatch action=rules mode=rehearsal kind=dispatch` | success; rehearsal head seq 0 `42e3f1de...` PASS |
| 46494152982 | 2026-11-30T19:20:38Z | `event=workflow_dispatch action=predict mode=rehearsal kind=weekly` | success; DMART seq 1, ETERNAL seq 2, TITAN seq 3 locked on the scratch chain |
| 46496675618 | 2026-11-30T19:34:23Z | `event=workflow_dispatch action=upgrade mode=rehearsal kind=dispatch` | success |

## 3. Watchdog alert path (rehearsal, 2026-11-30)

| Run | Created (UTC) | Conclusion |
|---|---|---|
| 46495914615 | 19:30:15 | success |
| 46496103877 | 19:31:13 | failure (inject_failure) |
| 46496315037 | 19:32:21 | failure (repeat) |
| 46496494559 | 19:33:21 | success |
| 46496683460 | 19:34:22 | success |

Issue #1 `watchdog (rehearsal): 1 alert(s)`, labels `watchdog` and `rehearsal`, created
2026-11-30T19:31:52Z, closed 2026-11-30T19:33:52Z with "The watchdog's latest run found no
alerts. Closing this issue." Exactly one issue exists for the two red runs. Daily scheduled
watchdog runs from 3 Dec to 10 Dec 2026 were all `success`.

**Email receipt (R7): CLOSED.** On 2026-12-14 the owner confirmed in chat that the GitHub failure
email from the 30 Nov watchdog rehearsal (issue #1) arrived. This is a human confirmation and is
not visible to `gh`.

## 4. Final-lock schedule

Re-checked: the six fixed-date crons in `final-lock-a.yml` and `final-lock-b.yml` map to the UTC
and IST times in `docs/OPERATIONS.md`, and the full list of firings from go-live to the reveals is
now in the section "Every scheduled lock firing from go-live to the Q3 FY27 reveals". The
production callers were not dispatched (`gh run list` shows no run of either).

## 5. Items open on 2026-12-11, closed on 2026-12-12/13 (see section 6)

- Queue storm and lock plus upgrade pair (must-haves 2 and 3): done, section 6.2 and 6.3.
- Schedule-to-`workflow_call` path (assumption A4): **CONFIRMED**, section 6.1.
- Scheduler-delay margin: proposal on branch `final-lock-margin`, section 6.5 (not merged).
- R7 (owner's confirmation that the failure email arrived): closed 2026-12-14, see section 3.

## 6. Rehearsal on GitHub, 2026-12-12 and 13 (authorized by the owner, rehearsal mode only)

Run ids link to `https://github.com/KASHITOp/called-it/actions/runs/<id>`. Every run below wrote
only to schema `calledit_rehearsal` and branch `rehearsal-ledger`. The live ledger was never
touched: `ledger/ledger.jsonl` SHA-256 `f226643c3fc1ea95305d8c091ee324d08c55fe906195da128a026ed98d150893`
and tree `dde5b0f0` before and after, verifier PASS at seq 3 (head `5ce23711...ef7ed2`).
`LOCKS_ENABLED` and every other repository variable stayed unset.

Setup. The scratch chain had been discarded after the November rehearsal (branch 404, schema
empty), so with the owner's approval one rehearsal rules record was appended first: run
49031470923, `resolved: event=workflow_dispatch action=rules mode=rehearsal kind=dispatch`,
rehearsal seq 0 `40889ee5...1a63`, PASS. No live rules record was made.

Temporary callers, both pushed in b8b93db (2026-12-12 22:07:29 UTC) and removed in fbd2251
(2026-12-13 19:24 UTC). Every `with:` input is a literal (mode `rehearsal`, quarter `Q3FY27`,
empty confirm_live), workflow permissions `contents: read`, no concurrency key, secret passed by
name. CI on b8b93db: run 49032388763, all four jobs success.

- `rehearsal-zz-a4-probe.yml`: cron `7,22,37,52 * * * *`, predict, kind weekly, empty ticker.
  (Named with `rehearsal-` rather than the planned `zz-a4-probe.yml`: with that name the always-on
  test `test_rehearsal_caller_rule_over_the_real_tree_flags_exactly_the_scratch_names` fails,
  because the watchdog flags any caller of lock.yml by content while the test expects only
  rehearsal/scratch names; the rehearsal name also puts the file under the scratch-only shape
  test.)
- `rehearsal-storm-caller.yml`: workflow_dispatch only, predict, kind final, ticker choice.
  (Not `rehearsal-dispatch-caller.yml`: a test adds that exact name in memory and collides with a
  real file of the same name.)

### 6.1 A4: schedule -> workflow_call (R9): CONFIRMED

| Item | Value |
|---|---|
| Run | 49094180424, event `schedule`, head b8b93db, conclusion success |
| First eligible slot after the push | 2026-12-12 22:22 UTC |
| Run created | 2026-12-13 09:43:00 UTC (11h21m after the first eligible slot; 6m after the 09:37 slot it ran in) |
| Runs fired in the 21h the file was on main | 1 of about 84 slots |
| Lock job | `lock / predict (rehearsal)` success, 09:43:02 -> 09:43:47 |
| Resolved line | `resolved: event=schedule action=predict mode=rehearsal kind=weekly ticker= quarter=Q3FY27` |
| Verify before / after | PASS 5 records head seq 4 / PASS 8 records head seq 7 |
| Records | DMART seq 5, ETERNAL seq 6, TITAN seq 7, all `weekly`, `locked_at` 2026-12-13T09:43:21Z; stamp committed for seq 7 |

The callee saw the caller's schedule event (`event=schedule`), its job-level `if` admitted the run
through the explicit `mode: rehearsal` input with `LOCKS_ENABLED` unset, and the explicit input won
over the schedule default (`live`). Kind was `weekly`, the same as the schedule default, so only
the mode proves precedence for kind; quarter and ticker are covered offline
(`tests/scripts/test_lock_input_resolution.py`). What this does NOT prove: the production callers'
own plan job, case table and crons on GitHub (their first run is the first final-lock firing),
and lock.yml's direct schedule trigger (first real weekly lock).

### 6.2 Queue storm (R2): three dispatches back to back, all serialised

Dispatched 22:07:51, 22:07:55, 22:07:57 UTC.

| Run | Ticker | Lock job start -> end (UTC) | Conclusion | Record |
|---|---|---|---|---|
| 49032422328 | DMART | 22:07:53 -> 22:08:33 | success | seq 1 |
| 49032428197 | DMART | 22:08:35 -> 22:09:14 | success | seq 2 |
| 49032432634 | TITAN | 22:09:17 -> 22:09:54 | success | seq 3 |

No cancelled or skipped run. Each job started after the previous one ended (group `ledger`,
`queue: max`), so the two pending runs were kept, not replaced. Each run's verify-before saw the
previous head (seq 0, 1, 2), so no fork and no duplicate seq.

### 6.3 Lock plus upgrade pair (R3)

| Run | Job | Start -> end (UTC) | Conclusion |
|---|---|---|---|
| 49032737079 (storm caller, TITAN) | lock / predict (rehearsal), group `ledger` | 22:11:00 -> 22:11:32 | success, seq 4 |
| 49032743390 (watchdog, mode rehearsal) | upgrade proofs (rehearsal), group `ledger-proofs` | 22:11:04 -> 22:11:24 | success |

The upgrade ran inside the lock's window (separate group), neither blocked nor cancelled the lock,
and the chain verified PASS at seq 4 afterwards. The same watchdog run's `check` job was red with
16 `collector_missing` alerts: the freshly recreated rehearsal schema had no collector runs at all.
That opened rehearsal issue #3. One rehearsal collect (49033327211, success) and a clean rehearsal
watchdog (49033756513, both jobs success, verifier PASS 5 records) closed it automatically
(2026-12-12 22:21:36 UTC). The red `check` is an artefact of the empty scratch schema, not of the
pair.

Independent check of the whole scratch chain (`rehearsal-ledger` at 910c013):
`scripts/verify_ledger.py --check-rules-files ...` -> `result: PASS (8 records, head seq=7 hash=b4b490eb...89f8)`;
seq 0 rules, 1-4 final (storm and pair), 5-7 weekly (A4 probe); one predict and one stamp commit
per run.

### 6.4 Temporary callers removed; go-live gate

- fbd2251 removes both files. `git ls-files ".github/workflows/*rehearsal*" ".github/workflows/*scratch*"`
  prints nothing; the remote listing is `ci-postgres, collect, final-lock-a, final-lock-b, lock, watchdog`
  (plus `.gitkeep`).
- `$env:LOCKS_ENABLED="true"; uv run pytest tests/scripts/test_watchdog_lock_callers.py -q -k rehearsal_caller_absent; Remove-Item Env:LOCKS_ENABLED`
  -> `1 passed, 40 deselected` (not skipped). `LOCKS_ENABLED` empty afterwards.
- `gh workflow list --all` -> exactly ci-postgres, collect, final-lock-a, final-lock-b, lock,
  watchdog, all active. GitHub does not list the deleted workflows, so nothing was left to disable.
- `gh run list --workflow final-lock-a.yml` / `final-lock-b.yml`: no runs (R10 unchanged).

### 6.5 Final-lock margin (proposal on branch `final-lock-margin`, NOT merged)

PREREGISTRATION.md does not preregister fire times: section 8 fixes the earliest plausible reveal
(DMART N=1, TITAN N=2, ETERNAL N=7, 00:00 IST) as the hard deadline and the refusals. The 48-hour
deadline and the crons are operational (CONTEXT D-05, docs/OPERATIONS.md). So the change is a
normal commit, on its own branch.

Worst observed delay: 18h38m (46780634540). New data from this rehearsal, none larger: probe
11h21m from its first eligible slot; collect 13 Dec 13h39m (49129078408); watchdog 13 Dec 14h56m
(49152451558).

| Company | Trigger | Fires (UTC) | Fires (IST) | Lead before reveal | Before 48h deadline | Spare after 18h38m delay |
|---|---|---|---|---|---|---|
| DMART | A | Fri 25 Dec 2026 23:47 | Sat 26 Dec 05:17 | 138h43m | 90h43m | 72h05m |
| DMART | B | Sun 27 Dec 2026 18:17 | Sun 27 Dec 23:47 | 96h13m | 48h13m | 29h35m |
| TITAN | A | Sat 26 Dec 2026 23:47 | Sun 27 Dec 05:17 | 138h43m | 90h43m | 72h05m |
| TITAN | B | Mon 28 Dec 2026 18:17 | Mon 28 Dec 23:47 | 96h13m | 48h13m | 29h35m |
| ETERNAL | A | Thu 31 Dec 2026 23:47 | Fri 1 Jan 2027 05:17 | 138h43m | 90h43m | 72h05m |
| ETERNAL | B | Sat 2 Jan 2027 18:17 | Sat 2 Jan 23:47 | 96h13m | 48h13m | 29h35m |

Two triggers kept, no third: a third file adds a production caller to every guard, but it would
not help against the real risk (one shared GitHub scheduler).
The watchdog's `final_missing` window moves from 66h to 112h before the reveal, so a late but
healthy A (up to 18h38m) is never flagged, while a missed A is seen by the 04:23 UTC run 28h36m
after A and 13h54m before B. The watchdog itself has started up to 15h34m late, so that alert can
still arrive after B. Side effect, unchanged in kind: a weekly lock later than the final (Tue
29 Dec for DMART and TITAN, Tue 5 Jan for ETERNAL) is the official call (last valid lock).

Branch commit 49365cf (base 95eab09): final-lock-a/b crons and comments, `FINAL_ALERT_BEFORE`,
schedule test (new 24h-over-worst-delay test, leads 136/94), coupling test restated with the delay
allowance, watchdog unit tests, OPERATIONS.md (table, firing list UTC+IST, latency, delay note),
checklist step 1.4. Local SQLite suite 1703 passed / 370 skipped; CI run 49035474017
(workflow_dispatch on the branch): all four jobs success. To adopt: merge before Fri 25 Dec
23:47 UTC. Otherwise the current crons (first A Mon 28 Dec 17:47 UTC) stand.

### 6.6 Scratch schema cleanup

`calledit_test_01ce6869951d` (RUN-LOG D9) matched `calledit_test_<hex>`. It held only the six app
tables (alembic_version, collector_runs, observations, predictions, reveal_events, series). Nothing
outside it depended on it: the only pg_depend rows were its own toast tables, with no FK, trigger
or view crossing schemas and no reference to `calledit.*`. A rolled-back `DROP SCHEMA ... CASCADE`
dry run cascaded to 7 objects, all inside it. Dropped with `nowcast db drop-scratch` (2026-12-12
~22:30 UTC). After: schemas `calledit` (6 tables, untouched), `calledit_rehearsal`,
`calledit_test_b3782b020320`. That last one is another leftover test schema, not in scope, left
for the owner.
