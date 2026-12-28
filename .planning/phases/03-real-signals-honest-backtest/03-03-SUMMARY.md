---
phase: 03-real-signals-honest-backtest
plan: "03"
subsystem: nowcaster
tags: [backtest, walk-forward, grading, leakage, synthetic]
status: complete

requires:
  - phase: 03-real-signals-honest-backtest
    provides: "03-02: build_features, FeatureRow.max_input_available_at, breaks_touching; splits.expanding_window_folds; baseline.compute_baseline"
provides:
  - "nowcaster.grading: BAND, Grade, grade (PREREGISTRATION section 9 in exact Decimal)"
  - "nowcaster.backtest: LABEL, FINAL_LOCK_LEAD, lock_instant, GrowthModel, GrowthPrediction, TrainingRow, WalkForward, BacktestReport, FoldAudit, Metrics, Summary, metrics_for, summarise, leakage_violations"
  - "nowcaster.synthetic: SYNTHETIC rows (example.invalid) and an in-memory-only synthetic_store"
  - "tests/leakage/leaky_harness.py: LeakyLabelWalkForward (labels read with <=)"
affects: [03-04 ridge model and backtest report]

plan_head_before: 5a9203b145d576e44eb58d7d8b9f87a329ca5e1a
plan_head_after: 06332ec
actuals:
  tokens: 20600   # chars/4 over the realised diff 5a9203b..06332ec (82401 chars)
  tasks: 3
  commits: 3      # git rev-list --count 5a9203b..06332ec (task commits; the SUMMARY commit follows)

tech-stack:
  added: []
  patterns:
    - "Harness reads only through an injected reader_factory, via two overridable hooks (_reader, _label_reader), so a deliberately wrong subclass can prove the leakage check bites"
    - "Every graded fold carries input_max_available_at over baseline inputs, training features, training labels and target features"
    - "SYNTHETIC data lives in src only as a pure row generator plus a self-contained in-memory store; tests load it only into migrated_db"

key-files:
  created:
    - nowcaster/src/nowcaster/grading.py
    - nowcaster/src/nowcaster/backtest.py
    - nowcaster/src/nowcaster/synthetic.py
    - tests/backtest/__init__.py
    - tests/backtest/synthetic_helpers.py
    - tests/backtest/test_grading.py
    - tests/backtest/test_harness.py
    - tests/backtest/test_isolation.py
    - tests/leakage/leaky_harness.py
    - tests/leakage/test_backtest_training_rows.py
  modified:
    - tests/leakage/test_no_ambient_clock.py

key-decisions:
  - "Eternal exclusion uses features.breaks_touching on quarter-range breaks: a (Q, Q-4) pair is excluded when a side is inside Q2FY26..Q3FY26 OR the pair straddles it, so Q2FY26..Q3FY27 are excluded (a superset of the plan's parenthetical list, which omitted the straddling Q4FY26 and Q1FY27)"
  - "Skip order per target: no actual at horizon, actual public before the lock, baseline refusal, break exclusion, no fold. The baseline refusal comes before the exclusion so the real seed reports missing_seed_quarter for every target (P-13)"
  - "Targets are the quarters with revenue at the horizon plus every later quarter whose lock instant is before the horizon; the latter are listed as no_actual_at_horizon"
  - "CALLED IT is decided by the exact comparison |predicted - actual| <= 0.03 x actual, which equals |error| <= 3% with no division or rounding"
  - "First-reported discovery re-reads at the found row's available_at only while a strictly older vintage comes back, so a misbehaving reader cannot loop forever"

requirements-completed: [BACK-01, BACK-02, LEAK-05]

duration: about 1h30m wall clock
completed: 2026-12-12
---

# Phase 3 Plan 03: Walk-Forward Backtest Harness Summary

**A walk-forward harness that predicts each company-quarter at its live trigger-A instant (earliest plausible reveal minus 72h43m). Each training row's features are built at that row's own lock, and its labels are read at the fold instant. The baseline and any growth model are graded by PREREGISTRATION section 9 against the first-reported actual. Every row is labelled BACKTEST and has no path to the ledger. The real seed yields zero graded folds, so the harness is proven on SYNTHETIC data only.**

## What was built

- `nowcaster/src/nowcaster/grading.py`: `BAND = Decimal("0.03")`, frozen `Grade(error, abs_error, called_it, direction)`, and `grade(predicted, actual)`.
  - The error is signed `(predicted - actual) / actual` (prec 28, ROUND_HALF_EVEN).
  - CALLED IT is the exact comparison `|predicted - actual| <= BAND x actual`, so exactly 3% is inside.
  - Direction is `over`, `under` or `exact`.
  - A non-Decimal input raises `TypeError`; an actual <= 0 or a non-finite input raises `ValueError`.
- `nowcaster/src/nowcaster/backtest.py`:
  - **Lock instant:** `FINAL_LOCK_LEAD = 72h43m`; `lock_instant(company, Q)` = earliest plausible reveal minus that lead.
  - **WalkForward:** `WalkForward(companies, breaks, reader_factory, horizon, data_kind, model=None, min_train=4).run()`.
    - Targets: every quarter with revenue at the horizon, plus later quarters whose lock has passed by then.
    - Actuals: the first-reported value. The harness reads at the horizon, then re-reads at each row's `available_at` until no strictly older vintage remains.
    - Folds come from `expanding_window_folds`, keyed on lock instants and first-report instants.
  - **Skipped targets:** listed with a reason, never graded. The reasons are `no_actual_at_horizon`, `actual_public_before_lock`, the baseline refusal code, `excluded:<break id>` and `fewer_than_min_train_rows`.
  - **Model path:**
    - Training rows are built at their own lock instant and cached per (ticker, quarter, as_of).
    - Labels `rev(q)/rev(q-4) - 1` come from one series read per ticker through `_label_reader(fold.as_of)`. Rows missing a label are dropped and counted; break rows are excluded and recorded.
    - The model point is `SQLY x (1 + growth)`, quantised to 0.01. Fewer than `min_train` usable rows gives `insufficient_training_rows`.
    - Each modelled row records `beat_baseline` (a tie is not beaten) and `direction_correct` (N/A when either difference is zero).
  - **Report:** `BacktestReport` holds per-company and overall `Summary`:
    - baseline and model `Metrics` (n, hits, exact Decimal hit rate and MAPE)
    - head-to-head folds and beats
    - directional accuracy, with the baseline's shown as `N/A`
    - `MODEL_HIT_RULE`, which says model hits use the baseline-only rule (P-08)
  - **Leakage audit:** every graded fold has a `FoldAudit` with `input_max_available_at`, and `leakage_violations(report)` lists the offending folds.
- `nowcaster/src/nowcaster/synthetic.py`: the module docstring says SYNTHETIC, NOT REAL DATA, in capitals.
  - `synthetic_rows(first, last, tickers, states)` gives deterministic rows:
    - Revenue: `seed_csv` and `exchange_timestamp`, available at quarter end + 40 days, 17:30 IST.
    - National and state GST: `gst_statistics_xlsx`, available at M+1-01 EOD IST, starting four quarters earlier.
    - Revenue growth = alpha + beta x synthetic GST YoY + a fixed per-quarter offset.
    - Every `source_ref` is under `https://example.invalid/SYNTHETIC/`.
  - `synthetic_store(ingested_at)` builds its own `sqlite://` StaticPool store. No function loads the rows into a caller's engine.

## The real data result (P-13)

On the real verified seed (`data/seed/quarterly_revenue.csv`, 8 quarters per company), loaded with the production loader into a temp store, the harness grades **zero** rows. All 24 targets are skipped with `missing_seed_quarter`, because the baseline needs Q-8..Q-1. `test_real_seed_gives_zero_graded_rows` states this. **The harness is proven on SYNTHETIC data only.** Any backtest number until the owner extends the seed (BLOCKERS B-04) comes from invented data and must never be presented as a real result.

For orientation only, a SYNTHETIC run (all three companies, Q1FY22..Q2FY27, horizon 2026-12-30, test-only mean-growth model) gave:
- 37 graded rows and 31 skipped: 24 missing_seed_quarter, 5 Eternal exclusions, 2 no_actual_at_horizon.
- No leakage violations.

These numbers describe the fixture, not any company.

## Task Commits

1. **Task 1: tracer:** `bceb24c` feat(03-03): walk-forward backtest tracer graded by section 9, labelled BACKTEST
2. **Task 2: model hook, training rows, Eternal exclusion, real seed, trigger A:** `a0b8e79` test(03-03): model hook, own-lock training rows, Eternal exclusion, real-seed zero folds, trigger-A coupling
3. **Task 3: leakage check and isolation:** `06332ec` test(03-03): training-row leakage check with a deliberately wrong harness; ledger isolation proof

## Verification

All runs used `TEST_DATABASE_URL=` (SQLite only); CI covers the Postgres variants.

- Task 1 gate, test_grading and test_harness: 19 passed, 4 skipped (Postgres). The tracer gate is automated-only; it was re-run and passed before expanding.
- Task 2 gate, `tests/backtest`: 26 passed, 10 skipped. Mutation check: with the lead set to 72h44m and the quarter-range exclusion disabled, the as_of, Eternal and trigger-A tests failed (3 failed). The file was then restored.
- Task 3 gate:
  - Correct reader: test_backtest_training_rows, test_isolation and test_no_ambient_clock, 34 passed.
  - `test_backtest_training_rows.py --reader=R`: leaky-le exit 1, leaky-nofilter exit 1, leaky-period exit 1 (each 1 failed, 1 passed, failing on the `leakage_violations(report) == ()` assertion). leaky-ingested exit 0, since it is a live-mode leak that other files catch.
- Whole leakage suite, `uv run pytest tests/leakage -q -m "not postgres" -p no:randomly --hypothesis-profile=ci --reader=R`:

  | reader | result | exit |
  |---|---|---|
  | correct | 167 passed | 0 |
  | leaky-le | 14 failed, 153 passed | 1 |
  | leaky-nofilter | 21 failed, 146 passed | 1 |
  | leaky-period | 20 failed, 147 passed | 1 |
  | leaky-ingested | 7 failed, 160 passed | 1 |

- `uv run pytest tests/meta -q`: 7 passed in 158 s (each run inside the 170 s per-run timeout).
- Full suite, `TEST_DATABASE_URL= uv run pytest -q -m "not slow" -p no:randomly`: **1834 passed, 454 skipped, 7 deselected** in 407 s, exit 0 (the skips are the Postgres variants; the 7 deselected are tests/meta, run separately above).
- `uv run ruff check .`: clean. `git diff --exit-code 4a9553e -- ledger PREREGISTRATION.md config/universe.toml`: exit 0.
- LF only: the plan's CRLF check over every changed file prints `CRLF: []`.
- Acceptance greps:
  - `migrated_db` appears 15 times in test_harness.py.
  - `exec_driver_sql|sa.text` appears 0 times in test_harness.py and synthetic_helpers.py.
  - `backtest.py|grading.py` appears on 7 lines of test_no_ambient_clock.py.

## Decisions taken unattended

No human checkpoint came up. The Task 1 tracer gate is automated-only and was re-run, and it passed. Where the plan left a point open, I took the conservative reading:

- **Eternal exclusion range:** a pair that straddles the break is excluded too (Q4FY26 and Q1FY27, beyond the plan's list). A pre-break vs post-break YoY is exactly the distorted comparison the exclusion exists for. It also matches `features.breaks_touching` and the baseline's D-06 rule.
- **Skip order:** the baseline refusal is checked before the break exclusion, so the real-seed test can state P-13 for every target.
- **`actual_public_before_lock` guard:** added. A quarter whose actual was public before its own lock instant is never graded.
- **Ties:** a revenue tie at a fold drops that ticker's training rows (counted). Ties in the horizon reads propagate as errors.
- **The mean-growth model** lives in `tests/backtest/synthetic_helpers.py`, a test file, so both the harness tests and the leakage test can use it. It is never in src.

## Deviations from Plan

### Process

**1. The model-path code landed in the Task 1 commit.** `backtest.py` was written whole: model hook, training rows, exclusion and audit. So `bceb24c` already contains the code that Task 2 tests, and `a0b8e79` carries Task 2's tests only. The Task 2 behaviours were checked by mutation instead (see Verification). No behaviour differs from the plan.

**2. No plan-ledger file in the git dir.** As in 03-02, `plan_head_before` is recorded here directly as the base commit 5a9203b.

### Auto-fixed Issues

None.

STATE.md, ROADMAP.md and REQUIREMENTS.md were not edited, on the coordinator's instruction.

## Known limits

- Zero real folds until the seed holds older verified quarters (B-04). Trends is missing in every fold by design (P-05). The GST layout contract is still unverified (B-05).
- `input_max_available_at` covers the observations actually used, not every row a reader returned. A reader that over-returns rows a computation then ignores is caught only where a used value changes. The reader's own post-condition and the other leakage files cover the rest.
- The SYNTHETIC fixture has no break effect in Eternal's numbers; it exercises the exclusion logic only.
- The ridge model, the `nowcast backtest` CLI and `reports/backtest-phase3.md` are Plan 03-04.

## Threat Flags

None beyond the plan's threat model. No new network, auth or file-write surface: the harness only reads through readers, and `synthetic_store` writes only to its own in-memory SQLite.

## Self-Check: PASSED

- All created files exist. Commits bceb24c, a0b8e79 and 06332ec are ancestors of HEAD.
