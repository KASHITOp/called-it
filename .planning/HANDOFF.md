# Handoff, unattended run of 2026-12-11

> ## F-1 and F-2 from the pre-final audit are FIXED on `main` (2026-12-23)
> eed2b74 (`scripts/proof_status.py`) and 7939eba (`ref: main` in `lock.yml`). Details: status block 17
> at the end of this file and the note at the top of `.planning/PRE-FINAL-AUDIT.md`.

## Stage 1: lock-path leakage gap (status block 1)
- Done: `run_lock(..., reader_factory=PointInTimeReader)` in `nowcaster/src/nowcaster/lock.py`
  (default unchanged; the guard's refuse-only reader is not injectable, RUN-LOG D2).
- New test `tests/leakage/test_lock_snapshot.py`: real lock path, scratch DB and scratch ledger dir;
  planted (a) available_at == now, (b) available_at > now, (c) ingested after now; control row.
- Bare runs, exit codes (2026-12-11, local, SQLite + Postgres scratch schema):

  | Run | Result | Exit |
  |---|---|---|
  | `uv run pytest tests/leakage -q` | 182 passed | 0 |
  | `--reader=leaky-le` | 15 failed (2 in test_lock_snapshot) | 1 |
  | `--reader=leaky-nofilter` | 25 failed (2 in test_lock_snapshot) | 1 |
  | `--reader=leaky-period` | 24 failed (2 in test_lock_snapshot) | 1 |
  | `--reader=leaky-ingested` | 8 failed (2 in test_lock_snapshot) | 1 |

- `01-10-SUMMARY.md` written from 105a86d, cbef68c, 3fe21cb, 96b0e60.
- Commit: `1f4d91f`. Push and CI: see the Stage 1/2 push block below.

## Stage 2: 02-14 go-live prep (status block 2)
- `tests/scripts/test_weekly_schedule_path.py` (9 passed) and `tests/ledger/test_weekly_rehearsal.py`
  (6 passed on SQLite): weekly path proven without a live write.
- `docs/OPERATIONS.md`: full fire-time list and observed scheduler delays.
- `.planning/phases/02-the-record-runs-itself/02-14-EVIDENCE.md`, `docs/GO-LIVE-CHECKLIST.md`.
- STATE.md and ROADMAP.md: 02-14 AWAITING HUMAN SIGN-OFF. LOCKS_ENABLED not set.
- Commit: `4a9553e`; blockers `39dd200` (`.planning/BLOCKERS.md`).

## Invariants
`ledger/` unchanged (seq 0-3, head 5ce23711...ef7ed2); LOCKS_ENABLED unset.

## 02-14 rehearsal close-out (status block 8, 2026-12-13/14; `main`)
(Status blocks 3-7 are on branch `phase-3`; this file on `main` had blocks 1-2 only.)
Owner-authorized rehearsal dispatches and temporary rehearsal callers on `main`; evidence in
`.planning/phases/02-the-record-runs-itself/02-14-EVIDENCE.md` section 6.
- Scratch chain recreated: one rehearsal rules record (run 49031470923), owner-approved; no live rules.
- A4 CONFIRMED: probe run 49094180424 (event schedule), `resolved: event=schedule action=predict
  mode=rehearsal kind=weekly ticker= quarter=Q3FY27`, success, rehearsal seq 5-7, PASS. It fired
  11h21m after the first eligible slot, once in about 21h.
- Storm: 49032422328 / 49032428197 / 49032432634, serialised in group `ledger`, all success, seq 1-3.
- Pair: lock 49032737079 (seq 4) + watchdog upgrade 49032743390 (`ledger-proofs`, overlapped),
  both success. The watchdog `check` job was red only because the empty scratch schema had no
  collector runs (issue #3); closed by collect 49033327211 + watchdog 49033756513.
- Scratch chain at `rehearsal-ledger` 910c013: PASS, 8 records, head seq 7 `b4b490eb...89f8`.
- Temporary callers: added b8b93db, removed fbd2251. Gate test `1 passed`; workflow list is the
  six production workflows.
- Final-lock margin: not preregistered. Branch `final-lock-margin` (commit 49365cf; CI
  49035474017 green): A 138h43m / B 96h13m before reveal, watchdog final alert 112h. NOT merged;
  the owner decides (checklist step 1.4), before Fri 25 Dec 23:47 UTC if adopted.
- Dropped `calledit_test_01ce6869951d` (test schema, no dependants). Another leftover test schema
  `calledit_test_b3782b020320` exists, not touched.

### Needs the owner
1. Merge `final-lock-margin` or not (checklist step 1.4).
2. R7: confirm the GitHub failure emails arrived (the rehearsal watchdog's red run on
   2026-12-12 22:11 UTC and issue #3 are recent examples).
3. Then the go-live variables per docs/GO-LIVE-CHECKLIST.md (LOCKS_ENABLED last). Still unset.
4. Optionally drop `calledit_test_b3782b020320`, `calledit_rehearsal` and branch `rehearsal-ledger`.

## Invariants (checked 2026-12-13 19:25 UTC)
`ledger/` byte-identical (ledger.jsonl SHA-256 f226643c...0893, tree dde5b0f0; seq 0-3, head
5ce23711...ef7ed2); no repository variables set; LOCKS_ENABLED unset locally; `phase-3` / PR #2 untouched.

## Go-live (status block 9, 2026-12-14; `main`)
Owner-authorized (everything except setting `LOCKS_ENABLED`).
- R7 closed: owner confirmed the failure email from the 30 Nov watchdog rehearsal (issue #1)
  arrived. Recorded in `02-14-EVIDENCE.md` sections 3 and 5.
- `final-lock-margin` fast-forwarded into `main` (ab76337); CI on main (run 49188399468): all four
  jobs success. Final crons now A 138h43m / B 96h13m before reveal; watchdog final alert 112h.
- Checklist step 1 on clean main: verifier PASS (4 records, head seq=3 `5ce23711...ef7ed2`);
  `rehearsal_caller_absent` with the switch in env `1 passed`; `gh workflow list --all` shows
  exactly ci-postgres, collect, final-lock-a, final-lock-b, lock, watchdog, all active.
- Variables set: `LOCK_QUARTER=Q3FY27`, `WEEKLY_LOCKS_FROM=2026-12-15`. `LOCKS_ENABLED` still absent.
- Dropped `calledit_test_b3782b020320` (empty, no cross-schema dependants, rolled-back dry run
  clean) with `nowcast db drop-scratch`. Kept `calledit_rehearsal` and branch `rehearsal-ledger`
  (910c013). `calledit` untouched (6 tables).
- Firing list: docs/OPERATIONS.md "Every scheduled lock firing". First: weekly Tue 15 Dec 06:00 UTC
  (11:30 IST); first final lock A DMART Fri 25 Dec 23:47 UTC.

### Needs the owner
1. Set `LOCKS_ENABLED=true` before Tue 15 Dec 06:00 UTC, or use `WEEKLY_LOCKS_FROM=2026-12-22`.
2. Watch the first live weekly run, then final-lock-a DMART on 25 Dec.

## Invariants (checked 2026-12-14)
`ledger/` byte-identical (ledger.jsonl SHA-256 f226643c...0893, tree dde5b0f0; seq 0-3, head
5ce23711...ef7ed2); `LOCKS_ENABLED` unset; `phase-3` / PR #2 untouched.

## Stage 0 (status block 10, 2026-12-15 14:36 UTC; `main` f018425)
- No scheduled `lock.yml` run for Tue 15 Dec yet (newest scheduled: 48117639822, 8 Dec, skipped
  because the switch was off). Scheduler delays seen so far: 11h21m to 18h38m after 06:00 UTC.
- `LOCKS_ENABLED=true` (updated 2026-12-14T19:34:28Z), `LOCK_QUARTER=Q3FY27`,
  `WEEKLY_LOCKS_FROM=2026-12-15`.
- Verifier PASS: 4 records, head seq 3 `5ce23711...ef7ed2`. `ledger/proofs/3.ots` and `0.ots` exist.
- No open watchdog issue. Nothing failed, nothing to fix.

## Phase 4: The Public Paper (status block 11, 2026-12-15 15:30 UTC; `main` efd4996 + follow-up)
Live: **https://kashitop.github.io/called-it/** (GitHub Pages, source "GitHub Actions", enabled
via `gh api -X POST repos/KASHITOp/called-it/pages -f build_type=workflow`).
- What it is: a static salmon broadsheet baked by `python3 site/build.py --out _site` (stdlib only)
  from ledger/, PREREGISTRATION.md, config/universe.toml, data/seed and data/actuals. Nine pages:
  front page, ledger, verify it yourself, the rules, three company desks, corrections, grading.
  No tracking, no external runtime requests, two small JS modules (verifier, countdown).
- Live checks: front page shows "Ledger head: seq 3"; the in-browser verifier on the live site
  prints the same transcript as `scripts/verify_ledger.py` (PASS, 4 records) and FAIL after the
  "tamper with one digit" button.
- Workflow: `.github/workflows/site.yml`, group `pages` (cancel-in-progress false), contents read,
  pages/id-token write only in the deploy job, never writes the repo. Triggers: push to the data
  and site paths, `workflow_run` after lock / final-lock-a / final-lock-b / watchdog (bot pushes
  with GITHUB_TOKEN do not fire `push`), daily 07:37 UTC, manual. First run 49575204913: build +
  deploy green.
- Tests: tests/site 61 passed (determinism, provenance on every number, no clock, never writes the
  repo, JS-vs-Python verifier parity on the real ledger and 15 tampers, grading fixtures, contrast,
  landmarks, size budget). Node: `npm test --prefix web` 81 pass. Gate tests updated explicitly
  (site.yml named in the inventory, `pages` added to the concurrency-group inventory, a disabled
  site workflow is reported by the watchdog check like any other). `rehearsal_caller_absent` with
  LOCKS_ENABLED=true: 1 passed.
- CI on efd4996: ruff failed on EXE001 (shebang without the executable bit, Linux only); fixed by
  marking `site/build.py` executable in git in the follow-up commit.
- Screenshots (live site, headless Chrome, 1440 wide and 390 wide):
  `.planning/phases/04-the-public-paper/screens/{index,ledger,verify}-{desktop,mobile}.png`.
- Decisions: `.planning/RUN-LOG-2026-12-15.md` (D1-D8). Assumptions marked PROVISIONAL:
  `.planning/phases/04-the-public-paper/04-CONTEXT.md` (P1-P9). Design: `DESIGN.md`.
- Untouched: ledger/ (ledger.jsonl SHA-256 f226643c...0893), PREREGISTRATION.md,
  config/universe.toml, every lock/collect/watchdog workflow, the `ledger`/`ledger-proofs` groups,
  branch phase-3 / PR #2.

### Needs the owner
1. B-06 (.planning/BLOCKERS.md): `watchdog.yml`'s workflow-health jq filter does not list
   `site.yml`, so a disabled site workflow is not yet alerted on. I did not edit a watchdog
   workflow (forbidden in this run). One-line fix described in B-06.
2. Confirm the PROVISIONAL phase renumbering: "The Public Paper" took Phase 4; the main-model
   phase is now "Phase 4M (deferred)" in ROADMAP.md. Also review P1-P9 in 04-CONTEXT.md.
3. Watch the first live weekly lock (15 Dec, not fired as of 15:30 UTC). The site rebuilds itself
   after it via `workflow_run`; check the front page shows the new head seq.
4. When results arrive, add verified rows to `data/actuals/actuals.csv` (see its README); the
   grading page and scoreboard fill in on the next build. Nothing is graded until then.

# Unattended run of 2026-12-23 (branch `grading-ready`)

## Stage 0: the 22 Dec weekly lock (status block 12, 2026-12-22 20:17 UTC; `main` 59b487b)
**It ran.** Run 51065276899, created 13:07:40 UTC for the 06:00 slot: 7h07m40s late, success.

| Seq | Company | Locked value (INR crore) | Previous (seq) | Changed |
|---|---|---|---|---|
| 7 | DMART | 21,031.59 | 21,031.59 (4) | no |
| 8 | ETERNAL | 28,978.03 | 28,978.03 (5) | no |
| 9 | TITAN | 35,298.09 | 35,298.09 (6) | no |

- Snapshots 7 to 9 differ from 4 to 6 only in the `as_of` time, so the same inputs gave the same values.
- `verify_ledger.py`: PASS, 10 records, head seq 9 `cd3266b4...8cc8`, rules files match seq 0.
- Proofs: 0, 3 and 6 are confirmed in Bitcoin. 9.ots is submitted to four calendars and pending.
- Open watchdog issue: #5, three `weekly_missing` alerts raised 11:53 UTC, 1h14m before the late lock
  landed. False alarm from the delay; the next clean watchdog run should close it (not seen yet).
- Site run 51093117622 (15:15 UTC) failed because Chrome did not start on the runner. The paper is
  still online from the 13:08 build.

## Stage 1: pre-final audit (status block 13)
- `.planning/PRE-FINAL-AUDIT.md`: 30 of 30 trigger replays PASS (six triggers, delays 0, 13m, 20h,
  36h, 71h). Eight of ten checks PASS; F-1 and F-2 FAIL (top of this file).
- The official calls will most likely be the weekly records of 29 Dec (DMART, TITAN) and 5 Jan
  (ETERNAL), because the rule is "last valid lock". Same values, different label.
- Leave `LOCK_QUARTER` at Q3FY27 until 6 Jan 18:30 UTC.

## Stage 2: grading readiness (status block 14; branch `grading-ready`)
- Add one verified row to `data/actuals/actuals.csv` and the paper grades itself. With no rows it still
  says "Awaiting results".
- Loader and grader: `nowcaster/src/nowcaster/actuals.py`. Helper: `scripts/grade_actuals.py` (`row`,
  `check`). Site: front-page stamps, scoreboard, grading page with every lock graded.
- Grades are not ledger records: PREREGISTRATION allows only rules, prediction and gap. No record type
  was added.
- Tests on the branch (local, SQLite): 1,919 passed, 370 skipped (almost all need Postgres, which CI
  has). ruff check clean.
- Leakage suite: correct reader exit 0 (158 passed). Leaky readers, each must fail:

| Reader | Exit code | Failed tests |
|---|---|---|
| correct | 0 | 0 |
| leaky-le | 1 | 11 |
| leaky-nofilter | 1 | 18 |
| leaky-period | 1 | 17 |
| leaky-ingested | 1 | 6 |

- Rehearsed: with three made-up results in a scratch copy, the site and grading tests pass (160).

## Stage 3: playbook (status block 15)
- `docs/RESULTS-DAY.md`: find the filing, read the line, make the row, check it against three PDFs,
  publish, plus one page of what could go wrong.

## Final block (status block 16, 2026-12-22 20:45 UTC)

**All four stages are done. `grading-ready` is pushed as draft PR 6 and not merged.**

| | |
|---|---|
| 22 Dec weekly lock | ran 7h07m late, seq 7 to 9, all three values unchanged |
| Final triggers | 30 of 30 replays PASS |
| Audit checks | 8 of 10 PASS; F-1 and F-2 FAIL (neither can lose or change a lock) |
| CI | green, 4 of 4 jobs, run 51164204116 (Postgres 2,288 passed, 1 skipped; SQLite 1,919 passed, 370 skipped). This block was added after it, documentation only |
| `main` before | 59b487b66f4add19a6e5d9b202d6a2abdcd7d03e |
| `main` after | 59b487b66f4add19a6e5d9b202d6a2abdcd7d03e |
| `ledger/`, PREREGISTRATION.md, config, workflows, variables, `phase-3` | unchanged |

### Needs the owner
1. **Before 31 Dec 23:47 UTC: decide on F-1.** Without the small fix to `scripts/proof_status.py`, the
   watchdog raises a false `proof_check_failed` every day from about 1 Jan.
2. **Decide on F-2.** One line in `lock.yml`. Until then, never press "Re-run jobs" on a red lock run.
3. **Leave `LOCK_QUARTER` at Q3FY27** until 6 Jan 18:30 UTC.
4. **On or after 7 Jan IST: merge PR 6**, following `docs/RESULTS-DAY.md` section 1. (The brief said
   3 Jan, but Eternal can still lock until 6 Jan 18:30 UTC.)
5. After all three report: add Q3FY27 to the seed history before Q4 locks start, or they become gaps.
   No guide for this exists yet.

### Not verified
- The final-lock workflows have never run live, and GitHub can delay or drop a scheduled run.
- Issue #5 has not closed yet; the next clean watchdog run should close it.
- 9.ots is still waiting for a Bitcoin block.

## F-1 and F-2 fixed (status block 17, 2026-12-23)
- `main` before 59b487b66f4add19a6e5d9b202d6a2abdcd7d03e, after 7939eba073ff6cf610b538104965230d2ca5db2c:
  two commits, three files (`scripts/proof_status.py`, its test, one line in `lock.yml`).
- CI on `main` 51215502568 green 4 of 4 (Postgres 2,221 passed, 1 skipped = the go-live gate; SQLite 1,852
  passed, 370 skipped). The gate with `LOCKS_ENABLED=true`: 1 passed. Site 51215732687 green.
- Rehearsal 51215568719 green; it wrote seq 8 to 10 on `rehearsal-ledger` only. The live ledger, variables,
  PREREGISTRATION.md, config and the other workflows are unchanged.
- `grading-ready` rebased onto 7939eba; PR 6 stays a draft. `docs/RESULTS-DAY.md` has "Rolling to Q4FY27".
- Replaces points 1, 2 and 5 under "Needs the owner" in block 16. New: B-09 and B-10 in BLOCKERS.md.
