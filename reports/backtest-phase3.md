# Backtest (Phase 3): BACKTEST results, not live calls

Real seed: 0 folds per company. Ridge is NOT evaluated on real data. All performance numbers below are SYNTHETIC harness validation only.

Every row in this report is labelled BACKTEST. These are pseudo-real-time results from a walk-forward harness, kept apart from the ledger: nothing here is a locked prediction, a ledger record or a live call. Research and educational use only; nothing here is a buy or sell recommendation.

## What can and cannot be evaluated

- Google Trends contributes nothing to the backtest (P-04, P-05): a Trends row is available only from its export time, so no historical fold can see one. Any model evaluated here is therefore the baseline plus GST features only.
- GST history backfilled from the current GSTN files is not point-in-time: GSTN overwrites each financial-year .xlsx in place, so a value read today can carry later revisions (.planning/phases/03-real-signals-honest-backtest/03-DATA-GAP.md). GST features in historical real folds would therefore be lookahead. The SYNTHETIC proof does not have this problem, because its data is generated with its own availability timestamps.

## Real data

- Data kind: REAL
- Horizon: 2026-12-12T19:07:35Z
- Model: ridge; min_train: 4
- Revenue quarters in the store (first-reported seed, read at the horizon):

| Company | Quarters | First | Last |
|---|---|---|---|
| DMART | 8 | Q3FY25 | Q2FY27 |
| ETERNAL | 8 | Q3FY25 | Q2FY27 |
| TITAN | 8 | Q3FY25 | Q2FY27 |

- GST rows: none visible at the horizon (8 series checked).
- Trends rows: none visible at the horizon (7 series checked).
- Graded folds per company: DMART 0, ETERNAL 0, TITAN 0.

No historical quarter can be backtested: the baseline needs the verified quarters Q-8..Q-1 plus a reported actual for Q, and the verified seed (8 quarters per company, Q3FY25..Q2FY27) is too short.

Skipped targets (REAL):

| Company | Quarter | as_of (UTC) | Reason | Detail |
|---|---|---|---|---|
| DMART | Q3FY25 | 2024-12-28T17:47:00Z | missing_seed_quarter | Q3FY23, Q4FY23, Q1FY24, Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| TITAN | Q3FY25 | 2024-12-29T17:47:00Z | missing_seed_quarter | Q3FY23, Q4FY23, Q1FY24, Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| ETERNAL | Q3FY25 | 2025-01-03T17:47:00Z | missing_seed_quarter | Q3FY23, Q4FY23, Q1FY24, Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| DMART | Q4FY25 | 2025-03-28T17:47:00Z | missing_seed_quarter | Q4FY23, Q1FY24, Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| TITAN | Q4FY25 | 2025-03-29T17:47:00Z | missing_seed_quarter | Q4FY23, Q1FY24, Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| ETERNAL | Q4FY25 | 2025-04-03T17:47:00Z | missing_seed_quarter | Q4FY23, Q1FY24, Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| DMART | Q1FY26 | 2025-06-27T17:47:00Z | missing_seed_quarter | Q1FY24, Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| TITAN | Q1FY26 | 2025-06-28T17:47:00Z | missing_seed_quarter | Q1FY24, Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| ETERNAL | Q1FY26 | 2025-07-03T17:47:00Z | missing_seed_quarter | Q1FY24, Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| DMART | Q2FY26 | 2025-09-27T17:47:00Z | missing_seed_quarter | Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| TITAN | Q2FY26 | 2025-09-28T17:47:00Z | missing_seed_quarter | Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| ETERNAL | Q2FY26 | 2025-10-03T17:47:00Z | missing_seed_quarter | Q2FY24, Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| DMART | Q3FY26 | 2025-12-28T17:47:00Z | missing_seed_quarter | Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| TITAN | Q3FY26 | 2025-12-29T17:47:00Z | missing_seed_quarter | Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| ETERNAL | Q3FY26 | 2026-01-03T17:47:00Z | missing_seed_quarter | Q3FY24, Q4FY24, Q1FY25, Q2FY25 |
| DMART | Q4FY26 | 2026-03-28T17:47:00Z | missing_seed_quarter | Q4FY24, Q1FY25, Q2FY25 |
| TITAN | Q4FY26 | 2026-03-29T17:47:00Z | missing_seed_quarter | Q4FY24, Q1FY25, Q2FY25 |
| ETERNAL | Q4FY26 | 2026-04-03T17:47:00Z | missing_seed_quarter | Q4FY24, Q1FY25, Q2FY25 |
| DMART | Q1FY27 | 2026-06-27T17:47:00Z | missing_seed_quarter | Q1FY25, Q2FY25 |
| TITAN | Q1FY27 | 2026-06-28T17:47:00Z | missing_seed_quarter | Q1FY25, Q2FY25 |
| ETERNAL | Q1FY27 | 2026-07-03T17:47:00Z | missing_seed_quarter | Q1FY25, Q2FY25 |
| DMART | Q2FY27 | 2026-09-27T17:47:00Z | missing_seed_quarter | Q2FY25 |
| TITAN | Q2FY27 | 2026-09-28T17:47:00Z | missing_seed_quarter | Q2FY25 |
| ETERNAL | Q2FY27 | 2026-10-03T17:47:00Z | missing_seed_quarter | Q2FY25 |

## Harness proof - SYNTHETIC - NOT REAL DATA

Every number in this section is invented (nowcaster.synthetic; every source ref is under https://example.invalid/SYNTHETIC/). It shows that the harness runs end to end, grades by PREREGISTRATION section 9 and passes its leakage audit. It says nothing about any company.

- Data kind: SYNTHETIC
- Horizon: 2026-12-12T00:00:00Z
- Model: ridge; min_train: 4
- Leakage audit: 0 of 37 folds used an input at or after the fold instant.

### Graded rows (SYNTHETIC)

| Company | Quarter | as_of (UTC) | n_train | alpha | Features used | Actual (INR cr) | Baseline | Baseline error | Baseline CALLED IT | Ridge | Ridge error | Ridge CALLED IT | Ridge lower abs error | Ridge direction correct |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| DMART | Q1FY24 | 2023-06-27T17:47:00Z | 12 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 10648.59 | 10698.30 | +0.47% | yes | 11737.14 | +10.22% | no | no | no |
| TITAN | Q1FY24 | 2023-06-28T17:47:00Z | 12 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 8433.75 | 8362.71 | -0.84% | yes | 9002.51 | +6.74% | no | no | yes |
| ETERNAL | Q1FY24 | 2023-07-03T17:47:00Z | 12 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 1757.55 | 1729.56 | -1.59% | yes | 1574.93 | -10.39% | no | no | no |
| DMART | Q2FY24 | 2023-09-27T17:47:00Z | 15 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 11555.56 | 11511.45 | -0.38% | yes | 12271.33 | +6.19% | no | no | yes |
| TITAN | Q2FY24 | 2023-09-28T17:47:00Z | 15 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 10001.04 | 9971.14 | -0.30% | yes | 10404.85 | +4.04% | no | no | yes |
| ETERNAL | Q2FY24 | 2023-10-03T17:47:00Z | 15 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 2023.95 | 2025.21 | +0.06% | yes | 1799.88 | -11.07% | no | no | yes |
| DMART | Q3FY24 | 2023-12-28T17:47:00Z | 18 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 14151.53 | 14914.27 | +5.39% | no | 15728.98 | +11.15% | no | no | no |
| TITAN | Q3FY24 | 2023-12-29T17:47:00Z | 18 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13052.31 | 13813.71 | +5.83% | no | 14247.64 | +9.16% | no | no | no |
| ETERNAL | Q3FY24 | 2024-01-03T17:47:00Z | 18 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 2383.09 | 2515.21 | +5.54% | no | 2226.34 | -6.58% | no | no | yes |
| DMART | Q4FY24 | 2024-03-28T17:47:00Z | 21 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13028.61 | 12937.27 | -0.70% | yes | 14019.92 | +7.61% | no | no | yes |
| TITAN | Q4FY24 | 2024-03-29T17:47:00Z | 21 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 9980.96 | 9970.19 | -0.11% | yes | 10580.88 | +6.01% | no | no | yes |
| ETERNAL | Q4FY24 | 2024-04-03T17:47:00Z | 21 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 2439.92 | 2457.92 | +0.74% | yes | 2202.06 | -9.75% | no | no | yes |
| DMART | Q1FY25 | 2024-06-27T17:47:00Z | 24 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 12322.98 | 12138.01 | -1.50% | yes | 13170.44 | +6.88% | no | no | yes |
| TITAN | Q1FY25 | 2024-06-28T17:47:00Z | 24 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 10022.34 | 9803.00 | -2.19% | yes | 10431.07 | +4.08% | no | no | yes |
| ETERNAL | Q1FY25 | 2024-07-03T17:47:00Z | 24 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 2459.66 | 2404.07 | -2.26% | yes | 2182.07 | -11.29% | no | no | no |
| DMART | Q2FY25 | 2024-09-27T17:47:00Z | 27 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13933.30 | 13195.52 | -5.30% | no | 14477.69 | +3.91% | no | yes | yes |
| TITAN | Q2FY25 | 2024-09-28T17:47:00Z | 27 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 12412.78 | 11635.90 | -6.26% | no | 12530.07 | +0.94% | yes | yes | yes |
| ETERNAL | Q2FY25 | 2024-10-03T17:47:00Z | 27 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 2947.95 | 2771.21 | -6.00% | no | 2522.52 | -14.43% | no | no | no |
| DMART | Q3FY25 | 2024-12-28T17:47:00Z | 30 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 16084.26 | 16336.39 | +1.57% | yes | 17426.21 | +8.34% | no | no | no |
| TITAN | Q3FY25 | 2024-12-29T17:47:00Z | 30 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 15171.50 | 15395.90 | +1.48% | yes | 16072.63 | +5.94% | no | no | no |
| ETERNAL | Q3FY25 | 2025-01-03T17:47:00Z | 30 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 3260.42 | 3312.23 | +1.59% | yes | 2948.98 | -9.55% | no | no | yes |
| DMART | Q4FY25 | 2025-03-28T17:47:00Z | 33 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 14935.46 | 15143.13 | +1.39% | yes | 15881.50 | +6.33% | no | no | no |
| TITAN | Q4FY25 | 2025-03-29T17:47:00Z | 33 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 11648.16 | 11873.76 | +1.94% | yes | 12166.50 | +4.45% | no | no | no |
| ETERNAL | Q4FY25 | 2025-04-03T17:47:00Z | 33 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 3337.12 | 3410.82 | +2.21% | yes | 3023.18 | -9.41% | no | no | yes |
| DMART | Q1FY26 | 2025-06-27T17:47:00Z | 36 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13551.43 | 14292.22 | +5.47% | no | 15203.32 | +12.19% | no | no | no |
| TITAN | Q1FY26 | 2025-06-28T17:47:00Z | 36 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 11170.21 | 11904.30 | +6.57% | no | 12364.94 | +10.70% | no | no | no |
| ETERNAL | Q1FY26 | 2025-07-03T17:47:00Z | 36 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 3220.62 | 3431.76 | +6.56% | no | 3014.88 | -6.39% | no | yes | yes |
| DMART | Q2FY26 | 2025-09-27T17:47:00Z | 39 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 16489.23 | 15965.16 | -3.18% | no | 17231.84 | +4.50% | no | no | yes |
| TITAN | Q2FY26 | 2025-09-28T17:47:00Z | 39 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 15052.48 | 14530.55 | -3.47% | no | 15351.36 | +1.99% | yes | yes | yes |
| DMART | Q3FY26 | 2025-12-28T17:47:00Z | 41 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 19363.10 | 18379.06 | -5.08% | no | 20106.14 | +3.84% | no | yes | yes |
| TITAN | Q3FY26 | 2025-12-29T17:47:00Z | 41 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 18824.51 | 17698.71 | -5.98% | no | 18965.14 | +0.75% | yes | yes | yes |
| DMART | Q4FY26 | 2026-03-28T17:47:00Z | 43 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 16888.16 | 17355.08 | +2.76% | yes | 18335.49 | +8.57% | no | no | no |
| TITAN | Q4FY26 | 2026-03-29T17:47:00Z | 43 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13495.72 | 13877.50 | +2.83% | yes | 14299.84 | +5.96% | no | no | no |
| DMART | Q1FY27 | 2026-06-27T17:47:00Z | 45 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 15634.20 | 15684.59 | +0.32% | yes | 16089.80 | +2.91% | yes | no | no |
| TITAN | Q1FY27 | 2026-06-28T17:47:00Z | 45 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 13131.04 | 13276.61 | +1.11% | yes | 13262.54 | +1.00% | yes | yes | yes |
| DMART | Q2FY27 | 2026-09-27T17:47:00Z | 47 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 18119.27 | 19271.12 | +6.36% | no | 20027.03 | +10.53% | no | no | no |
| TITAN | Q2FY27 | 2026-09-28T17:47:00Z | 47 | 100 | gst_nat_yoy gst_state_yoy q_of_fy_2 q_of_fy_3 q_of_fy_4 break_in_window | 16795.29 | 18069.12 | +7.58% | no | 18282.03 | +8.85% | no | no | no |

### Skipped and excluded targets (SYNTHETIC)

| Company | Quarter | as_of (UTC) | Reason | Detail |
|---|---|---|---|---|
| DMART | Q1FY22 | 2021-06-27T17:47:00Z | missing_seed_quarter | Q1FY20, Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q1FY22 | 2021-06-28T17:47:00Z | missing_seed_quarter | Q1FY20, Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q1FY22 | 2021-07-03T17:47:00Z | missing_seed_quarter | Q1FY20, Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q2FY22 | 2021-09-27T17:47:00Z | missing_seed_quarter | Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q2FY22 | 2021-09-28T17:47:00Z | missing_seed_quarter | Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q2FY22 | 2021-10-03T17:47:00Z | missing_seed_quarter | Q2FY20, Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q3FY22 | 2021-12-28T17:47:00Z | missing_seed_quarter | Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q3FY22 | 2021-12-29T17:47:00Z | missing_seed_quarter | Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q3FY22 | 2022-01-03T17:47:00Z | missing_seed_quarter | Q3FY20, Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q4FY22 | 2022-03-28T17:47:00Z | missing_seed_quarter | Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q4FY22 | 2022-03-29T17:47:00Z | missing_seed_quarter | Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q4FY22 | 2022-04-03T17:47:00Z | missing_seed_quarter | Q4FY20, Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q1FY23 | 2022-06-27T17:47:00Z | missing_seed_quarter | Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q1FY23 | 2022-06-28T17:47:00Z | missing_seed_quarter | Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q1FY23 | 2022-07-03T17:47:00Z | missing_seed_quarter | Q1FY21, Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q2FY23 | 2022-09-27T17:47:00Z | missing_seed_quarter | Q2FY21, Q3FY21, Q4FY21 |
| TITAN | Q2FY23 | 2022-09-28T17:47:00Z | missing_seed_quarter | Q2FY21, Q3FY21, Q4FY21 |
| ETERNAL | Q2FY23 | 2022-10-03T17:47:00Z | missing_seed_quarter | Q2FY21, Q3FY21, Q4FY21 |
| DMART | Q3FY23 | 2022-12-28T17:47:00Z | missing_seed_quarter | Q3FY21, Q4FY21 |
| TITAN | Q3FY23 | 2022-12-29T17:47:00Z | missing_seed_quarter | Q3FY21, Q4FY21 |
| ETERNAL | Q3FY23 | 2023-01-03T17:47:00Z | missing_seed_quarter | Q3FY21, Q4FY21 |
| DMART | Q4FY23 | 2023-03-28T17:47:00Z | missing_seed_quarter | Q4FY21 |
| TITAN | Q4FY23 | 2023-03-29T17:47:00Z | missing_seed_quarter | Q4FY21 |
| ETERNAL | Q4FY23 | 2023-04-03T17:47:00Z | missing_seed_quarter | Q4FY21 |
| ETERNAL | Q2FY26 | 2025-10-03T17:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q2FY26/Q2FY25 touches the break |
| ETERNAL | Q3FY26 | 2026-01-03T17:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q3FY26/Q3FY25 touches the break |
| ETERNAL | Q4FY26 | 2026-04-03T17:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q4FY26/Q4FY25 touches the break |
| ETERNAL | Q1FY27 | 2026-07-03T17:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q1FY27/Q1FY26 touches the break |
| ETERNAL | Q2FY27 | 2026-10-03T17:47:00Z | excluded:eternal-blinkit-inventory | yoy pair Q2FY27/Q2FY26 touches the break |

### Metrics (SYNTHETIC)

| Scope | Baseline n | Baseline hits | Baseline hit rate | Baseline MAPE | Ridge n | Ridge hits | Ridge hit rate | Ridge MAPE | Ridge directional accuracy | Baseline directional |
|---|---|---|---|---|---|---|---|---|---|---|
| DMART | 14 | 8 | 57.14% | 2.85% | 14 | 1 | 7.14% | 7.37% | 42.86% (6 of 14 defined) | N/A |
| ETERNAL | 9 | 6 | 66.67% | 2.95% | 9 | 0 | 0.00% | 9.87% | 66.67% (6 of 9 defined) | N/A |
| TITAN | 14 | 8 | 57.14% | 3.32% | 14 | 4 | 28.57% | 5.04% | 57.14% (8 of 14 defined) | N/A |
| overall | 37 | 22 | 59.46% | 3.05% | 37 | 5 | 13.51% | 7.10% | 54.05% (20 of 37 defined) | N/A |

### Head-to-head count (SYNTHETIC harness validation)

SYNTHETIC harness validation: on 37 graded folds with a ridge point, ridge had the lower absolute error on 7 and the baseline had a lower or equal absolute error on 30. This is a count on invented data, not a performance claim; nothing about any real company follows from it.

### Notes (SYNTHETIC)

- Model hits use the baseline-only rule: CALLED IT when |error| <= 3% against the first-reported actual; the model has no 80% interval in this phase (P-08).
- Trends features are missing in every historical fold (P-05); the SYNTHETIC store has no Trends rows at all.
- Directional accuracy compares the sign of (ridge - baseline) with the sign of (actual - baseline); a fold where either difference is zero is undefined and left out. The baseline has no directional accuracy (N/A).
- n_train is the number of usable training rows of the fold; alpha is chosen per fold inside the training rows only (see the JSON for the inner errors).
