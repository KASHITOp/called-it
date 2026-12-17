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

## B-07. Eternal Q4FY22 and Q1FY23 first-reported filings not found (owner data work)
The history work (`data/history/`, `03-VERIFY-SEED.md`) needs 10 extra Eternal quarters (Q4FY22 to
Q2FY25) for 6 real folds. 8 are collected (Q2FY23 to Q2FY25). The Eternal investor-relations page
lists shareholder letters only back to Q2FY23, and a search found no company-hosted copy of the
Q4FY22 or Q1FY23 results filing. Only comparative columns exist in later filings (Q1FY23 June-22
14,139 INR million in the Q2FY23 filing; Q4FY22 12,118 INR million in the Q4FY23 letter, marked
"refer note 8", so likely recast). Those are restated or comparative figures, not first-reported,
so they are deliberately not entered as candidates (never synthesise). Owner action: fetch the
two results filings from BSE/NSE (Zomato Ltd, May 2022 and Aug 2022) by hand and give me the file
and filing time; DMART and TITAN are complete (6 of 6 each).

Also note (all rows): exact exchange timestamps are unobtainable without automating BSE/NSE, so
`available_at` uses the documented `rule:date_eod_ist` late bound (see `03-VERIFY-SEED.md`).
