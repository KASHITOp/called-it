# Seed data: Google Trends exports

Research and educational use only. Nothing here is a buy or sell recommendation.

Data source: Google Trends (https://www.google.com/trends).

This folder holds manual CSV exports from trends.google.com, one file per search term (DATA-03,
decisions P-04 and P-05). There is no automated Trends pull in this phase: the unofficial
endpoints rate-limit hard and the live pull is deferred. `nowcast collect trends` loads the files
listed in `manifest.toml` and makes no network request. **No export has been added yet.**

## Steps

1. Take the terms from `trends_terms` in `config/universe.toml` (read it, never edit it: it is
   hashed into the rules record). Today: DMart, DMart Ready, Zomato, Blinkit, District, Tanishq,
   CaratLane.
2. For each term, open https://trends.google.com/trends/explore, enter the term exactly as
   written there, set the region to **India**, all categories, web search, and a time range of
   **5 years or less** (longer windows return monthly rows, which the loader refuses with a hint).
3. Download the "Interest over time" CSV. Save it here **unchanged** (do not open and re-save it
   in a spreadsheet), with a plain name such as `dmart_2026-12-10.csv`.
4. Compute its SHA-256:

   ```sh
   uv run python -c "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" data/seed/trends/dmart_2026-12-10.csv
   ```

5. Add one `[[exports]]` entry to `manifest.toml`:

   ```toml
   [[exports]]
   file = "dmart_2026-12-10.csv"
   term = "DMart"                       # exactly as in trends_terms and in the CSV header
   geo = "IN"
   window_start = 2021-12-12            # the first week in the export
   window_end = 2026-12-06              # the last week in the export
   exported_at = 2026-12-10T21:15:00+05:30   # when you downloaded it, with the offset
   sha256 = "<64 hex characters>"
   ```

6. Load into a scratch store (never the live one from a laptop):

   ```sh
   DATABASE_URL=sqlite:///scratch-trends.db CALLEDIT_ENV=dev uv run nowcast collect trends
   ```

## What the loader stores, and why

- Every weekly value becomes one row, **available at `exported_at`**, not at the week it
  describes (P-05). Trends rescales every request to 0-100 and samples the data, so an export is
  "the data as seen at export time". A later export of the same term is a new set of rows; the
  earlier one is untouched.
- A `<1` cell is a counted gap with no row, never a zero.
- Consequence: no historical lock can see these rows, so Trends features are **missing** in the
  walk-forward backtest folds before the first export. That is the honest outcome, not a bug.

## Refusals (zero rows, one failed run row)

A file whose SHA-256 differs from the manifest; an `exported_at` with no offset, in the future,
before `window_end`, or shared by two exports of one term; a term not in the enabled companies'
`trends_terms`; a missing file; a CSV whose header or rows do not match the contract above.

CSV files here are committed with `-text` (`.gitattributes`) so their bytes, and their SHA-256,
never change.
