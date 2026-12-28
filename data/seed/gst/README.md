# Seed data: GSTN state-wise GST workbooks

Research and educational use only. Nothing here is a buy or sell recommendation.

This folder is the manual fallback for the GST signal (DATA-02, decision P-01). The daily
collector (`nowcast collect gst`) fetches the same files itself. Use this folder when the site
refuses an automated fetch (the run log then shows `unavailable`), or to load the history once
with `--backfill`. **No workbook has been downloaded yet**: the first real file is an owner step
(BLOCKERS B-05).

## The data-ethics rule

- Download each file yourself, once, in a browser. Do not script around a block, a captcha or a
  login.
- Save each file **unchanged**. Do not open and re-save it in Excel: that changes the bytes and
  the SHA-256, and the loader then refuses it (`sha256_mismatch`).
- Never edit a number, fill a blank or add a month. A blank stays a gap.

## Steps

1. Open https://www.gst.gov.in/download/gststatistics in a browser.
2. Download the state-wise collection files named in `config/sources.toml` under `[gst]`
   (`statewise_GST_collection_2025-26.xlsx` and `statewise_GST_collection_2026-27.xlsx`), and any
   older state-wise file that the page lists. The links point at
   `https://tutorial.gst.gov.in/offlineutilities/gst_statistics/<file>`. On 2026-12-11 the page did
   **not** list the FY2021-22 to FY2024-25 state-wise files; that gap is the publisher's and stays a
   gap here.
3. Save each file here, under its original name.
4. Compute its SHA-256 over the exact bytes:

   ```sh
   uv run python -c "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" data/seed/gst/statewise_GST_collection_2026-27.xlsx
   ```

5. Add one `[[files]]` entry per file to `MANIFEST.toml`:

   ```toml
   [[files]]
   name = "statewise_GST_collection_2026-27.xlsx"
   source_url = "https://tutorial.gst.gov.in/offlineutilities/gst_statistics/statewise_GST_collection_2026-27.xlsx"
   downloaded_at = 2026-12-11T10:05:00+05:30   # when you downloaded it, with the +05:30 offset
   sha256 = "<the 64 hex characters from step 4>"
   ```

   `downloaded_at` must carry an offset and must not be in the future; `source_url` must end with
   the file name.
6. Load it into a **scratch or rehearsal** store, never the live one from a laptop:

   ```sh
   DATABASE_URL=sqlite:///scratch-gst.db CALLEDIT_ENV=dev uv run alembic upgrade head
   DATABASE_URL=sqlite:///scratch-gst.db CALLEDIT_ENV=dev uv run nowcast collect gst --from-dir data/seed/gst --backfill
   ```

   Each file prints one line: `gst FILE STATUS rows=N sha256=HEX error=CODE`.

## What the loader stores

- National and per-state **CGST + SGST + IGST, cess excluded**, computed from the components and
  never taken from a headline total (P-02), in INR crore, one row per month.
- With `--backfill`, month M is available at **M+1-01 23:59:59 IST** (the publication-day late
  bound). Without it, at the end of the later of that day and the download day (P-03). A value
  that a later file changes is a new `restated` row at the end of the download day; the original
  stays.
- Every row's `source_ref` is the file URL plus `#sha256=<hash>`, so each file vintage is keyed by
  its bytes.

**Backfill limitation:** GSTN overwrites each fiscal-year file in place, so a backfilled month
carries the value in today's file at the publication-day bound. If GSTN revised a month after its
first release, the backfill cannot know the first-release number. This is recorded in
`data/SOURCES.md`, not hidden.

## The layout contract (`gst-statewise-1`, not yet verified)

The parser was written against a declared layout because no real file had been downloaded (B-05):
first worksheet only; a "crore" marker in rows 1-5; a header row whose column A is a state label
(`State`, `State/UT`, ...) and whose other cells read like `Apr-2026 CGST` (month, year, then
CGST, SGST, IGST or CESS); every month has CGST, SGST and IGST and lies inside the file's fiscal
year; body rows are a state or UT name, `Grand Total`, a declared ignored row (`Other Territory`,
`Centre Jurisdiction`) or blank; values are numbers, with empty or `-` as a gap.

The real files will very likely differ. Then the run fails with `layout_mismatch` or
`units_unknown` and **writes zero rows**. That is the intended outcome: the contract is revised in
code, with a test against the real file, before any GST number is trusted. Nothing is guessed.

## Files in this folder

- `MANIFEST.toml`: the list of downloaded files (schema `gst-manifest-1`). It starts empty.
- `*.xlsx`: the downloaded workbooks, committed as binary (`.gitattributes`) so their bytes, and
  therefore their SHA-256, never change.
