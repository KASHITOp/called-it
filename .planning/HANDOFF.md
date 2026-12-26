# Handoff, unattended run of 2026-12-11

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

## Stage 1/2 push (status block 3)
- `main` pushed to 95eab09 (preflight clean). CI run 48781328920: all four jobs success
  (SQLite suite and web tests, Postgres 17 service suite, OTS import, standalone verifier).
- Local gate: SQLite only, 1695 passed, 370 skipped (RUN-LOG D9: Supabase DNS flaky locally).

## Stage 3 progress (status block 4, interim; branch `phase-3`, not pushed)
- 03-CONTEXT (PROVISIONAL), 03-RESEARCH, five plans: 07564db.
- 03-05 GST 2.0 DRAFT: 28b8f7a, summary 9ced8bb.
- 03-01 GST and Trends collectors (SYNTHETIC-proven only, layout unverified B-05): merged f180fdf;
  tests/data + tests/leakage 647 passed, 254 skipped (SQLite).
- 03-02 feature builder: IN PROGRESS in worktree `.claude/worktrees/agent-ad60cc888b7f10fad`
  (tracer committed db19ea5; uncommitted features.py and tests). Stopped by the usage limit
  (resets 03:20 IST); the executor is resumed from where it stopped.
- 03-03 backtest harness, 03-04 ridge + report: not started.

## Stage 3 progress (status block 5, 2026-12-12; branch `phase-3`, not pushed)
Merged plans on `phase-3`:
- 07564db plans + research; 28b8f7a / 9ced8bb 03-05 GST 2.0 DRAFT + summary.
- f180fdf merge 03-01 (GST + Trends collectors; commits 4cc3f33, 177f6c6, de06cdd, 06caa2d).
- 5a9203b merge 03-02 (feature builder; commits db19ea5, 9fe1977, d02d79f, fa280e5).
- 03-03 backtest harness: executor running in its own worktree, base 5a9203b.
- 03-04 ridge + report: not started.

Leakage suite at 5a9203b, SQLite only (`TEST_DATABASE_URL=`, `tests/leakage -p no:randomly`):

| Reader | Result | Exit |
|---|---|---|
| default | 163 passed, 28 skipped | 0 |
| leaky-le | 13 failed | 1 |
| leaky-nofilter | 20 failed | 1 |
| leaky-period | 19 failed | 1 |
| leaky-ingested | 7 failed | 1 |

(28 skipped = Postgres variants; counts differ from the 182 of Stage 1 because that run included
Postgres. CI must show the Postgres leakage tests ran.)

Open PROVISIONAL decisions (03-CONTEXT.md P-01..P-14) plus executor choices:
- P-03 GST availability at 1st of M+1 23:59:59 IST (rule:date_eod_ist); live: EOD of later of that
  and the fetch date; changed value = `restated` row at EOD of fetch date.
- P-04/P-05 Trends from manual CSV only, available at export time, so missing in the backtest;
  new basis `export_time` + source_kind `trends_csv_export`; one export per YoY.
- P-06 seven features; Trends week belongs to the quarter of its first day, compared with -364 d;
  date break flagged when after start of Q-4 and <= end of Q; tied vintages make GST missing.
- P-07 backtest lock instant = earliest plausible reveal - 72h43m.
- P-10 ridge: median impute + scale + Ridge per fold, alpha {0.1,1,10,100}, ties to larger.
- P-13 real seed gives zero folds (8 quarters/company); harness proven on SYNTHETIC only.
- P-14 GST 2.0 flag-not-adjust, draft only; GST layout `gst-statewise-1` unverified (B-05).
- RUN-LOG D10: openpyxl 3.1.5 / scikit-learn 1.9.1 approved from CLAUDE.md stack.

## Stage 3 final (status block 6, 2026-12-13; branch `phase-3`, pushed; draft PR, DO NOT MERGE)
- Draft PR: https://github.com/KASHITOp/called-it/pull/2 (opened only to run CI; RUN-LOG D12).
- Merges on `phase-3`: f180fdf (03-01), 5a9203b (03-02), 477adae (03-03), 3016d5d (03-04);
  03-05 at 28b8f7a/9ced8bb; 03-DATA-GAP.md 9195be7, c0d1e10.
- CI run 49024632092 on d7262f4 (pull_request): all four jobs success.
  - SQLite suite and web tests: 1869 passed, 461 skipped.
  - Postgres 17 service suite: 2329 passed, 1 skipped (the LOCKS_ENABLED go-live gate in
    tests/scripts; **0 skips in tests/leakage**, so every Postgres leakage variant ran).
  - Baseline on `main` (run 48781328920, 95eab09): SQLite 1702 passed / 370 skipped; Postgres 2071
    passed / 1 skipped. Leakage suite collected: 182 on `main` (Stage 1, clean exit 0 with
    Postgres) -> 197 on `phase-3` (+15: feature invariance, backtest training rows, clock scan).
- Leakage suite on `phase-3`, local SQLite (`TEST_DATABASE_URL=`):

  | Reader | Result | Exit |
  |---|---|---|
  | default | 167 passed | 0 |
  | leaky-le | 14 failed | 1 |
  | leaky-nofilter | 21 failed | 1 |
  | leaky-period | 20 failed | 1 |
  | leaky-ingested | 7 failed | 1 |

- Backtest headline (`reports/backtest-phase3.md`): **Real seed: 0 folds per company. Ridge is NOT
  evaluated on real data.** All 24 real targets skipped `missing_seed_quarter`. SYNTHETIC harness
  validation only: 37 graded, 29 skipped, 0 leakage violations, alpha 100 in every fold; neutral
  head-to-head count only, no win claim. Trends contributes nothing to any fold; backfilled GST
  is not point-in-time (03-DATA-GAP.md).
- Ridge is not wired into lock.py or any workflow (isolation test: importing nowcaster.lock and
  nowcaster.cli leaves sklearn and nowcaster.ridge unloaded).

## Stage 4 (status block 7)
- STATE.md and ROADMAP.md on `phase-3` (cc903a6): Phase 3 built, awaiting owner review.
  `main`'s STATE still reads 02-14 AWAITING HUMAN SIGN-OFF.
- `/gsd-progress`: current phase 02 (02-14 awaiting sign-off); Phase 3 executed on a branch,
  not complete in the roadmap sense (criteria met only on SYNTHETIC inputs).

### Open PROVISIONAL decisions (owner review)
03-CONTEXT P-01..P-14 (summary in status block 5), plus: Eternal exclusion of straddling pairs
Q2FY26..Q3FY27; COVID quarters excluded via a future dated break; GST history unusable
point-in-time before the collector's first live fetch; RUN-LOG D6-D12.

### Needs the owner
1. 02-14 sign-off and the GitHub-side rehearsal (B-01, B-02), the trigger-B delay risk (B-03),
   then LOCKS_ENABLED per docs/GO-LIVE-CHECKLIST.md (still unset).
2. Phase 3 review: CONTEXT decisions, then whether any of `phase-3` goes to `main`.
3. Seed extension: 22 verified quarters (03-DATA-GAP.md, B-04).
4. One real GSTN workbook to check the parser (B-05), and whether to start live GST collection.
5. GST 2.0: freeze `docs/amendments/DRAFT-gst2.md` as a dated amendment + rules record, or not.
6. Drop scratch schema `calledit_test_01ce6869951d` on Supabase if it exists (RUN-LOG D9).
7. Agent worktrees under `.claude/worktrees/` can be removed once the branches are no longer needed.

## Invariants (checked 2026-12-13)
`ledger/` unchanged since 4a9553e (seq 0-3, head 5ce23711...ef7ed2); PREREGISTRATION.md and
config/universe.toml unchanged; LOCKS_ENABLED unset; nothing from `phase-3` merged to `main`.

## Phase 3 history, real backtest and freeze (status block 12, 2026-12-17; branch `phase-3`)
- Extended revenue history: `data/history/quarterly_revenue_history.csv`, 21 rows (DMART 6, TITAN 6,
  ETERNAL 9), all `verified=Y` by the owner (see `verified_by`), sha256 manifest in
  `data/history/MANIFEST.csv`, PDFs cached locally under `data/history/raw/` (gitignored). Eternal
  Q4FY22 and Q1FY23 not found: BLOCKERS B-07. The live seed, ledger, PREREGISTRATION and universe are
  untouched, and a test proves the Q3FY27 lock is byte-identical with and without the history.
- Real backtest (seed + history, first-reported): DMART 6, ETERNAL 4, TITAN 6 folds. Baseline 8 of 16
  CALLED IT, MAPE 7.30%; ridge v1 1 of 16, MAPE 14.61%; ridge had the lower absolute error on 5 of 16.
  Fold lock is earliest plausible reveal minus 138h43m (trigger A, as moved on main); the 96h13m
  variant is identical. See `reports/backtest-phase3.md` ("What we learned").
- Ridge v1 diagnosis: not a bug; a pooled, company-blind model collapsing onto Eternal-dominated mean
  growth (`03-RIDGE-DIAGNOSIS.md`). Redesign drafted, not run: `docs/amendments/DRAFT-ridge-v2.md`.
- Main merged into phase-3 (docs conflicts resolved, both sides kept; `FINAL_LOCK_LEAD` set to 138h43m).
  CI green on all 4 jobs. PR #2 stays a draft, DO NOT MERGE.
- **phase-3 is FROZEN until after the Q3FY27 reveals** (owner instruction): no further commits.
