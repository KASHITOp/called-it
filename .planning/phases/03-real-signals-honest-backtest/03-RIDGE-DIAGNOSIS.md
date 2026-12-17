# Ridge v1 DMART overprediction: diagnosis (read-only, 2026-12-17)

Nothing was tuned or changed. The diagnosis script wrapped `RidgeGrowthModel.fit_predict` to
capture each fold's inputs on the scratch store (seed + verified history) and printed them.

## What ridge v1 is

- **Target:** YoY growth `rev(Q) / rev(Q-4) - 1`, labels read at the fold instant (first-reported).
- **Prediction:** `point = SQLY * (1 + predicted growth)` where SQLY is the same quarter last year.
- **Pooled:** one model for all three companies per fold; no company term.
- **Features that exist in every real fold:** `q_of_fy_2/3/4` and `break_in_window` only (GST and
  Trends have no point-in-time rows). Pipeline: median imputer, standardiser, Ridge with alpha
  chosen from {0.1, 1, 10, 100} by an inner expanding split.

## What the folds show (DMART)

| Fold | alpha | intercept | seasonal and break coefficients | predicted growth | actual YoY (approx.) |
|---|---|---|---|---|---|
| Q1FY26 | 100 | 0.416 | all within 0.002 of 0 | 0.413 | 0.163 |
| Q2FY26 | 100 | 0.408 | within 0.003 | 0.409 | 0.155 |
| Q3FY26 | 100 | 0.390 | within 0.011 | 0.371 | 0.133 |
| Q4FY26 | 100 | 0.380 | within 0.011 | 0.366 | 0.189 |
| Q1FY27 | 100 | 0.390 | within 0.008 | 0.376 | 0.149 |
| Q2FY27 | 100 | 0.377 | within 0.010 | 0.354 | 0.178 |

Training growth by company at Q1FY26 (n = 15): ETERNAL mean 0.69 (range 0.64 to 0.74, 7 rows),
DMART mean 0.17 (4 rows), TITAN mean 0.18 (4 rows). By Q2FY27 TITAN's mean is 0.31 (one 0.80 row,
Q4FY26, bullion-driven). The pooled mean is about 0.38 to 0.41, which is exactly the intercept.

## Classification

**Not a bug (a): target, scaling and availability are right, and the leakage audit passes.**
The fitted coefficients are about 0 at alpha 100 (the model correctly decides the seasonal dummies
carry nothing), so it predicts the pooled mean growth for every company. That mean is dominated by
Eternal's 64% to 74% growth, which reflects its quick-commerce scale-up, not anything about DMART.

**This is (b) in spirit but sharper than "FY23 post-COVID growth":** the training window starts at
Q2FY24 (a YoY label needs Q-4 first-reported, and history begins Q2FY23 for Eternal and Q1FY24
for the others), so FY23 post-COVID quarters are barely in training. The distorting regime is
Eternal's hyper-growth and Titan's bullion quarters inside a pooled, company-blind model. Per the
instruction for (b), the model was not changed. Ridge v2
(`docs/amendments/DRAFT-ridge-v2.md`) is the pre-registered redesign: baseline-residual target,
no intercept, only features with at least 8 real vintages.
