---
phase: 03-real-signals-honest-backtest
plan: "01"
subsystem: data
tags: [gst, google-trends, openpyxl, point-in-time, collectors, cli]
status: complete

requires:
  - phase: 02-the-record-runs-itself
    provides: "collector HTTP door (allow-list, robots gate, byte cap, no 4xx retry), insert-only writer, collector_runs log, live-write guard, collect.yml"
provides:
  - "nowcast collect gst: GSTN state-wise workbooks, ex-cess national and state monthly series, P-03 availability, SHA-256 file vintages, restatements as new rows"
  - "nowcast collect trends: manual Trends CSV exports available at their export instant (basis export_time)"
  - "series_keys: pure key builders for GST and Trends"
  - "data/SOURCES.md and the GST / Trends seed READMEs and empty manifests"
  - "collect.yml runs nowcast collect gst after the forward collection (branch phase-3, not dispatched)"
affects: [03-02 feature builder, 03-03 walk-forward backtest, 03-04 ridge (scikit-learn approval recorded here)]

plan_head_before: 07564db2aca99df61faff9be484ef691d5a4b005
plan_head_after: de06cddb103db569a0bd3ad2e9d37649cdf9a5fd
actuals:
  tokens: 34000   # chars/4 over the realized diff ignoring the CRLF->LF churn (about 56000 with it)
  tasks: 4        # Task 1 resolved by RUN-LOG D10, Tasks 2-4 executed
  commits: 3      # git rev-list --count 07564db..de06cdd (task commits; the SUMMARY commit follows)

tech-stack:
  added: ["openpyxl==3.1.5 (calledit-data)"]
  patterns:
    - "File collectors: verify SHA-256 before parse, one transaction per file (rows + one collector_runs row), fixed error codes, zero rows on any contract failure"
    - "Observation-only bases paired with one source kind in both directions (collector_fetch_time/forward_collected, export_time/trends_csv_export); gst_statistics_xlsx requires rule:date_eod_ist"
    - "Declared, unverified layout contracts named in code (gst-statewise-1) and proven only on SYNTHETIC fixtures built in code"

key-files:
  created:
    - data/src/calledit_data/series_keys.py
    - data/src/calledit_data/collectors/gst.py
    - data/src/calledit_data/collectors/trends.py
    - tests/fixtures/gst_workbook_SYNTHETIC.py
    - tests/fixtures/trends_csv_SYNTHETIC.py
    - tests/data/test_gst_parse.py
    - tests/data/test_gst_store.py
    - tests/data/test_trends_seed.py
    - data/SOURCES.md
    - data/seed/gst/README.md
    - data/seed/gst/MANIFEST.toml
    - data/seed/trends/README.md
    - data/seed/trends/manifest.toml
  modified:
    - data/pyproject.toml
    - uv.lock
    - data/src/calledit_data/collectors/http.py
    - data/src/calledit_data/collectors/sources.py
    - data/src/calledit_data/store/writer.py
    - data/src/calledit_data/calendar/reveal.py
    - config/sources.toml
    - nowcaster/src/nowcaster/cli.py
    - tests/data/test_collectors_http.py
    - tests/data/test_forward_store.py
    - .github/workflows/collect.yml
    - tests/scripts/test_collect_workflow.py
    - .gitattributes

key-decisions:
  - "Task 1 package checkpoint resolved by RUN-LOG D10: openpyxl==3.1.5 and scikit-learn==1.9.1 approved (both named in .claude/CLAUDE.md, verified on PyPI 2026-12-11); 03-04 may pin scikit-learn under this approval"
  - "GST vintage rule: compare against the latest stored claim at the first-report instant; equal means skip, different means a restated row at EOD IST of max(M+1-01, fetch date) unless that value is already the latest claim there"
  - "GST state codes follow ISO 3166-2:IN (TG Telangana, UT Uttarakhand, CT Chhattisgarh, OD Odisha, DH Dadra-Nagar Haveli-Daman-Diu)"
  - "A GST 401/403/429 or robots refusal is unavailable (exit 0), never retried or worked around (P-01)"
  - "Trends source_ref is always data/seed/trends/FILE#sha256=HEX (the canonical location), even when --seed-dir points elsewhere"

requirements-completed: [DATA-02, DATA-03, DATA-09]

duration: about 6h wall clock including a network outage and long test runs
completed: 2026-12-12
---

# Phase 3 Plan 01: Real Signals, Store Side Summary

**GSTN state-wise GST (CGST+SGST+IGST, cess excluded) and manual Google Trends exports now enter the store with publication-time or export-time `available_at`, `ingested_at`, SHA-256-keyed file vintages and counted gaps. Both are proven only on SYNTHETIC inputs built in code. No real workbook or export was downloaded or loaded.**

## Task 1: package checkpoint (resolved, not re-asked)

The run was unattended and the coordinator resolved this checkpoint before the run. The approval is recorded in `.planning/RUN-LOG-2026-12-11.md`, decision D10, quoted:

> 03-01 Task 1 asks a person to approve openpyxl 3.1.5 and scikit-learn 1.9.1. Both are named in `.claude/CLAUDE.md` (Technology Stack, "User-fixed" for scikit-learn; openpyxl as the GSTN `.xlsx` engine), so the run treats that file as the approval and does not stop. PyPI check on 2026-12-11: `openpyxl 3.1.5` (source foss.heptapod.net/openpyxl/openpyxl, uploaded 2024-06-28, requires-python >=3.8); `scikit-learn 1.9.1` (uploaded 2026-09-10, requires-python >=3.11). Exact pins, branch `phase-3` only.

Result: **approved (both)**. This plan pinned only `openpyxl==3.1.5` (`uv add --package calledit-data`). Plan 03-04 may pin `scikit-learn==1.9.1` under the same approval. No owner reply was obtained in this run; the approval is D10 as quoted.

## Accomplishments

- `nowcast collect gst` fetches each configured workbook from `tutorial.gst.gov.in` through the existing HTTP stack, checking robots first. It applies size guards and a zip-inflation guard before openpyxl, then the declared contract `gst-statewise-1`. It stores national and per-state monthly ex-cess totals with `rule:date_eod_ist` availability: `--backfill` uses M+1-01 EOD IST; live mode uses the later of that date and the fetch date. A changed month becomes a `restated` row, and every file writes one `collector_runs` row. `--from-dir` reads a SHA-256 manifest instead of the network.
- `nowcast collect trends` loads `data/seed/trends/manifest.toml` exports at `exported_at`, using the new observation-only basis `export_time` paired with `trends_csv_export`. A `<1` cell is a counted gap. Refusals write zero rows. A monthly export gets a hint to use a window of 5 years or less.
- `collect` takes an optional KIND (`gst`, `trends`). Options that do not fit the KIND exit 2 with a fixed message. The live-write guard, exit codes and error text that names only the exception class are unchanged.
- `collect.yml` runs `nowcast collect gst` between `--forward` and `runs`. The step exits with the first non-zero code of the three.
- `data/SOURCES.md` has six source sections with terms status, availability basis, fallback and known gaps. The GST and Trends seed READMEs give the exact manual steps; their manifests start empty.

## Task Commits

1. **Task 1: package checkpoint**: no commit (resolved by RUN-LOG D10)
2. **Task 2: GST tracer**: `4cc3f33` feat(03-01): nowcast collect gst
3. **Task 3: Trends loader**: `177f6c6` feat(03-01): nowcast collect trends
4. **Task 4: workflow, seeds, SOURCES**: `de06cdd` docs(03-01): collect.yml GST step, seed READMEs and manifests, data/SOURCES.md

## Verification

- Task 2 gate: test_gst_parse, test_gst_store, test_collectors_http, test_collect_cli and leakage/test_no_ambient_clock: 123 passed (SQLite). Full `tests/data` plus test_layout: 473 passed.
- Task 3 gate: test_trends_seed, test_forward_store and test_store: 92 passed. tests/leakage with test_gst_store and test_collect_cli: 202 passed.
- Task 4 gate: `tests/scripts`: 606 passed, 1 skipped.
- Final: `TEST_DATABASE_URL= uv run pytest -q -m "not slow" -p no:randomly tests/data tests/leakage`: **647 passed, 254 skipped** (the skips are the Postgres variants; CI covers them).
- `uv run ruff check .`: clean. `git diff --exit-code 4a9553e -- ledger PREREGISTRATION.md config/universe.toml`: exit 0.
- `grep -v '^\s*#' collect.yml | grep -c "nowcast collect gst"` = 1; `grep -ciE "ridge|backtest" collect.yml` = 0; `grep -c "^## " data/SOURCES.md` = 6.
- `uv run nowcast collect trends` against a migrated scratch SQLite store (CALLEDIT_ENV=dev) printed `trends: no exports in the manifest` and exited 0. `collect gst --from-dir data/seed/gst --backfill` printed `gst: no files in the manifest` and exited 0.
- LF only: no CR byte in any file this plan changed (`uv.lock` included).
- Not run locally: the Postgres variants (TEST_DATABASE_URL was empty because local Postgres DNS is flaky). CI runs them.

## Decisions taken unattended

- Task 1 was resolved by RUN-LOG D10, as above. No other human checkpoint came up.
- The plan put `trends_csv_export` into SOURCE_KINDS in Task 2. It was added in Task 3 together with its basis pairing, so no commit ever allowed the kind without the pairing.
- `--seed-dir` defaults to `data/seed/trends`. Every Trends `source_ref` uses that canonical prefix.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing functionality] Empty GST seed manifest printed nothing**
- **Found during:** Task 4 (manual acceptance run)
- **Issue:** `collect gst --from-dir` with an empty manifest exited 0 silently, unlike Trends.
- **Fix:** It now prints `gst: no files in the manifest`, covered by a new test in test_gst_store.py.
- **Files modified:** nowcaster/src/nowcaster/cli.py, tests/data/test_gst_store.py
- **Commit:** de06cdd

**2. [Rule 3 - Blocking] CRLF to LF normalisation of two files**
- **Found during:** Task 2 and Task 4
- **Issue:** At the base commit, `nowcaster/src/nowcaster/cli.py` and `tests/scripts/test_collect_workflow.py` were stored with CRLF. The run's LF-only rule and the plan's CRLF check over changed files require LF.
- **Fix:** Both files were rewritten as LF. This inflates their diffs; ignoring line endings, the real changes are +201/-17 lines across the two (`git diff --ignore-cr-at-eol`).
- **Commits:** 4cc3f33 (cli.py), de06cdd (test_collect_workflow.py)

**3. [Rule 2] An unparseable GST or Trends manifest gets one run row**
- A manifest that cannot be read at all gets one failed run row, subject `MANIFEST.toml` or `manifest.toml`, error `manifest_invalid` (or `not_found` if the file is missing). This keeps the run log complete; the plan only specified per-file rows.

## Known limits (for the verifier and 03-02)

- **The GST layout contract is unverified (B-05).** The first real workbook will probably fail with `layout_mismatch` or `units_unknown` and zero rows, which is the intended behaviour. Revise the contract in code, with a test against the real file, before any GST number is trusted.
- **Same-day GST revisions:** if two file versions with different values for one month are fetched on the same IST day, both rows share one EOD `available_at`. The point-in-time reader then refuses the tie loudly rather than picking one. This is unlikely with a once-a-day cron, but a manual rerun could trigger it.
- **The watchdog does not watch the `gst` run rows** (`expected_runs` covers the forward sources only). A GST failure shows in `nowcast runs` and as a red workflow run.
- No real `.xlsx` was downloaded and no real Trends CSV was loaded. Both manifests are empty.

## Threat Flags

None beyond the plan's threat model. The new allow-listed host `tutorial.gst.gov.in` is T-03-01/T-03-03 surface and is mitigated as planned.

## Self-Check: PASSED

- All created files exist on disk; commits 4cc3f33, 177f6c6 and de06cdd are ancestors of HEAD.
