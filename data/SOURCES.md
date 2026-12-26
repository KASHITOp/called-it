# Data sources

Research and educational use only. Nothing here is a buy or sell recommendation.

This file lists every source the store reads (DATA-09): what is collected, what the source's terms
and robots file say, when a value counts as available, what happens when the source fails, and the
known gaps. It extends `docs/FORWARD-SOURCES.md` (Phase 2), which holds the full detail for the
forward sources. Collector settings live in `config/sources.toml`, which is not hashed into the
rules record.

Rules that hold for every source:

- **No lookahead.** Every row carries `available_at`, the instant from which a model may see it,
  and a basis that says how that instant was set. The point-in-time reader only returns rows with
  `available_at < as_of`.
- **Nothing synthetic.** A value that cannot be sourced stays missing. Gaps are counted and shown,
  never filled, interpolated or carried forward. Test fixtures are built in code and labelled
  SYNTHETIC; they never reach a real store.
- **No fighting blocks.** A refusal (403, 429, a captcha, a robots disallow) is recorded and the
  fallback is a manual download by a person, never a workaround.
- **Insert only.** A changed value is a new row; nothing is updated or deleted.

## Revenue seed (quarterly revenue and reveal events)

| Item | Reading |
|---|---|
| What | Consolidated revenue from operations per quarter, in INR crore, plus the instants when each quarter's number became public (business update, results). File: `data/seed/quarterly_revenue.csv`; rules in `data/seed/README.md`. |
| Where from | Company investor-relations PDFs (DMart, Titan, Eternal), copied by a person. NSE and BSE are not automated (Akamai bot protection). screener.in is not used (its terms allow personal viewing only). |
| Terms status | Public disclosure documents downloaded by hand, one at a time. Owner to confirm each company's site terms if the files are ever fetched by a program; today they are not. |
| Availability basis | `exchange_timestamp` (the dissemination time shown on the filing) or `rule:date_eod_ist` (date only: `D 23:59:59 IST`, the late bound). |
| Fallback | None needed: the source is manual. A quarter that cannot be sourced stays missing and a lock records the gap. |
| Known gaps | Dissemination times are only as good as the exchange stamp the person reads. |

## GST collections (GSTN state-wise workbooks)

| Item | Reading |
|---|---|
| What | National and per-state monthly **CGST + SGST + IGST, cess excluded**, computed from the components (P-02), INR crore. Series `gst.national.total_ex_cess` and `gst.state.<CODE>.total_ex_cess`. Collector `nowcast collect gst`, daily in `collect.yml` after the forward collection. |
| Where from | The state-wise files linked from https://www.gst.gov.in/download/gststatistics and served from `https://tutorial.gst.gov.in/offlineutilities/gst_statistics/` (P-01). PIB press releases are not used (the monthly release stopped in July 2024). |
| Robots and terms | On 2026-12-11 `www.gst.gov.in/robots.txt` answered 404 (no restrictions) and `tutorial.gst.gov.in/robots.txt` was `User-agent: * / Allow: /`. The files are public government statistics. No separate terms page was reviewed: **owner to confirm.** One request per file per day, with the project's descriptive User-Agent. |
| Availability basis | `rule:date_eod_ist`. Month M is published on the 1st of M+1, so a first report is available at the end of the later of that day and the fetch day (IST); with `--backfill`, at `M+1-01 23:59:59 IST` (P-03). A value a later file changes is a new `restated` row at the end of the fetch day; the original stays. Each row's `source_ref` is the file URL plus `#sha256=<hash>`, so every file vintage is keyed by its bytes. `ingested_at` is the moment of the insert. |
| Fallback | A 401, 403 or 429, or a robots refusal, is recorded `unavailable` with zero rows. The owner then downloads the files by hand into `data/seed/gst/` and loads them with `nowcast collect gst --from-dir data/seed/gst` (steps in `data/seed/gst/README.md`). |
| Known gaps | **The workbook layout is not verified** (BLOCKERS B-05): the parser follows a declared contract, `gst-statewise-1`, and a real file that differs fails with zero rows until the contract is revised. **Definition:** the series excludes cess; headline totals after the GST 2.0 rate change (22 Sep 2025) are not comparable, and the `gst2.0` structural break in `config/universe.toml` marks it. **Backfill limitation:** GSTN overwrites each fiscal-year file in place, so a backfilled month carries the value in today's file at the publication-day bound; a first-release number that was later revised cannot be recovered. **Missing years:** the FY2021-22 to FY2024-25 state-wise files were not listed on 2026-12-11. **Same-day revisions:** two different values for one month fetched on the same IST day share one `available_at`; the reader refuses such a tie loudly rather than picking one. The collector watchdog does not yet watch the `gst` run rows; a failure shows in `nowcast runs` and as a red workflow run. |

## Google Trends (manual CSV exports)

| Item | Reading |
|---|---|
| What | Weekly search interest in India (index 0-100) for each term in `trends_terms` in `config/universe.toml`. Series `trends.<slug>.IN`. Loader `nowcast collect trends`. Data source: Google Trends. |
| Where from | CSV files a person exports from trends.google.com and saves unchanged in `data/seed/trends/`, listed in `manifest.toml` with the export instant and a SHA-256 (P-04). There is no automated pull in this phase. |
| Terms status | Interactive use of the public website by a person, one export per term. Owner to confirm Google's terms for republishing derived features; raw exports are not republished. |
| Availability basis | `export_time` (observation basis only, paired with source kind `trends_csv_export`): every row of an export is available at the export instant, never at the week it describes (P-05). Trends rescales every request and samples, so an export is "the data as seen at export time". |
| Fallback | None automated. A refused or malformed file writes zero rows and a failed run row; the owner re-exports. |
| Known gaps | **Missing in historical walk-forward folds:** no lock earlier than the first export can see any Trends row, so the backtest runs without Trends features (P-05). **Live pull deferred** (P-04): trendspyg rides unofficial endpoints that rate-limit GitHub runners; the official Trends API is application-gated. A `<1` cell is a gap, not a zero. Windows longer than about 5 years turn monthly and are refused. |

## Apple App Store (India top-free chart and rating counts)

| Item | Reading |
|---|---|
| What | Whether each tracked app is in the India top-free 100, its rank when it is, and its iTunes rating count. Detail in `docs/FORWARD-SOURCES.md`. |
| Where from | Apple's marketing RSS feed (`rss.marketingtools.apple.com`) and one batched `itunes.apple.com/lookup` request per day. |
| Robots and terms | Chart host robots file has no rules; the lookup path used is not matched by the lookup host's disallow rule (checked 2026-11-29). No terms review beyond the robots files: owner to confirm. |
| Availability basis | `collector_fetch_time`: the real receipt time; `period_date` is its IST date. |
| Fallback | None. A failed day is a failed run row with zero rows; missed days cannot be backfilled. |
| Known gaps | History starts on the first collection day. |

## Google Play (app details only)

| Item | Reading |
|---|---|
| What | Rating count and score of each tracked app from its public details page. Detail in `docs/FORWARD-SOURCES.md`. |
| Where from | `play.google.com/store/apps/details`, one request per package per day. No chart, search or review pages. |
| Robots and terms | `/store/apps/details` is not disallowed (checked 2026-11-27). Google's terms not reviewed line by line: owner to confirm. |
| Availability basis | `collector_fetch_time`. |
| Fallback | None. A parse failure is `parse_error` with zero rows. |
| Known gaps | The parser library is stale and reads undocumented page structures; history starts on the first collection day. |

## Company careers pages

| Item | Reading |
|---|---|
| What | Nothing is collected. Each day writes one `unavailable` run row per company. |
| Where from | Not requested at all, not even `robots.txt`. Naukri, LinkedIn and JobSpy are not used. |
| Robots and terms | DMART: no public feed. ETERNAL: terms prohibit automated access. TITAN: terms unverified, treated as unavailable by user decision (2026-11-27). |
| Availability basis | Not applicable. |
| Fallback | None. Enabling a company later is a new decision and a new plan. |
| Known gaps | The open-roles signal does not exist in this project. |
