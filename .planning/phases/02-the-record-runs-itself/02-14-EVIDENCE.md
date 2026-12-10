# 02-14 Evidence: go-live preparation (awaiting human sign-off)

Collected 2026-12-11. Status: **awaiting human sign-off**. `LOCKS_ENABLED` is unset, no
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

**Email receipt: NOT evidenced here.** Whether the owner received the GitHub notification is a
human confirmation; it is not visible to `gh`.

## 4. Final-lock schedule

Re-checked: the six fixed-date crons in `final-lock-a.yml` and `final-lock-b.yml` map to the UTC
and IST times in `docs/OPERATIONS.md`, and the full list of firings from go-live to the reveals is
now in the section "Every scheduled lock firing from go-live to the Q3 FY27 reveals". The
production callers were not dispatched (`gh run list` shows no run of either).

## 5. Not done in this collection (needs the owner)

- The three-run queue storm through a temporary scratch dispatch caller, and the lock plus
  upgrade pair (02-14 must-haves 2 and 3).
- The real schedule-to-`workflow_call` path through a temporary scheduled scratch caller
  (assumption A4): still NOT CONFIRMED on GitHub. The first real confirmation will be the
  28 Dec final-lock-a run.
- The owner's confirmation that the failure email arrived.
- Scheduler delays: scheduled runs here started 11h23m to 18h38m late (runs 46780634540,
  48117639822) and the watchdog up to 15h34m late (48634190512). Trigger B's 6h13m margin is
  smaller than that. A decision for the owner (see `docs/GO-LIVE-CHECKLIST.md` step 1.4).

Reason they were not run: the run's instructions forbid live dispatch, and these steps need
temporary workflow files on `main` and dispatches; the conservative choice was to leave them to
the owner (`.planning/RUN-LOG-2026-12-11.md`, D5).
