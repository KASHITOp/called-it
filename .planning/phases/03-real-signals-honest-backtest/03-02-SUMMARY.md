---
phase: 03-real-signals-honest-backtest
plan: "02"
subsystem: nowcaster
tags: [features, point-in-time, leakage, gst, google-trends, cli]
status: complete

requires:
  - phase: 03-real-signals-honest-backtest
    provides: "03-01: series_keys (gst_national_key, gst_state_key, trends_key, series_meta), GST rows at rule:date_eod_ist, Trends rows at export_time"
provides:
  - "nowcaster.features: FEATURE_SCHEME calledit-features-v1, FEATURE_NAMES, FeatureValue, FeatureRow (values, obs ids, max_input_available_at, canonical, sha256), build_features, breaks_touching"
  - "nowcast features --ticker T --as-of A [--quarter Q] [--mode backtest|live] (read-only)"
  - "tests/leakage/feature_helpers.py: SYNTHETIC GST and Trends planting through the production writer, Core counts"
  - "tests/leakage/test_feature_invariance.py: LEAK-05 invariance, reached by every --reader variant"
affects: [03-03 walk-forward backtest, 03-04 ridge]

plan_head_before: f180fdf
plan_head_after: d02d79f
actuals:
  tokens: 15200   # chars/4 over the realised code and test diff (60692 chars)
  tasks: 3
  commits: 3      # git rev-list --count f180fdf..d02d79f (task commits; the SUMMARY commit follows)

tech-stack:
  added: []
  patterns:
    - "Feature builder mirrors baseline.py: reads only through the injected PointInTimeReader, no SQL, no clock, Decimal prec 28 ROUND_HALF_EVEN"
    - "Horizon matching by pairs: a period counts only when both it and its year-earlier twin are visible at as_of"
    - "Trends one-export rule: per term, only rows sharing the source_ref of the newest visible row"

key-files:
  created:
    - nowcaster/src/nowcaster/features.py
    - tests/leakage/feature_helpers.py
    - tests/leakage/test_feature_invariance.py
    - tests/nowcaster/test_features.py
    - tests/nowcaster/test_features_cli.py
  modified:
    - nowcaster/src/nowcaster/cli.py
    - tests/leakage/test_no_ambient_clock.py

key-decisions:
  - "A Trends week is a row whose period_date (the week's first day) falls inside the quarter; its base is the row 364 days earlier in the same export"
  - "break_in_window: a date break counts when effective is in (start of Q-4, end of Q]; a quarter-range break counts when it overlaps Q-4..Q (a side inside it or a pair straddling it), matching the baseline's D-06 rule"
  - "A tied vintage makes gst_nat_yoy or gst_state_yoy missing (note tied_available_at); for Trends it skips that term"
  - "Every row the reader returns is checked to be a Decimal, not only the rows used, so a float anywhere raises TypeError"
  - "Dummies and the break flag are Decimal 0 or 1, printed with 6 dp like the ratios"

requirements-completed: [FEAT-01, LEAK-05]

duration: about 2h wall clock, interrupted once by a usage limit
completed: 2026-12-12
---

# Phase 3 Plan 02: Point-in-Time Feature Builder Summary

**`build_features` turns the store into the seven P-06 features for one company-quarter at an explicit `as_of`: national and state GST YoY over horizon-matched month pairs, one-export Trends YoY, three quarter dummies and a break flag. Each value carries its source obs ids and a note. The builder reads only through the injected PointInTimeReader and gives a byte-stable canonical string and SHA-256. A LEAK-05 invariance test fails under every leaky reader.**

## What was built

- `nowcaster/src/nowcaster/features.py`:
  - **gst_nat_yoy:** pairs each month of the quarter (period_date = month end) with the same month a year earlier. Only pairs with both sides visible count, so a partial quarter is compared with the same partial window (LEAK-05). The value is sum(current) / sum(base) - 1 in Decimal.
  - **gst_state_yoy:** the same over the configured `gst_states`. A month counts only when every state has both sides, and the lineage lists every state row used.
  - **trends_yoy:** for each term, uses only the export of the newest visible row (P-05: each export is rescaled per request). A term with no week pair in that export is skipped, and the note names it.
  - **q_of_fy_2/3/4:** seasonality dummies.
  - **break_in_window:** computed from the configured breaks; the note names the break ids.
  - **Missing values:** a feature that cannot be computed is `None` in code and `missing` in the canonical string. A non-positive base sum is missing, never divided.
  - **Input checks:** `as_of` must be a whole second (UTC is already enforced by the reader).
- `nowcast features`:
  - `--as-of` takes `YYYY-MM-DD`, read as 00:00:00 IST of that date, or an ISO-8601 instant with an offset.
  - The default quarter is the one containing the IST date of `as_of`; `--quarter` overrides it. `--mode` is `backtest` (default) or `live`.
  - Output: one line per feature, `NAME value=V obs=IDS note=N`, then `max_input_available_at` and `features_sha256`.
  - Exit 2 on an unknown or disabled ticker, a naive or sub-second instant, a bad quarter or a bad mode. Exit 1 when there is no store; a missing SQLite file is never created and the DATABASE_URL is never printed.
- `features.py` is now in the read-path bypass scan in `tests/leakage/test_no_ambient_clock.py`.

Sample output on a scratch SQLite store with SYNTHETIC rows (national and state GST Oct 2025..Nov 2026, one DMart Trends export dated 3 Dec 2026 EOD IST):

```
$ nowcast features --ticker DMART --as-of 2026-12-01
as_of: 2026-11-30T18:30:00Z (2026-12-01 00:00:00 IST)
gst_nat_yoy value=0.080000 obs=1|13 note=months=2026-10
gst_state_yoy value=0.060000 obs=15|27|29|41|43|55|57|69 note=states=MH|GJ|TG|KA months=2026-10
trends_yoy value=missing obs=none note=no_term_with_a_week_pair skipped=dmart:no_export|dmart_ready:no_export
q_of_fy_3 value=1.000000 obs=none note=Q3
break_in_window value=0.000000 obs=none note=breaks=none
features_sha256: 2b0b02c5a317fe6b177effa1696732958c710da10eee3d770aa84f73f27848ea

$ nowcast features --ticker DMART --as-of 2026-12-05T23:59:59+05:30
gst_nat_yoy value=0.079734 obs=1|2|13|14 note=months=2026-10|2026-11
trends_yoy value=0.100000 obs=72|...|132 note=terms=dmart:9 skipped=dmart_ready:no_export
```

November 2026 GST is published on 1 Dec 23:59:59 IST, so it is not known at 1 Dec 00:00 IST. The Trends export is dated 3 Dec, so Trends is missing at 1 Dec.

## Task Commits

1. **Task 1: tracer:** `db19ea5` feat(03-02): nowcast features tracer (gst_nat_yoy and seasonality dummies)
2. **Task 2: full P-06 set:** `9fe1977` feat(03-02): full P-06 feature set (state GST, one-export Trends, break flag)
3. **Task 3: LEAK-05 invariance:** `d02d79f` test(03-02): LEAK-05 feature invariance under planted rows, wired to reader_cls

## Verification

All runs used `TEST_DATABASE_URL=` (SQLite only); CI covers the Postgres variants.

- Task 1 gate, `tests/nowcaster/test_features_cli.py`: 14 passed, 13 skipped (Postgres).
- Task 2 gate, test_features, test_features_cli and test_no_ambient_clock: 57 passed, 27 skipped (Postgres).
- Task 3 gate, `tests/leakage/test_feature_invariance.py -m "not postgres"`: correct reader 4 passed (exit 0). leaky-le, leaky-nofilter and leaky-period each failed 2 (exit 1); leaky-ingested failed 1, the live case (exit 1). Every failure is the assertion "a row not knowable at as_of changed a feature".
- Whole leakage suite, `uv run pytest tests/leakage -q -m "not postgres" --hypothesis-profile=ci --reader=R`:

  | reader | result | exit |
  |---|---|---|
  | correct | 163 passed | 0 |
  | leaky-le | 13 failed, 150 passed | 1 |
  | leaky-nofilter | 20 failed, 143 passed | 1 |
  | leaky-period | 19 failed, 144 passed | 1 |
  | leaky-ingested | 7 failed, 156 passed | 1 |

- `uv run pytest tests/meta -q`: 7 passed in 117 s (each leaky reader exits 1 and the correct reader exits 0, inside the 170 s per-run timeout).
- Full suite, `uv run pytest -q -m "not postgres" --ignore=tests/meta` (tests/meta run separately, above): **1800 passed, 1 skipped**, 440 deselected (the Postgres variants), in 318 s, exit 0.
- `uv run ruff check .`: clean. `git diff --exit-code 4a9553e -- ledger PREREGISTRATION.md config/universe.toml`: exit 0.
- LF only: no CR byte in any file this plan touched.
- Acceptance greps: `migrated_db` appears in test_features_cli.py, `features.py` in test_no_ambient_clock.py (4 lines), and `exec_driver_sql|sa.text` appears 0 times in test_features.py and test_feature_invariance.py.

## Decisions taken unattended

- No human checkpoint came up. The Task 1 tracer gate is automated-only, so it was handled by re-running its `<verify>` command, which passed.
- The plan leaves four points open; I took the conservative reading each time, as listed in key-decisions:
  - **Trends week membership:** a week belongs to the quarter if its first day does.
  - **Break windows:** a date break uses a half-open window that excludes the start of Q-4, as the plan states. A quarter-range break counts on overlap, which includes a straddling pair, as in the baseline.
  - **Tied vintages:** a tie makes the GST features missing, and skips the term for Trends.
  - **Decimal check:** every row read is checked, not only the rows used.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Correctness] Decimal check on every row read, not only the rows used**
- **Found during:** Task 2 (the float test for Trends at first passed silently because the stub rows did not form a pair)
- **Fix:** `_series()` wraps `reader.series()` and refuses any non-Decimal value. The test stub now gives both rows one export ref, so the Trends path is really exercised.
- **Files modified:** nowcaster/src/nowcaster/features.py, tests/nowcaster/test_features.py
- **Commit:** 9fe1977

**2. [Process] No plan-ledger file in the git dir**
- The worktree sandbox refuses writes into the shared `.git/worktrees/...` directory, so `plan_head_before` is recorded here directly as the base commit `f180fdf`. `commits` was counted with `git rev-list --count f180fdf..d02d79f` = 3.

Otherwise the plan was executed as written. STATE.md, ROADMAP.md and REQUIREMENTS.md were not edited, on the coordinator's instruction.

## Known limits

- The features are not wired into the lock or the ledger; 03-03 and 03-04 consume them.
- The `gst_states` are the provisional ones in `config/universe.toml` and are used as configured. Re-deriving them is an owner amendment (PREREGISTRATION section 7).
- Trends will be missing in every historical fold, by design (P-05). No real Trends export or GST workbook is loaded, and the GST layout contract is still unverified (B-05).
- `max_input_available_at` is a FeatureRow field but is not in the canonical string. The canonical string follows the plan's field list, and the obs ids already pin the inputs.

## Threat Flags

None beyond the plan's threat model. `nowcast features` is a new read-only CLI path. It goes through `_open_store`, which never creates a file, and prints only class names on errors.

## Self-Check: PASSED

- All created files exist. Commits db19ea5, 9fe1977 and d02d79f are ancestors of HEAD.
