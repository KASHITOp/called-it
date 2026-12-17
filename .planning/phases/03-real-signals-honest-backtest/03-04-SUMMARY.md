---
phase: 03-real-signals-honest-backtest
plan: "04"
subsystem: nowcaster
tags: [backtest, ridge, scikit-learn, report, synthetic, isolation]
status: complete

requires:
  - phase: 03-real-signals-honest-backtest
    provides: "03-01: scikit-learn==1.9.1 approval (RUN-LOG D10); 03-02: FEATURE_NAMES, build_features; 03-03: WalkForward, GrowthModel, BacktestReport, leakage_violations, synthetic_store"
provides:
  - "nowcaster.ridge: ALPHAS, RidgeGrowthModel, select_alpha, inner_mae, prepare, fit_ridge, make_pipeline"
  - "nowcaster.backtest_report: render_markdown, render_json, read_inventory, opening_line, head_to_head_text, zero_fold_statement"
  - "nowcast backtest --out DIR (ridge imported inside the command only)"
  - "reports/backtest-phase3.md and reports/backtest-phase3.json (labelled BACKTEST)"
affects: [phase 3 verification, the methodology page]

plan_head_before: c0d1e1033b8138ef12b78bd8d418bf834b3754a8
plan_head_after: ab8060ff979898c74e813ce39892c59251eb9fac
actuals:
  tokens: 64000   # chars/4 over the realised diff c0d1e10..ab8060f (256022 chars; about half of it is the committed JSON report)
  tasks: 3
  commits: 3      # git rev-list --count c0d1e10..ab8060f (task commits; the SUMMARY commit follows)

tech-stack:
  added:
    - "scikit-learn==1.9.1 (nowcaster package). The lock also gained numpy 2.5.5, scipy 1.18.1, joblib 1.6.0, threadpoolctl 3.8.0, narwhals 2.31.0 and cloudpickle 3.1.3 as transitive dependencies"
  patterns:
    - "scikit-learn is imported only by nowcaster.ridge, and nowcaster.ridge only inside the backtest command function, so the lock and every other command never load it"
    - "The inner alpha split fits the imputer and scaler once per training prefix and reuses them for every candidate alpha. These are the same steps the Pipeline runs, fitted on the same prefix only"
    - "The report text is derived from the reports and from a store inventory read through a backtest-mode reader. Only the zero-fold opening sentence is fixed text, and it is used only when every company has 0 graded real rows"

key-files:
  created:
    - nowcaster/src/nowcaster/ridge.py
    - nowcaster/src/nowcaster/backtest_report.py
    - tests/backtest/ridge_helpers.py
    - tests/backtest/test_ridge.py
    - tests/backtest/test_report.py
    - reports/backtest-phase3.md
    - reports/backtest-phase3.json
  modified:
    - nowcaster/pyproject.toml
    - uv.lock
    - nowcaster/src/nowcaster/cli.py
    - tests/backtest/test_isolation.py

key-decisions:
  - "Owner addendum replaces the P-11 verdict with a neutral SYNTHETIC head-to-head count. There is no win language anywhere in the markdown, and a test enforces this"
  - "The report opens with the real fold count, derived from the data. With 0 real folds it is the owner's exact sentence"
  - "When fewer than three training rows leave nothing to score in the inner split, the largest alpha (strongest shrinkage) is used. This never happens with min_train=4"
  - "The inner split shares the preprocessing across alphas per prefix, for speed (88 s to 33 s on the SYNTHETIC run). The final per-fold fit is the full sklearn Pipeline"

requirements-completed: [BACK-01, BACK-02]

duration: about 2h wall clock, including a usage-limit interruption during the gates
completed: 2026-12-13
---

# Phase 3 Plan 04: Ridge in the Harness and the Honest BACKTEST Report Summary

**A ridge model (median imputer, scaler, ridge) is fitted and tuned strictly inside each walk-forward fold, and `nowcast backtest` writes `reports/backtest-phase3.md` and `.json`. The real verified seed gives 0 folds per company, so ridge is NOT evaluated on real data. Every performance number in the report is SYNTHETIC harness validation, given as a neutral count with no verdict. Neither ridge nor scikit-learn is reachable from the lock, any other command or any workflow.**

## What was built

- **Dependency:** `scikit-learn==1.9.1`, pinned in `nowcaster/pyproject.toml` under RUN-LOG D10 (also recorded in 03-01-SUMMARY). The precondition was checked before the install.
- **`nowcaster/src/nowcaster/ridge.py`** provides `RidgeGrowthModel(alphas=ALPHAS)` with `ALPHAS = (0.1, 1, 10, 100)`. Inside `fit_predict`, it:
  - puts the training rows in lock order (own lock instant, then ticker and quarter);
  - converts features to floats only here, at the sklearn boundary, with missing values as NaN;
  - drops any feature that has no value in the fold and lists it in the metadata;
  - chooses alpha with an inner expanding split: for k = 2..n-1 it fits on rows[:k] and scores row k by absolute error in Decimal. The lowest mean absolute error wins, and an exact tie goes to the larger alpha;
  - fits `Pipeline(SimpleImputer(median, keep_empty_features=False), StandardScaler, Ridge(alpha))` on the fold's training rows;
  - returns `Decimal(repr(float))`.

  The metadata records alpha, the rule, n_train, the number of inner rows scored, the features used and dropped, and the inner MAE per alpha. No state survives between calls.
- **`nowcaster/src/nowcaster/backtest_report.py`** provides `render_markdown(real, synthetic, inventory)` and `render_json(...)`. The JSON uses sorted keys, two-space indent, ASCII and Decimals as strings. Every row, skipped target and fold audit carries `label: BACKTEST` and its `data_kind`. `read_inventory` reads the revenue quarters per company and the GST and Trends series availability at the horizon, through a backtest-mode reader.
- **`nowcast backtest --out DIR`** (default `reports`):
  - It imports `backtest_report`, `backtest`, `ridge` and `synthetic` inside the function only.
  - It refuses a missing local SQLite file with exit 1 and creates nothing.
  - A store failure exits 5, and the message gives the exception class name only.
  - It runs WalkForward with ridge twice. The REAL run reads the configured store at `now_utc()`. The SYNTHETIC run reads `synthetic_store()` at the fixed `SYNTHETIC_HORIZON` of 2026-12-12T00:00:00Z.
  - If either run has leakage violations it refuses with exit 1 and writes nothing. Otherwise it writes both files with LF endings.

## The real data result (zero-fold sentence, quoted from the real section)

> No historical quarter can be backtested: the baseline needs the verified quarters Q-8..Q-1 plus a reported actual for Q, and the verified seed (8 quarters per company, Q3FY25..Q2FY27) is too short.

All 24 real targets are listed as skipped with `missing_seed_quarter`. The scratch store holds no GST rows and no Trends rows: "none visible at the horizon (8 series checked)" and "(7 series checked)".

## The SYNTHETIC head-to-head (replaces the P-11 verdict, per the owner addendum)

> SYNTHETIC harness validation: on 37 graded folds with a ridge point, ridge had the lower absolute error on 7 and the baseline had a lower or equal absolute error on 30. This is a count on invented data, not a performance claim; nothing about any real company follows from it.

For orientation only, the SYNTHETIC metrics overall were:
- baseline: n 37, hit rate 59.46%, MAPE 3.05%;
- ridge: n 37, hit rate 13.51%, MAPE 7.10%, directional accuracy 54.05% (20 of 37 defined).

The inner split chose alpha 100 in every SYNTHETIC fold. Leakage audit: 0 of 37 folds flagged. All of these numbers describe the invented fixture, not any company.

## First lines of reports/backtest-phase3.md

```
# Backtest (Phase 3): BACKTEST results, not live calls

Real seed: 0 folds per company. Ridge is NOT evaluated on real data. All performance numbers below are SYNTHETIC harness validation only.
```

The next section ("What can and cannot be evaluated") makes two statements:
- Trends contributes nothing to the backtest (P-04, P-05), so any evaluated model is the baseline plus GST features only.
- GST history backfilled from the current GSTN files is not point-in-time, citing `03-DATA-GAP.md`. GST features in historical real folds would be lookahead, and the SYNTHETIC proof does not have this problem because its data carries its own availability.

## How the committed report was generated

All commands were run from a fresh temp directory, never from the repository root, so no `.env` was in the working directory. The environment was:
- `DATABASE_URL=sqlite:///<tmp>/phase3.db`
- `CALLEDIT_ENV=dev`
- `CALLEDIT_UNIVERSE_PATH=<repo>/config/universe.toml`

The commands were:
1. `uv run alembic -c <repo>/alembic.ini upgrade head`
2. `uv run nowcast seed load --csv <repo>/data/seed/quarterly_revenue.csv`: 24 rows, 24 observations and 40 reveal events inserted.
3. `uv run nowcast backtest --out <repo>/reports`: real 0 graded and 24 skipped; synthetic 37 graded and 29 skipped.

The configured database was never touched, and there were no downloads.

## Task Commits

1. **Task 1, tracer:** `a9f791a` feat(03-04): ridge tracer through the harness; nowcast backtest writes the BACKTEST report files
2. **Task 2, alpha selection and report rules:** `ee5f1bf` feat(03-04): alpha by inner expanding split (ties to the larger), empty features dropped, n per fold, neutral head-to-head count
3. **Task 3, honest text, isolation proof and committed reports:** `ab8060f` test(03-04): honest report text, not-wired proof; commit reports/backtest-phase3 (zero real folds, SYNTHETIC proof)

## Verification

All runs used `TEST_DATABASE_URL=` (SQLite only); CI covers the Postgres variants.

**Task gates:**
- Task 1, `tests/backtest/test_report.py`: 5 passed, 1 skipped. The tracer gate is automated-only and was re-run before expanding.
- Task 2, test_ridge plus test_report: 24 passed, 5 skipped.
- Task 3, `tests/backtest -m "not postgres"`: 58 passed.
- `tests/backtest/test_isolation.py`: 6 passed, 1 skipped.

**Acceptance checks:**
- `grep -c migrated_db tests/backtest/test_report.py` returns 3 or more.
- `nowcast backtest --help` exits 0 and lists `--out`.
- `grep -c "scikit-learn==1.9.1" nowcaster/pyproject.toml` returns 1.
- `grep -c "keep_empty_features=True" ridge.py` returns 0.
- In `reports/backtest-phase3.md`, `SYNTHETIC - NOT REAL DATA` appears 1 time and "no historical quarter can be backtested" appears 1 time. A case-insensitive grep for "beats the baseline", "ridge beats" and whole-word "wins" or "win" finds 0.
- The JSON assertion (`label == BACKTEST`, `synthetic_proof.data_kind == SYNTHETIC`) exits 0.
- The workflow grep for `ridge|backtest` over `.github/workflows/*.yml` finds 0 in every file.

**Leakage suite:** `uv run pytest tests/leakage -q -m "not postgres" -p no:randomly --hypothesis-profile=ci --reader=R`, re-run after the interruption with the exit code captured per run:

| reader | result | exit |
|---|---|---|
| correct | 167 passed | 0 |
| leaky-le | 14 failed, 153 passed | 1 |
| leaky-nofilter | 21 failed, 146 passed | 1 |
| leaky-period | 20 failed, 147 passed | 1 |
| leaky-ingested | 7 failed, 160 passed | 1 |

These are identical to the 03-03 results.

**Full suite:** `TEST_DATABASE_URL= uv run pytest -q -m "not slow" -p no:randomly` gave **1862 passed, 461 skipped, 7 deselected** in 502 s, exit 0. The 03-03 run gave 1834 passed and 454 skipped; the extra skips are the Postgres variants of the new tests.

**Other gates:**
- `uv run ruff check .`: clean.
- `git diff --exit-code 4a9553e -- ledger PREREGISTRATION.md config/universe.toml`: exit 0.
- LF only: the plan's CRLF check over every changed source, test and report file prints `CRLF: []`.

**Not run:** `tests/meta` (slow) and the Postgres variants. No change in this plan touches `tests/meta`, and CI runs the Postgres variants.

## Decisions taken unattended

No human checkpoint came up. The precondition (approval recorded in 03-01-SUMMARY / RUN-LOG D10) was met. The tracer gate is automated-only and passed. Where the plan left a point open, I took the conservative reading:

- **Owner addendum over the plan:** no P-11 verdict sentence. The head-to-head is a neutral count, with zero folds handled explicitly. Tests check that "beats the baseline", "ridge beats" and win words never appear in the markdown, including when the SYNTHETIC count favours ridge.
- **Fewer than three training rows:** nothing can be scored, so the largest alpha is used. This is unreachable with min_train=4 and is documented in the module.
- **JSON field names avoid "beat":** `lower_abs_error_than_baseline` and `head_to_head_model_lower_abs_error`.
- **Real section when zero folds have mixed causes:** the specific "seed too short" sentence is used only when every skipped real target has `missing_seed_quarter`. Otherwise a generic zero-fold sentence lists the reasons.
- **Generation from a temp working directory:** this keeps any `.env` out of reach, a stricter reading of "never read .env".

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Inner alpha split too slow with a full Pipeline per (prefix, alpha)**
- **Found during:** Task 2
- **Issue:**
  - The full SYNTHETIC run took more than 3 minutes.
  - `SimpleImputer` attempts a failing `import pandas` on every call. pandas is not installed, so each attempt scans sys.path, which is slow on Windows.
  - A single imputer transform therefore cost about 8 ms.
- **Fix:**
  - `prepare()` fits the imputer and scaler once per training prefix.
  - The scored row is transformed once, and one `Ridge` is fitted per alpha on the transformed prefix.
  - These are the same steps `Pipeline.fit` runs, fitted on the prefix only.
  - The final per-fold fit is still `make_pipeline(alpha).fit(...)`.
- **Result:** 33 s for the full SYNTHETIC run.
- **Commit:** ee5f1bf

**2. [Rule 1 - Bug] `|` inside markdown table cells**
- **Found during:** Task 1 smoke run
- **Issue:** Skipped-target details join quarters with `|`, which broke the tables.
- **Fix:** Table cells render `|` as `, `.
- **Commit:** ee5f1bf (folded into the Task 2 commit)

### Interface deviation

`render_markdown` and `render_json` take a third argument, `inventory`. The real section must report revenue quarters and GST/Trends availability "read from the store", and `BacktestReport` does not carry them.

### Process

- **Report module code landed early.** `backtest_report.py` was written almost whole in Task 1, including the Task 3 text, so Task 3's commit carries its tests and the generated reports. Task 1 also put the ridge tracer test in `test_report.py`, the only test file Task 1 lists.
- **Two extra test helpers.** `tests/backtest/ridge_helpers.py` (hand-built rows plus a small DMART-only SYNTHETIC ridge run) was added beyond `files_modified`. `test_isolation.py` was extended as planned, and it also probes `nowcaster.ridge` and `nowcaster.backtest_report` for ledger imports.
- **No ledger file in the git dir from before this run.** One was written at the first commit; `plan_head_before` is c0d1e10, as instructed.

STATE.md, ROADMAP.md and REQUIREMENTS.md were not edited, on the coordinator's instruction.

## Known limits

- **Zero real folds** until the seed holds older verified quarters (B-04, 03-DATA-GAP.md). Even then, GST features in historical folds would be lookahead unless first-published values are reconstructed.
- **Real horizon:** the committed report's real section uses the run instant as its horizon (2026-12-12T19:07:35Z), so regenerating it changes that line and the as-of context. The SYNTHETIC section is fixed.
- **Runtime:** a full `nowcast backtest` takes about 35-70 s, mostly the inner alpha split on the SYNTHETIC store.

## Threat Flags

None beyond the plan's threat model. The command reads the configured store and builds its own in-memory SYNTHETIC store; the only files it writes are the two reports under `--out`. It adds no network, auth or ledger surface.

## Self-Check: PASSED

- Created files exist: `nowcaster/src/nowcaster/ridge.py`, `nowcaster/src/nowcaster/backtest_report.py`, `tests/backtest/ridge_helpers.py`, `tests/backtest/test_ridge.py`, `tests/backtest/test_report.py`, `reports/backtest-phase3.md`, `reports/backtest-phase3.json`.
- Commits a9f791a, ee5f1bf and ab8060f are ancestors of HEAD.
