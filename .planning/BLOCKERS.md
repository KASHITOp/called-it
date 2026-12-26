# Blockers (unattended run of 2026-12-11)

Items the run could not finish without the owner. Nothing here blocks the live record as it
stands: `LOCKS_ENABLED` is unset and the ledger is unchanged.

## B-01. 02-14 GitHub-side rehearsal (owner action)
The queue storm through a temporary scratch dispatch caller, the lock plus upgrade pair, and the
real schedule-to-workflow_call path (assumption A4) need temporary workflow files on `main` and
dispatches. The run made no dispatch (RUN-LOG D5). Evidence of what is proven:
`.planning/phases/02-the-record-runs-itself/02-14-EVIDENCE.md`.

## B-02. Watchdog email receipt (owner confirmation)
Only the owner can confirm the failure email of 2026-11-30 arrived.

## B-03. Scheduler delays vs trigger B margin (owner decision)
Scheduled runs started 11h23m to 18h38m late; trigger B has 6h13m before its 48h deadline.
See `docs/OPERATIONS.md` "Observed scheduler delays" and `docs/GO-LIVE-CHECKLIST.md` step 1.4.

## B-04. Revenue history too short for a real backtest (owner data work)
The verified revenue seed has 8 quarters per company. The baseline (and the backtest built on it)
needs 8 earlier quarters for every quarter it predicts, so no historical quarter can be scored on
real data. Extending `data/seed/quarterly_revenue.csv` with older first-reported quarters from the
filings (verified = Y by the owner) is needed before the Phase 3 backtest says anything real.

## B-05. GST workbook layout unverified (owner action)
No `.xlsx` was downloaded in the unattended run (RUN-LOG D7). Before any GST number is trusted,
download `statewise_GST_collection_2026-27.xlsx` from https://www.gst.gov.in/download/gststatistics
into `data/seed/gst/` and run the GST parser test against it (branch `phase-3`).

# Blockers (unattended run of 2026-12-15, Phase 4 public paper)

## B-06. The watchdog does not watch site.yml (RESOLVED 2026-12-15, owner-approved edit)
Resolved: `watchdog.yml`'s state filter now includes `site.yml` and the wiring test names it. Original note:
`watchdog.yml` builds its workflow-state map with a jq filter naming five files (collect, lock,
final-lock-a, final-lock-b, watchdog). The run was told never to touch that file, so a disabled
`site.yml` raises no `workflow_not_active` alert. The Python rule already handles any name
(`tests/nowcaster/test_watchdog.py` pins it for site.yml). To add it: append
`or .key == "site.yml"` to that filter and `"site.yml"` to the names asserted in
`tests/scripts/test_watchdog_lock_callers.py::test_lock_caller_workflow_states_cover_both_callers_and_cannot_swallow_a_failure`.
A stale paper is not a ledger-integrity risk (the ledger and proofs stay the record), so this
was logged rather than forced.

# Blockers (unattended run of 2026-12-23)

## B-07. Eternal's final proofs will fail the watchdog's proof check (RESOLVED 2026-12-23, eed2b74)
Original note:
Audit item F-1. `scripts/proof_status.py` on `main` needs a small fix, best before 31 Dec 23:47 UTC.
Not applied because `main` is frozen. Until then a `proof_check_failed` alert on an Eternal seq is false.

## B-08. Overlapping lock runs conflict on push (RESOLVED 2026-12-23, 7939eba)
Original note:
Audit item F-2. One line in `lock.yml` on `main`. Not applied for the same reason. If it happens: do
not re-run the job; the next successful lock publishes the missing record.

## B-09. Adding Q3FY27 to the seed turns CI red (open, due before the Q4 roll)
Found on a scratch copy with the clock set to 10 Feb 2027. `test_canonical_csv_dry_runs_cleanly` (2 cases)
and `tests/ledger/test_weekly_rehearsal.py` (6 tests) load the real seed with a clock frozen in 2026 and
refuse January dates as "in the future". Tests only; locks and the site are not affected.

## B-10. No final-lock dates for Q4FY27 (open, owner decision before late March 2027)
Both final-lock workflows name Q3 dates. Weekly locks cover Q4, but Eternal's last one has only 12h30m of
spare time, and the watchdog raises `final_missing` from 27 March. See `docs/RESULTS-DAY.md`.
