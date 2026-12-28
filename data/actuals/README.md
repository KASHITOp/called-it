# Actuals: first-reported revenue, for grading only

Three hand-kept files. They ship with a header and no rows: **no actual is ever invented or
estimated**. The step-by-step for results day is in `docs/RESULTS-DAY.md`.

| File | Holds | Used for |
|---|---|---|
| `actuals.csv` | the first-reported figure, one row per company and quarter | the grade |
| `restatements.csv` | the same columns, for a figure the company changed later | shown beside the grade; never re-grades |
| `reveals.csv` | a number that became public before one of our locks (rare) | voids the locks made at or after it |

## Columns of `actuals.csv` and `restatements.csv`

| Column | Meaning |
|---|---|
| `ticker` | `DMART`, `TITAN` or `ETERNAL` |
| `fiscal_quarter` | e.g. `Q3FY27` |
| `revenue_from_operations_cr` | consolidated revenue from operations, INR crore, exactly 2 decimals, no commas |
| `source_url` | https link to the filing PDF (company or exchange site, never an aggregator) |
| `source_doc` | the PDF's file name |
| `pdf_page` | page in the PDF, as a number |
| `printed_label` | the lines exactly as printed, with the printed unit (see below) |
| `available_at` | filing date (`2027-01-09`, read as 23:59:59 IST), or the exact time (`2027-01-09T19:42:00+05:30`) |
| `sha256` | SHA-256 of the PDF |
| `verified` | `N` until you have checked the row against the PDF, then `Y` |
| `verified_by` | who checked it; required with `Y` |

`printed_label` is how the unit and Titan's two lines are checked. The loader adds the lines up,
converts them to crore and refuses the row when the result differs from the revenue column:

- `Revenue from operations = 18100.88 [INR crore]`
- `Revenue from operations = 163150 [INR million]` (divided by 10)
- `Sale of products/services = 24915 + Other operating revenues = 501 [INR crore]` (Titan: both lines, always)

## What is refused

- `verified = N`: not graded; the paper keeps saying "Awaiting results".
- A `Y` row with any problem: the site build stops and the paper already online stays up.
- An `available_at` that is not after the official lock. A date with no time counts from 00:00 IST
  that day for this test. Check the date first. If the number really was public before the lock,
  record that in `reveals.csv`; the locks made after it become VOID (PREREGISTRATION section 8).
- A second row for the same company and quarter: a later figure is a restatement.

A reveal earlier than the company's earliest plausible reveal date is graded, and flagged.

Check the files at any time: `uv run python scripts/grade_actuals.py check`.
Rules: `nowcaster/src/nowcaster/actuals.py`. Grades are computed, never stored in the ledger.
