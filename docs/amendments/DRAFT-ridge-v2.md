# DRAFT - ridge v2: a residual model that shrinks to the baseline (not in effect, nothing run)

**Status:** DRAFT, written 2026-12-17, PROVISIONAL. This is a pre-registration draft. It is not a
rules record, it is not hashed, nothing in it has been run, and it is not wired into the features,
the baseline, any backtest, the lock or any workflow. Until the owner freezes an amendment,
PREREGISTRATION.md governs and the live model stays `baseline-sqly@1.0.0`. Research and
educational use only; nothing here is a buy or sell recommendation.

## Why a v2 at all

Ridge v1 (the Phase 3 backtest model) lost to the baseline on 11 of 16 real folds (baseline 8 of
16 CALLED IT, MAPE 7.30%; ridge 1 of 16, MAPE 14.61%). The diagnosis is in
`.planning/phases/03-real-signals-honest-backtest/03-RIDGE-DIAGNOSIS.md`: v1 predicts YoY growth
pooled across companies with no company term and only seasonal dummies and a break flag, so it
collapses to the pooled mean growth (about 0.35 to 0.41), which Eternal's 64% to 74% growth
(quick-commerce scale-up) dominates, and it applies that to DMART (true growth about 16%). The
target and scaling are correct and nothing leaks; the design is wrong for pooled, heterogeneous
companies. v2 changes the design so that it cannot do this.

## Frozen-on-adoption definitions (all would be fixed before any evaluated quarter)

1. **Target is the baseline residual:** `r = actual / baseline - 1`, where `baseline` is the
   locked-rule baseline point for the same company, quarter and lock instant (`baseline-sqly@1.0.0`
   as read through `PointInTimeReader` at that instant). Growth level and company identity drop out
   of the target, which fixes the v1 failure.
2. **Prediction:** `point = baseline * (1 + r_hat)`, with `r_hat` from a ridge fitted with
   `fit_intercept=False` on standardised features and a target that is not centred. With no
   features, or with alpha at its largest value, `r_hat = 0` and the point equals the baseline.
   The model can only move the baseline when a feature carries signal that survives the shrinkage.
3. **Alpha grid, fixed:** `{10, 100, 1000, 10000}` and nothing else. Alpha is chosen by the inner
   expanding split over the training rows only (v1's rule: mean absolute error, ties to the larger
   alpha). If fewer than 3 training rows can be scored, the largest alpha is used.
4. **Features admitted:** only a point-in-time series with at least 8 real vintages (definition
   below), built exactly as FEAT-01 to FEAT-04 build them (scale-free YoY changes, missing stays
   missing, never filled with 0). Seasonal dummies and the break flag are not features here: they
   carry no point-in-time signal and are what let v1 collapse onto a pooled mean. Break handling
   stays the existing exclusion rule.
5. **Real vintage:** one observation per quarter, with an `available_at` that is the real moment
   the value became public (a filing time, or the moment a collector fetched it). A backfill read
   today from a file that is overwritten in place is not a vintage (P-04, P-05, 03-DATA-GAP.md).
   A feature qualifies when its series has at least 8 consecutive quarters of real vintages
   before the lock instant of the quarter being predicted, and at least 8 training quarters
   exist with that feature present.
6. **Evaluation set:** ONLY quarters whose results are revealed after this draft is frozen as a
   dated amendment. Never a historical quarter, never a quarter already seen in a backtest. A
   frozen model and feature list are appended to the rules record before the first such lock.
7. **Reporting:** per evaluated quarter, baseline versus v2 error, the CALLED IT (within 3%) result,
   MAPE, and n. The report states plainly when v2 equals the baseline (no feature qualified) and
   when v2 loses. No adoption claim is made on fewer than 8 evaluated quarters, and adoption into
   the ledger is the owner's separate decision under PREREGISTRATION.md section 12.

## Which features qualify today

**None.** Today v2 would have an empty feature set and would equal the baseline exactly. That is
the expected and honest state.

| Series | Real vintages today | Why | Earliest quarter that could qualify |
|---|---|---|---|
| Google Trends (7 terms) | 0 | No export in `data/seed/trends/`; a live pull is deferred (P-04). Even an export is data as seen at export time only (P-05). | Earliest evaluable quarter is 8 full quarters after the first dated export or live weekly pull. If the first one lands in Q3FY27 (Oct to Dec 2026), the first 8 complete quarters are Q4FY27..Q3FY29 and the first evaluable quarter is **Q4FY29**. |
| GST national and state | 0 | GSTN overwrites each FY workbook in place, no workbook has been downloaded (BLOCKERS B-05), and the backfill is not point-in-time. | The first forward fetch starts the clock. From a first fetch in Q4FY27 (Jan to Mar 2027) the first 8 complete quarters are Q1FY28..Q4FY29, first evaluable **Q1FY30**. |
| Apple App Store rank and rating counts | 0 quarters (daily since 2026-11-30, a partial quarter) | The collector's first successful run was 2026-11-30, so Q3FY27 is partial. | Complete quarters Q4FY27..Q3FY29 give 8 vintages, first evaluable **Q4FY29**. |
| Google Play details | same as Apple | Same collector start; one request per app per day; fragile source. | **Q4FY29**, if the source keeps working. |
| Careers-page open roles | same as Apple | Same start; collected only where robots.txt allows; may be "not collected". | **Q4FY29**, only for companies where collection is allowed. |
| Company revenue history (v1 label) | n/a | Revenue is the target and the baseline input, not a v2 feature. | n/a |

These dates assume collection keeps running without a gap. A gap resets the consecutive-quarter
count for that series. Earlier dates are possible only if a source offers genuine point-in-time
history (for example, if access to the official Google Trends API is granted and its consistently
scaled history is accepted as vintages by the owner, a separate amendment).

## What this draft does not do

- It does not run anything or choose between options on data it has seen.
- It does not change the live baseline, the rules record, the universe, the ledger or the preregistration.
- It does not claim v2 will beat the baseline. With no qualifying feature it is the baseline.

## How and when it would take effect

1. The owner reviews and edits this draft.
2. The owner freezes the text as a dated amendment and appends a new rules record under
   PREREGISTRATION.md section 12 (change policy), so its hash is public.
3. v2 is then evaluated only on quarters revealed after that date, and only once at least one
   feature qualifies.
