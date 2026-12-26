# Backtest (Phase 3): BACKTEST results, not live calls

Real seed: graded folds per company: DMART 6, ETERNAL 4, TITAN 6. The real-data rows are in the Real data section. Every number in the SYNTHETIC section is harness validation only.

Every row in this report is labelled BACKTEST. These are pseudo-real-time results from a walk-forward harness, kept apart from the ledger: nothing here is a locked prediction, a ledger record or a live call. Research and educational use only; nothing here is a buy or sell recommendation.

## What can and cannot be evaluated

- Google Trends contributes nothing to the backtest (P-04, P-05): a Trends row is available only from its export time, so no historical fold can see one. Any model evaluated here is therefore the baseline plus GST features only.
- GST history backfilled from the current GSTN files is not point-in-time: GSTN overwrites each financial-year .xlsx in place, so a value read today can carry later revisions (.planning/phases/03-real-signals-honest-backtest/03-DATA-GAP.md). GST features in historical real folds would therefore be lookahead. The SYNTHETIC proof does not have this problem, because its data is generated with its own availability timestamps.

## Real data

- Data kind: REAL
- Horizon: 2026-12-17T16:35:29Z
- Model: ridge; min_train: 4
- Revenue quarters in the store (first-reported seed plus history, read at the horizon):

| Company | Quarters | First | Last |
|---|---|---|---|
| DMART | 14 | Q1FY24 | Q2FY27 |
| ETERNAL | 17 | Q2FY23 | Q2FY27 |
| TITAN | 14 | Q1FY24 | Q2FY27 |

- GST rows: none visible at the horizon (8 series checked).
- Trends rows: none visible at the horizon (7 series checked).
- Graded folds per company: DMART 6, ETERNAL 4, TITAN 6.

### Graded rows (REAL)

| Company | Quarter | as_of (UTC) | n_train | alpha | Features used | Actual (INR cr) | Baseline | Baseline error | Baseline CALLED IT | Ridge | Ridge error | Ridge CALLED IT | Ridge lower abs error | Ridge direction correct |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ETERNAL | Q2FY25 | 2024-09-30T23:47:00Z | 6 | 0.1 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 4799.00 | 4899.91 | +2.10% | yes | 4868.25 | +1.44% | yes | yes | yes |
| ETERNAL | Q3FY25 | 2024-12-31T23:47:00Z | 9 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 5405.00 | 5624.74 | +4.07% | no | 4868.77 | -9.92% | no | no | yes |
| ETERNAL | Q4FY25 | 2025-03-31T23:47:00Z | 12 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 5833.00 | 6034.72 | +3.46% | no | 5230.16 | -10.33% | no | no | yes |
| DMART | Q1FY26 | 2025-06-24T23:47:00Z | 15 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 16359.70 | 16442.92 | +0.51% | yes | 19882.62 | +21.53% | no | no | no |
| TITAN | Q1FY26 | 2025-06-25T23:47:00Z | 15 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 16523.00 | 15699.81 | -4.98% | no | 18747.62 | +13.46% | no | no | yes |
| ETERNAL | Q1FY26 | 2025-06-30T23:47:00Z | 15 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 7167.00 | 7028.40 | -1.93% | yes | 5943.95 | -17.07% | no | no | no |
| DMART | Q2FY26 | 2025-09-24T23:47:00Z | 18 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 16676.30 | 16803.94 | +0.77% | yes | 20349.45 | +22.03% | no | no | no |
| TITAN | Q2FY26 | 2025-09-25T23:47:00Z | 18 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 18725.00 | 17653.99 | -5.72% | no | 20475.54 | +9.35% | no | no | yes |
| DMART | Q3FY26 | 2025-12-25T23:47:00Z | 20 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 18100.88 | 18614.92 | +2.84% | yes | 21892.39 | +20.95% | no | no | no |
| TITAN | Q3FY26 | 2025-12-26T23:47:00Z | 20 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 25416.00 | 22120.11 | -12.97% | no | 24314.90 | -4.33% | no | yes | yes |
| DMART | Q4FY26 | 2026-03-25T23:47:00Z | 22 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 17683.86 | 17158.29 | -2.97% | yes | 20316.71 | +14.89% | no | no | yes |
| TITAN | Q4FY26 | 2026-03-26T23:47:00Z | 22 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 26920.00 | 19425.70 | -27.84% | no | 20377.01 | -24.31% | no | yes | yes |
| DMART | Q1FY27 | 2026-06-24T23:47:00Z | 24 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 18794.53 | 18967.72 | +0.92% | yes | 22514.06 | +19.79% | no | no | no |
| TITAN | Q1FY27 | 2026-06-25T23:47:00Z | 24 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 21356.00 | 23937.25 | +12.09% | no | 22738.80 | +6.47% | no | yes | yes |
| DMART | Q2FY27 | 2026-09-24T23:47:00Z | 26 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 19644.01 | 19275.04 | -1.88% | yes | 22571.62 | +14.90% | no | no | yes |
| TITAN | Q2FY27 | 2026-09-25T23:47:00Z | 26 | 100 | q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 20614.00 | 27160.99 | +31.76% | no | 25344.57 | +22.95% | no | yes | yes |

### Skipped and excluded targets (REAL)

| Company | Quarter | as_of (UTC) | Reason | Detail |
|---|---|---|---|---|
| ETERNAL | Q2FY23 | 2022-09-30T23:47:00Z | missing_seed_quarter | Q2FY21, Q3FY21, Q4FY21, Q1FY22, Q2FY22, Q3FY22, Q4FY22, Q1FY23 |
| ETERNAL | Q3FY23 | 2022-12-31T23:47:00Z | missing_seed_quarter | Q3FY21, Q4FY21, Q1FY22, Q2FY22, Q3FY22, Q4FY22, Q1FY23 |
| ETERNAL | Q4FY23 | 2023-03-31T23:47:00Z | missing_seed_quarter | Q4FY21, Q1FY22, Q2FY22, Q3FY22, Q4FY22, Q1FY23 |
| DMART | Q1FY24 | 2023-06-24T23:47:00Z | missing_seed_quarter | Q1FY22, Q2FY22, Q3FY22, Q4FY22, Q1FY23, Q2FY23, Q3FY23, Q4FY23 |
| TITAN | Q1FY24 | 2023-06-25T23:47:00Z | missing_seed_quarter | Q1FY22, Q2FY22, Q3FY22, Q4FY22, Q1FY23, Q2FY23, Q3FY23, Q4FY23 |
| ETERNAL | Q1FY24 | 2023-06-30T23:47:00Z | missing_seed_quarter | Q1FY22, Q2FY22, Q3FY22, Q4FY22, Q1FY23 |
| DMART | Q2FY24 | 2023-09-24T23:47:00Z | missing_seed_quarter | Q2FY22, Q3FY22, Q4FY22, Q1FY23, Q2FY23, Q3FY23, Q4FY23 |
| TITAN | Q2FY24 | 2023-09-25T23:47:00Z | missing_seed_quarter | Q2FY22, Q3FY22, Q4FY22, Q1FY23, Q2FY23, Q3FY23, Q4FY23 |
| ETERNAL | Q2FY24 | 2023-09-30T23:47:00Z | missing_seed_quarter | Q2FY22, Q3FY22, Q4FY22, Q1FY23 |
| DMART | Q3FY24 | 2023-12-25T23:47:00Z | missing_seed_quarter | Q3FY22, Q4FY22, Q1FY23, Q2FY23, Q3FY23, Q4FY23 |
| TITAN | Q3FY24 | 2023-12-26T23:47:00Z | missing_seed_quarter | Q3FY22, Q4FY22, Q1FY23, Q2FY23, Q3FY23, Q4FY23 |
| ETERNAL | Q3FY24 | 2023-12-31T23:47:00Z | missing_seed_quarter | Q3FY22, Q4FY22, Q1FY23 |
| DMART | Q4FY24 | 2024-03-25T23:47:00Z | missing_seed_quarter | Q4FY22, Q1FY23, Q2FY23, Q3FY23, Q4FY23 |
| TITAN | Q4FY24 | 2024-03-26T23:47:00Z | missing_seed_quarter | Q4FY22, Q1FY23, Q2FY23, Q3FY23, Q4FY23 |
| ETERNAL | Q4FY24 | 2024-03-31T23:47:00Z | missing_seed_quarter | Q4FY22, Q1FY23 |
| DMART | Q1FY25 | 2024-06-24T23:47:00Z | missing_seed_quarter | Q1FY23, Q2FY23, Q3FY23, Q4FY23 |
| TITAN | Q1FY25 | 2024-06-25T23:47:00Z | missing_seed_quarter | Q1FY23, Q2FY23, Q3FY23, Q4FY23 |
| ETERNAL | Q1FY25 | 2024-06-30T23:47:00Z | missing_seed_quarter | Q1FY23 |
| DMART | Q2FY25 | 2024-09-24T23:47:00Z | missing_seed_quarter | Q2FY23, Q3FY23, Q4FY23 |
| TITAN | Q2FY25 | 2024-09-25T23:47:00Z | missing_seed_quarter | Q2FY23, Q3FY23, Q4FY23 |
| DMART | Q3FY25 | 2024-12-25T23:47:00Z | missing_seed_quarter | Q3FY23, Q4FY23 |
| TITAN | Q3FY25 | 2024-12-26T23:47:00Z | missing_seed_quarter | Q3FY23, Q4FY23 |
| DMART | Q4FY25 | 2025-03-25T23:47:00Z | missing_seed_quarter | Q4FY23 |
| TITAN | Q4FY25 | 2025-03-26T23:47:00Z | missing_seed_quarter | Q4FY23 |
| ETERNAL | Q2FY26 | 2025-09-30T23:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q2FY26/Q2FY25 touches the break |
| ETERNAL | Q3FY26 | 2025-12-31T23:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q3FY26/Q3FY25 touches the break |
| ETERNAL | Q4FY26 | 2026-03-31T23:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q4FY26/Q4FY25 touches the break |
| ETERNAL | Q1FY27 | 2026-06-30T23:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q1FY27/Q1FY26 touches the break |
| ETERNAL | Q2FY27 | 2026-09-30T23:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q2FY27/Q2FY26 touches the break |

### Metrics (REAL)

| Scope | Baseline n | Baseline hits | Baseline hit rate | Baseline MAPE | Ridge n | Ridge hits | Ridge hit rate | Ridge MAPE | Ridge directional accuracy | Baseline directional |
|---|---|---|---|---|---|---|---|---|---|---|
| DMART | 6 | 6 | 100.00% | 1.65% | 6 | 0 | 0.00% | 19.01% | 33.33% (2 of 6 defined) | N/A |
| ETERNAL | 4 | 2 | 50.00% | 2.89% | 4 | 1 | 25.00% | 9.69% | 75.00% (3 of 4 defined) | N/A |
| TITAN | 6 | 0 | 0.00% | 15.89% | 6 | 0 | 0.00% | 13.48% | 100.00% (6 of 6 defined) | N/A |
| overall | 16 | 8 | 50.00% | 7.30% | 16 | 1 | 6.25% | 14.61% | 68.75% (11 of 16 defined) | N/A |

### Head-to-head (REAL)

Ridge did NOT beat the baseline on most folds. Ridge had the lower absolute error on 5 of 16 folds (DMART 0 of 6, ETERNAL 1 of 4, TITAN 4 of 6).

- CALLED IT (within 3%) hits: baseline 8 of 16 (50.00%), ridge 1 of 16 (6.25%).
- MAPE: baseline 7.30%, ridge 14.61%.
- Per-fold n (training rows) is the n_train column of the graded rows; graded folds per company: DMART 6, ETERNAL 4, TITAN 6.

- Lock timing: every fold locks at earliest plausible reveal minus 138h43m (trigger A, final-lock-a.yml). The official call is the last valid lock, usually trigger B at minus 96h13m, so this backtest is slightly conservative: it cuts the information 42h30m earlier than the official call would. The same folds at minus 96h13m are shown side by side below (same data, same model, same grading).
- Real revenue here is the verified seed (Q3FY25..Q2FY27) plus the owner-verified history (the history CSV, first-reported, available_at = filing date at end of day IST). All folds are first-reported values only. GST and Trends add nothing in any real fold (see above), so ridge uses only the quarter-of-year dummies and the break flag. Small n: a handful of folds per company, not evidence of skill either way.

### Trigger B variant (REAL, lock at earliest plausible reveal minus 96h13m)

Same data, model and grading as above; only the fold instant moves 42h30m later. When the table matches the one above, no input changed in that window: revenue filings land weeks before either instant, and GST and Trends contribute nothing to any real fold.

| Scope | Baseline n | Baseline hits | Baseline hit rate | Baseline MAPE | Ridge n | Ridge hits | Ridge hit rate | Ridge MAPE | Ridge directional accuracy | Baseline directional |
|---|---|---|---|---|---|---|---|---|---|---|
| DMART | 6 | 6 | 100.00% | 1.65% | 6 | 0 | 0.00% | 19.01% | 33.33% (2 of 6 defined) | N/A |
| ETERNAL | 4 | 2 | 50.00% | 2.89% | 4 | 1 | 25.00% | 9.69% | 75.00% (3 of 4 defined) | N/A |
| TITAN | 6 | 0 | 0.00% | 15.89% | 6 | 0 | 0.00% | 13.48% | 100.00% (6 of 6 defined) | N/A |
| overall | 16 | 8 | 50.00% | 7.30% | 16 | 1 | 6.25% | 14.61% | 68.75% (11 of 16 defined) | N/A |

Ridge did NOT beat the baseline on most folds. Ridge had the lower absolute error on 5 of 16 folds (DMART 0 of 6, ETERNAL 1 of 4, TITAN 4 of 6).

- CALLED IT (within 3%) hits: baseline 8 of 16 (50.00%), ridge 1 of 16 (6.25%).
- MAPE: baseline 7.30%, ridge 14.61%.
- Per-fold n (training rows) is the n_train column of the graded rows; graded folds per company: DMART 6, ETERNAL 4, TITAN 6.

### What we learned

- The baseline is the yardstick: 50.00% CALLED IT and 7.30% MAPE on 16 real folds.
- Ridge v1 lost to the baseline on 11 of 16 folds.
- The bottleneck is point-in-time signal data, not the model: no GST or Trends row is knowable in any historical fold, so ridge saw only quarter-of-year dummies and a break flag and collapsed onto a pooled growth mean (diagnosis: .planning/phases/03-real-signals-honest-backtest/03-RIDGE-DIAGNOSIS.md). A residual redesign is drafted in docs/amendments/DRAFT-ridge-v2.md and run on nothing.
- Titan's results swing with bullion sales inside Other operating revenues (Q4FY26 baseline error -27.84%, Q2FY27 +31.76%). That is a candidate for a rules-v2 discussion; PREREGISTRATION v1 is unchanged.


## Harness proof - SYNTHETIC - NOT REAL DATA

Every number in this section is invented (nowcaster.synthetic; every source ref is under https://example.invalid/SYNTHETIC/). It shows that the harness runs end to end, grades by PREREGISTRATION section 9 and passes its leakage audit. It says nothing about any company.

- Data kind: SYNTHETIC
- Horizon: 2026-12-12T00:00:00Z
- Model: ridge; min_train: 4
- Leakage audit: 0 of 37 folds used an input at or after the fold instant.

### Graded rows (SYNTHETIC)

| Company | Quarter | as_of (UTC) | n_train | alpha | Features used | Actual (INR cr) | Baseline | Baseline error | Baseline CALLED IT | Ridge | Ridge error | Ridge CALLED IT | Ridge lower abs error | Ridge direction correct |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| DMART | Q1FY24 | 2023-06-24T23:47:00Z | 12 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 10648.59 | 10698.30 | +0.47% | yes | 11590.72 | +8.85% | no | no | no |
| TITAN | Q1FY24 | 2023-06-25T23:47:00Z | 12 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 8433.75 | 8362.71 | -0.84% | yes | 8890.21 | +5.41% | no | no | yes |
| ETERNAL | Q1FY24 | 2023-06-30T23:47:00Z | 12 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 1757.55 | 1729.56 | -1.59% | yes | 1565.88 | -10.91% | no | no | no |
| DMART | Q2FY24 | 2023-09-24T23:47:00Z | 15 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 11555.56 | 11511.45 | -0.38% | yes | 12284.55 | +6.31% | no | no | yes |
| TITAN | Q2FY24 | 2023-09-25T23:47:00Z | 15 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 10001.04 | 9971.14 | -0.30% | yes | 10416.06 | +4.15% | no | no | yes |
| ETERNAL | Q2FY24 | 2023-09-30T23:47:00Z | 15 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 2023.95 | 2025.21 | +0.06% | yes | 1797.68 | -11.18% | no | no | yes |
| DMART | Q3FY24 | 2023-12-25T23:47:00Z | 18 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 14151.53 | 14914.27 | +5.39% | no | 15814.68 | +11.75% | no | no | no |
| TITAN | Q3FY24 | 2023-12-26T23:47:00Z | 18 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13052.31 | 13813.71 | +5.83% | no | 14325.27 | +9.75% | no | no | no |
| ETERNAL | Q3FY24 | 2023-12-31T23:47:00Z | 18 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 2383.09 | 2515.21 | +5.54% | no | 2220.61 | -6.82% | no | no | yes |
| DMART | Q4FY24 | 2024-03-25T23:47:00Z | 21 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13028.61 | 12937.27 | -0.70% | yes | 14024.24 | +7.64% | no | no | yes |
| TITAN | Q4FY24 | 2024-03-26T23:47:00Z | 21 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 9980.96 | 9970.19 | -0.11% | yes | 10584.14 | +6.04% | no | no | yes |
| ETERNAL | Q4FY24 | 2024-03-31T23:47:00Z | 21 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 2439.92 | 2457.92 | +0.74% | yes | 2214.45 | -9.24% | no | no | yes |
| DMART | Q1FY25 | 2024-06-24T23:47:00Z | 24 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 12322.98 | 12138.01 | -1.50% | yes | 13158.48 | +6.78% | no | no | yes |
| TITAN | Q1FY25 | 2024-06-25T23:47:00Z | 24 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 10022.34 | 9803.00 | -2.19% | yes | 10421.60 | +3.98% | no | no | yes |
| ETERNAL | Q1FY25 | 2024-06-30T23:47:00Z | 24 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 2459.66 | 2404.07 | -2.26% | yes | 2171.81 | -11.70% | no | no | no |
| DMART | Q2FY25 | 2024-09-24T23:47:00Z | 27 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13933.30 | 13195.52 | -5.30% | no | 14358.09 | +3.05% | no | yes | yes |
| TITAN | Q2FY25 | 2024-09-25T23:47:00Z | 27 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 12412.78 | 11635.90 | -6.26% | no | 12426.55 | +0.11% | yes | yes | yes |
| ETERNAL | Q2FY25 | 2024-09-30T23:47:00Z | 27 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 2947.95 | 2771.21 | -6.00% | no | 2514.81 | -14.69% | no | no | no |
| DMART | Q3FY25 | 2024-12-25T23:47:00Z | 30 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 16084.26 | 16336.39 | +1.57% | yes | 17448.85 | +8.48% | no | no | no |
| TITAN | Q3FY25 | 2024-12-26T23:47:00Z | 30 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 15171.50 | 15395.90 | +1.48% | yes | 16093.51 | +6.08% | no | no | no |
| ETERNAL | Q3FY25 | 2024-12-31T23:47:00Z | 30 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 3260.42 | 3312.23 | +1.59% | yes | 2938.35 | -9.88% | no | no | yes |
| DMART | Q4FY25 | 2025-03-25T23:47:00Z | 33 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 14935.46 | 15143.13 | +1.39% | yes | 16011.98 | +7.21% | no | no | no |
| TITAN | Q4FY25 | 2025-03-26T23:47:00Z | 33 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 11648.16 | 11873.76 | +1.94% | yes | 12266.46 | +5.31% | no | no | no |
| ETERNAL | Q4FY25 | 2025-03-31T23:47:00Z | 33 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 3337.12 | 3410.82 | +2.21% | yes | 2998.63 | -10.14% | no | no | yes |
| DMART | Q1FY26 | 2025-06-24T23:47:00Z | 36 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13551.43 | 14292.22 | +5.47% | no | 15244.23 | +12.49% | no | no | no |
| TITAN | Q1FY26 | 2025-06-25T23:47:00Z | 36 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 11170.21 | 11904.30 | +6.57% | no | 12398.21 | +10.99% | no | no | no |
| ETERNAL | Q1FY26 | 2025-06-30T23:47:00Z | 36 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 3220.62 | 3431.76 | +6.56% | no | 3042.74 | -5.52% | no | yes | yes |
| DMART | Q2FY26 | 2025-09-24T23:47:00Z | 39 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 16489.23 | 15965.16 | -3.18% | no | 17243.25 | +4.57% | no | no | yes |
| TITAN | Q2FY26 | 2025-09-25T23:47:00Z | 39 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 15052.48 | 14530.55 | -3.47% | no | 15361.52 | +2.05% | yes | yes | yes |
| DMART | Q3FY26 | 2025-12-25T23:47:00Z | 41 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 19363.10 | 18379.06 | -5.08% | no | 19877.88 | +2.66% | yes | yes | yes |
| TITAN | Q3FY26 | 2025-12-26T23:47:00Z | 41 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 18824.51 | 17698.71 | -5.98% | no | 18749.84 | -0.40% | yes | yes | yes |
| DMART | Q4FY26 | 2026-03-25T23:47:00Z | 43 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 16888.16 | 17355.08 | +2.76% | yes | 18357.83 | +8.70% | no | no | no |
| TITAN | Q4FY26 | 2026-03-26T23:47:00Z | 43 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13495.72 | 13877.50 | +2.83% | yes | 14317.27 | +6.09% | no | no | no |
| DMART | Q1FY27 | 2026-06-24T23:47:00Z | 45 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 15634.20 | 15684.59 | +0.32% | yes | 16253.94 | +3.96% | no | no | no |
| TITAN | Q1FY27 | 2026-06-25T23:47:00Z | 45 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13131.04 | 13276.61 | +1.11% | yes | 13397.84 | +2.03% | yes | no | no |
| DMART | Q2FY27 | 2026-09-24T23:47:00Z | 47 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 18119.27 | 19271.12 | +6.36% | no | 20038.03 | +10.59% | no | no | no |
| TITAN | Q2FY27 | 2026-09-25T23:47:00Z | 47 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 16795.29 | 18069.12 | +7.58% | no | 18292.06 | +8.91% | no | no | no |

### Skipped and excluded targets (SYNTHETIC)

| Company | Quarter | as_of (UTC) | Reason | Detail |
|---|---|---|---|---|
| DMART | Q1FY22 | 2021-06-24T23:47:00Z | missing_seed_quarter | Q1FY20, Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q1FY22 | 2021-06-25T23:47:00Z | missing_seed_quarter | Q1FY20, Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q1FY22 | 2021-06-30T23:47:00Z | missing_seed_quarter | Q1FY20, Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q2FY22 | 2021-09-24T23:47:00Z | missing_seed_quarter | Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q2FY22 | 2021-09-25T23:47:00Z | missing_seed_quarter | Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q2FY22 | 2021-09-30T23:47:00Z | missing_seed_quarter | Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q3FY22 | 2021-12-25T23:47:00Z | missing_seed_quarter | Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q3FY22 | 2021-12-26T23:47:00Z | missing_seed_quarter | Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q3FY22 | 2021-12-31T23:47:00Z | missing_seed_quarter | Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q4FY22 | 2022-03-25T23:47:00Z | missing_seed_quarter | Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q4FY22 | 2022-03-26T23:47:00Z | missing_seed_quarter | Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q4FY22 | 2022-03-31T23:47:00Z | missing_seed_quarter | Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q1FY23 | 2022-06-24T23:47:00Z | missing_seed_quarter | Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q1FY23 | 2022-06-25T23:47:00Z | missing_seed_quarter | Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q1FY23 | 2022-06-30T23:47:00Z | missing_seed_quarter | Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q2FY23 | 2022-09-24T23:47:00Z | missing_seed_quarter | Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q2FY23 | 2022-09-25T23:47:00Z | missing_seed_quarter | Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q2FY23 | 2022-09-30T23:47:00Z | missing_seed_quarter | Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q3FY23 | 2022-12-25T23:47:00Z | missing_seed_quarter | Q3FY21, Q4FY21 |
| TITAN | Q3FY23 | 2022-12-26T23:47:00Z | missing_seed_quarter | Q3FY21, Q4FY21 |
| ETERNAL | Q3FY23 | 2022-12-31T23:47:00Z | missing_seed_quarter | Q3FY21, Q4FY21 |
| DMART | Q4FY23 | 2023-03-25T23:47:00Z | missing_seed_quarter | Q4FY21 |
| TITAN | Q4FY23 | 2023-03-26T23:47:00Z | missing_seed_quarter | Q4FY21 |
| ETERNAL | Q4FY23 | 2023-03-31T23:47:00Z | missing_seed_quarter | Q4FY21 |
| ETERNAL | Q2FY26 | 2025-09-30T23:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q2FY26/Q2FY25 touches the break |
| ETERNAL | Q3FY26 | 2025-12-31T23:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q3FY26/Q3FY25 touches the break |
| ETERNAL | Q4FY26 | 2026-03-31T23:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q4FY26/Q4FY25 touches the break |
| ETERNAL | Q1FY27 | 2026-06-30T23:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q1FY27/Q1FY26 touches the break |
| ETERNAL | Q2FY27 | 2026-09-30T23:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q2FY27/Q2FY26 touches the break |

### Metrics (SYNTHETIC)

| Scope | Baseline n | Baseline hits | Baseline hit rate | Baseline MAPE | Ridge n | Ridge hits | Ridge hit rate | Ridge MAPE | Ridge directional accuracy | Baseline directional |
|---|---|---|---|---|---|---|---|---|---|---|
| DMART | 14 | 8 | 57.14% | 2.85% | 14 | 1 | 7.14% | 7.36% | 42.86% (6 of 14 defined) | N/A |
| ETERNAL | 9 | 6 | 66.67% | 2.95% | 9 | 0 | 0.00% | 10.01% | 66.67% (6 of 9 defined) | N/A |
| TITAN | 14 | 8 | 57.14% | 3.32% | 14 | 4 | 28.57% | 5.09% | 50.00% (7 of 14 defined) | N/A |
| overall | 37 | 22 | 59.46% | 3.05% | 37 | 5 | 13.51% | 7.15% | 51.35% (19 of 37 defined) | N/A |

### Head-to-head count (SYNTHETIC harness validation)

SYNTHETIC harness validation: on 37 graded folds with a ridge point, ridge had the lower absolute error on 6 and the baseline had a lower or equal absolute error on 31. This is a count on invented data, not a performance claim; nothing about any real company follows from it.

### Notes (SYNTHETIC)

- Model hits use the baseline-only rule: CALLED IT when |error| <= 3% against the first-reported actual; the model has no 80% interval in this phase (P-08).
- Trends features are missing in every historical fold (P-05); the SYNTHETIC store has no Trends rows at all.
- Directional accuracy compares the sign of (ridge - baseline) with the sign of (actual - baseline); a fold where either difference is zero is undefined and left out. The baseline has no directional accuracy (N/A).
- n_train is the number of usable training rows of the fold; alpha is chosen per fold inside the training rows only (see the JSON for the inner errors).
