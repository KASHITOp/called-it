# Phase 3: Real Signals & Honest Backtest - Research

**Written:** 2026-12-11, inline by the orchestrator (the researcher subagent stalled; RUN-LOG D6).
**Inputs:** 03-CONTEXT.md (all PROVISIONAL), the code at `main` 4a9553e, two live probes.

## 1. GST source (live probes, 2026-12-11)

- `https://www.gst.gov.in/robots.txt` returns **404** (HTML "Not Found" page). Under RFC 9309,
  and under `calledit_data.collectors.robots` (`_NO_RESTRICTIONS = {http_404, http_410}`), that
  means no restrictions.
- `https://www.gst.gov.in/download/gststatistics` returns **200** (23 KB HTML). Its links point at
  a second host: `//tutorial.gst.gov.in/offlineutilities/gst_statistics/<file>`.
- `https://tutorial.gst.gov.in/robots.txt` returns **200**: `User-agent: * / Allow: /`.
- Files listed for the recent years: `statewise_GST_collection_2025-26.xlsx`,
  `statewise_GST_collection_2026-27.xlsx`, `GSTR-3B-2025-2026.xlsx`, `GSTR-1-...`,
  `Settlement-of-IGST-to-State-...`, `ewb-data-...`. **No `statewise_GST_collection_2024-25.xlsx`
  link was on the page** (FY2017-18 to 2020-21 and 2025-26 to 2026-27 are; the gap is the
  publisher's, recorded as such). No `Gross_Net_Tax_collection.xlsx` link was seen.
- **No `.xlsx` was downloaded in this run.** Downloading a file needs the owner's permission
  (RUN-LOG D7). The workbook layout (sheets, header rows, month columns, units) is therefore
  **not verified**. The parser is written against a declared layout contract (one row per state,
  month columns per component), it fails loudly on any other layout, and its tests use a
  fixture built in code and labelled SYNTHETIC. The first real parse is an owner step (BLOCKERS
  B-05). Nothing synthetic is ever written to the store as real data.

## 2. Store: no migration needed

- `observations.source_kind` and `availability_basis` are free TEXT in migration 0002; the
  allowed values are enforced in `calledit_data.store.writer` (`SOURCE_KINDS`,
  `OBSERVATION_BASES`) only. The insert-only triggers already cover every row.
- GST backfill rows: `availability_basis = "rule:date_eod_ist"`; `available_at` = 1st of M+1 at
  23:59:59 IST (the validator `event_early_bound` already enforces the EOD shape for that basis);
  `vintage = "first_reported"` for the first sighting, `"restated"` when a later file vintage
  changes a value; `source_ref` = file URL plus `#sha256=<file hash>`; new `source_kind`
  `"gst_statistics_xlsx"`.
- Trends CSV rows: `available_at` = the export instant from the manifest. The writer must reject a
  Trends row whose basis is not tied to that export time. Proposed: reuse basis
  `"exchange_timestamp"`? No: it means an exchange time. Add an observation-only basis
  `"export_time"` to `OBSERVATION_BASES` (code change, no migration) with source_kind
  `"trends_csv_export"`, and pin it with a writer test (basis and kind must go together, like
  `collector_fetch_time`).
- Series keys: `gst.national.total_ex_cess`, `gst.state.<CODE>.total_ex_cess` (monthly, INR
  crore), `trends.<slug-of-term>.IN` (weekly index 0-100). `collection_mode`: `"backfill_file"`
  for GST, `"manual_export"` for Trends.

## 3. Feature builder

- `nowcaster.features.build_features(company, quarter, reader) -> FeatureRow` reads only through
  the `PointInTimeReader` it is given (no engine, no SQL, no clock), mirroring `baseline.py`.
- Output is a frozen dataclass with Decimal or None values plus the obs ids used, and a canonical
  string; "byte-identical" in the invariance test means equal canonical strings.
- Invariance test (LEAK-05), hooked into `tests/leakage/` so `--reader=leaky-*` reaches it via the
  `reader_cls` fixture: build features at T on a store; then insert rows with
  `available_at == T`, `> T`, and (live mode) `ingested_at > T`, plus restated vintages of
  already-known months available at/after T; rebuild at T; the canonical strings must be equal.
  Every leaky reader admits at least one planted row and changes a feature, so each exits 1.

## 4. Walk-forward backtest

- `expanding_window_folds(targets, reveal_at_early, label_available_at, min_train)` already
  exists and is reveal-keyed. The harness passes `reveal_at_early = lock instant` per P-07
  (earliest plausible reveal minus 72h43m) so a fold's cutoff equals a live final lock.
- Per fold: build features for every training row at that row's own lock instant and for the
  target at the fold's instant, fit, predict growth, point = SQLY x (1 + growth), baseline via
  `compute_baseline` with a reader at the fold instant, grade both with the section 9 rule
  (|error| <= 3%, exactly 3% inside, Decimal compare).
- Leakage test: the harness records, per fold, the max `available_at` of every observation that
  fed any training feature or label; a test asserts each is `< fold.as_of`, and a deliberately
  wrong harness variant (labels read with `<=`) must fail it.
- **History limit:** the verified seed has 8 quarters per company (Q3FY25..Q2FY27; see
  `data/seed/quarterly_revenue.csv`). The baseline needs Q-8..Q-1, so the only quarter the
  baseline can compute is Q3FY27, the live quarter, which has not been reported yet. **Zero real folds.** The report
  must say so; the harness is proven on the synthetic fixture only.

## 5. Ridge (scikit-learn 1.9)

- `Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler()),
  ("ridge", Ridge(alpha=a))])`, fitted per fold on that fold's training rows only, so imputation
  and scaling statistics never see the target.
- Alpha from `{0.1, 1, 10, 100}` by an inner expanding split over the fold's training rows in
  reveal order (fit on the first k, score the k+1th, mean absolute error), ties to the larger
  alpha (more shrinkage, the conservative choice). Features with no non-missing value in the fold
  are dropped before the pipeline (SimpleImputer would otherwise drop them silently, changing
  column order).
- n per fold is reported; with n < 4 there is no fold (splitter `min_train`).

## 6. Validation map

| Req | Test | Command |
|---|---|---|
| DATA-02 | `tests/data/test_gst_parse.py`, `test_gst_store.py` | `uv run pytest tests/data -k gst` |
| DATA-03 | `tests/data/test_trends_seed.py` | `uv run pytest tests/data -k trends` |
| FEAT-01, LEAK-05 | `tests/leakage/test_feature_invariance.py` | `uv run pytest tests/leakage --reader=leaky-le` (exit 1) |
| BACK-01 | `tests/backtest/test_harness.py`, `tests/leakage/test_backtest_training_rows.py` | `uv run pytest tests/backtest tests/leakage` |
| BACK-02 | `tests/backtest/test_report.py` | `uv run nowcast backtest --out reports/` |
| FEAT-03 (draft) | doc only | n/a |
