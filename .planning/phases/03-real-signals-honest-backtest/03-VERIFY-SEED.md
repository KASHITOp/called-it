# 03-VERIFY-SEED: owner verification checklist for the extended revenue history

**Status (2026-12-17): owner verified; all 21 rows flipped to `verified = Y` (3 by owner PDF spot-check plus an independent second source, 18 by an independent second source; see the `verified_by` column). ETERNAL Q2FY23 `available_at` moved to 2022-11-11T18:29:59Z (more conservative).**

File under check: `data/history/quarterly_revenue_history.csv`. Cached PDFs: `data/history/raw/<source_doc>` (gitignored, about 150 MB; `data/history/MANIFEST.csv` lists each file's sha256, size, URL and retrieval time, so you can re-download and compare hashes).

## How to check a row

1. Open `data/history/raw/<PDF>` (or the source URL), go to the **PDF page** shown (1-based physical page index, not the printed page number).
2. Find the **printed label** in the consolidated statement, quarter column for the quarter in question (not the 6M/9M/12M column).
3. Compare the value. For Titan the statement prints two lines and no subtotal: value = Sale of products/services + Other operating revenues. For Eternal the first three rows are printed in **INR million** (divide by 10 for crore).
4. Check the date: `available_at` is the **late bound** (that date at 23:59:59 IST, in UTC). See "Availability caveat" below.
5. When it matches, set `verified` to `Y` on that row, or tell me which rows to flip.

DMART and Eternal results tables are **scanned images** with a garbled OCR layer: read the number off the rendered page, not by copying text. Each value was also cross-checked against the next filing's comparative column (noted below).

## Candidates

| # | OK? | Ticker | Quarter | Value (INR cr) | Printed as | PDF file | Page | Exact printed line label | Results date used | available_at (UTC) | sha256 (first 12) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | [ ] | DMART | Q1FY24 | 11865.44 | 11,865.44 INR crore | `DMART_Q1FY24.pdf` | 8 | "a) Revenue from operations" (Unaudited/Audited consolidated financial results, quarter column) | 2023-07-15 | 2023-07-15T18:29:59Z | `c400f37194a1` |
| 2 | [ ] | DMART | Q2FY24 | 12624.37 | 12,624.37 INR crore | `DMART_Q2FY24.pdf` | 9 | "a) Revenue from operations" (Unaudited/Audited consolidated financial results, quarter column) | 2023-10-14 | 2023-10-14T18:29:59Z | `4b2e9288290b` |
| 3 | [ ] | DMART | Q3FY24 | 13572.47 | 13,572.47 INR crore | `DMART_Q3FY24.pdf` | 8 | "a) Revenue from operations" (Unaudited/Audited consolidated financial results, quarter column) | 2024-01-13 | 2024-01-13T18:29:59Z | `33b6f33b3453` |
| 4 | [ ] | DMART | Q4FY24 | 12726.55 | 12,726.55 INR crore | `DMART_Q4FY24.pdf` | 11 | "a) Revenue from operations" (Unaudited/Audited consolidated financial results, quarter column) | 2024-05-04 | 2024-05-04T18:29:59Z | `5eb34af7b079` |
| 5 | [ ] | DMART | Q1FY25 | 14069.14 | 14,069.14 INR crore | `DMART_Q1FY25.pdf` | 7 | "a) Revenue from operations" (Unaudited/Audited consolidated financial results, quarter column) | 2024-07-13 | 2024-07-13T18:29:59Z | `add896e99d12` |
| 6 | [ ] | DMART | Q2FY25 | 14444.50 | 14,444.50 INR crore | `DMART_Q2FY25.pdf` | 9 | "a) Revenue from operations" (Unaudited/Audited consolidated financial results, quarter column) | 2024-10-12 | 2024-10-12T18:29:59Z | `77570c4aa54a` |
| 7 | [ ] | TITAN | Q1FY24 | 11897.00 | 10,851 + 1,046 INR crore | `TITAN_Q1FY24.pdf` | 12 | "I. Revenue from operations" = "- Sale of products/ services" + "- Other operating revenues" (statement of consolidated results; the filing prints no subtotal) | 2023-08-02 | 2023-08-02T18:29:59Z | `f77db28cb218` |
| 8 | [ ] | TITAN | Q2FY24 | 12529.00 | 10,708 + 1,821 INR crore | `TITAN_Q2FY24.pdf` | 15 | "I. Revenue from operations" = "- Sale of products/ services" + "- Other operating revenues" (statement of consolidated results; the filing prints no subtotal) | 2023-11-03 | 2023-11-03T18:29:59Z | `904fe36f92bf` |
| 9 | [ ] | TITAN | Q3FY24 | 14164.00 | 13,963 + 201 INR crore | `TITAN_Q3FY24.pdf` | 12 | "I. Revenue from operations" = "- Sale of products/ services" + "- Other operating revenues" (statement of consolidated results; the filing prints no subtotal) | 2024-02-01 | 2024-02-01T18:29:59Z | `20a15fac81c3` |
| 10 | [ ] | TITAN | Q4FY24 | 12494.00 | 11,229 + 1,265 INR crore | `TITAN_Q4FY24.pdf` | 18 | "I. Revenue from operations" = "- Sale of products/ services" + "- Other operating revenues" (statement of consolidated results; the filing prints no subtotal) | 2024-05-03 | 2024-05-03T18:29:59Z | `93a7854d70c7` |
| 11 | [ ] | TITAN | Q1FY25 | 13266.00 | 12,223 + 1,043 INR crore | `TITAN_Q1FY25.pdf` | 13 | "I. Revenue from operations" = "- Sale of products/ services" + "- Other operating revenues" (statement of consolidated results; the filing prints no subtotal) | 2024-08-02 | 2024-08-02T18:29:59Z | `4d4787ee5992` |
| 12 | [ ] | TITAN | Q2FY25 | 14534.00 | 13,473 + 1,061 INR crore | `TITAN_Q2FY25.pdf` | 13 | "I. Revenue from operations" = "- Sale of products/ services" + "- Other operating revenues" (statement of consolidated results; the filing prints no subtotal) | 2024-11-05 | 2024-11-05T18:29:59Z | `28f95d3da0a9` |
| 13 | [ ] | ETERNAL | Q2FY23 | 1661.30 | 16,613 INR million | `ETERNAL_Q2FY23.pdf` | 24 | "Revenue from operations" (Annexure statement of consolidated profit and loss account, row I, quarter column) | 2022-11-10 | 2022-11-10T18:29:59Z | `a53ac678aa7c` |
| 14 | [ ] | ETERNAL | Q3FY23 | 1948.20 | 19,482 INR million | `ETERNAL_Q3FY23.pdf` | 17 | "Revenue from operations" (Annexure statement of consolidated profit and loss account, row I, quarter column) | 2023-02-09 | 2023-02-09T18:29:59Z | `ed3212692199` |
| 15 | [ ] | ETERNAL | Q4FY23 | 2056.00 | 20,560 INR million | `ETERNAL_Q4FY23.pdf` | 17 | "Revenue from operations" (Annexure statement of consolidated profit and loss account, row I, quarter column) | 2023-05-19 | 2023-05-19T18:29:59Z | `e645c38f63d8` |
| 16 | [ ] | ETERNAL | Q1FY24 | 2416.00 | 2,416 INR crore | `ETERNAL_Q1FY24.pdf` | 16 | "Revenue from operations" (Annexure statement of consolidated profit and loss account, row I, quarter column) | 2023-08-03 | 2023-08-03T18:29:59Z | `ae19420205ff` |
| 17 | [ ] | ETERNAL | Q2FY24 | 2848.00 | 2,848 INR crore | `ETERNAL_Q2FY24.pdf` | 17 | "Revenue from operations" (Annexure statement of consolidated profit and loss account, row I, quarter column) | 2023-11-03 | 2023-11-03T18:29:59Z | `d00f1d2744bc` |
| 18 | [ ] | ETERNAL | Q3FY24 | 3288.00 | 3,288 INR crore | `ETERNAL_Q3FY24.pdf` | 17 | "Revenue from operations" (Annexure statement of consolidated profit and loss account, row I, quarter column) | 2024-02-08 | 2024-02-08T18:29:59Z | `e0eae909d358` |
| 19 | [ ] | ETERNAL | Q4FY24 | 3562.00 | 3,562 INR crore | `ETERNAL_Q4FY24.pdf` | 16 | "Revenue from operations" (Annexure statement of consolidated profit and loss account, row I, quarter column) | 2024-05-13 | 2024-05-13T18:29:59Z | `bbab2989b0e1` |
| 20 | [ ] | ETERNAL | Q1FY25 | 4206.00 | 4,206 INR crore | `ETERNAL_Q1FY25.pdf` | 15 | "Revenue from operations" (Annexure statement of consolidated profit and loss account, row I, quarter column) | 2024-08-01 | 2024-08-01T18:29:59Z | `7af4af5ce33e` |
| 21 | [ ] | ETERNAL | Q2FY25 | 4799.00 | 4,799 INR crore | `ETERNAL_Q2FY25.pdf` | 13 | "Revenue from operations" (Annexure statement of consolidated profit and loss account, row I, quarter column) | 2024-10-22 | 2024-10-22T18:29:59Z | `6e9351a0eb33` |

## Row notes


- #7 TITAN Q1FY24: Scanned PDF (no text layer); statement page 12, auditor report dated 02 August 2023 (page 10). File is hosted under titancompany.in 2024-06.
- #13 ETERNAL Q2FY23: Filed results statement (scanned) inside the shareholder letter; converted at 10 million = 1 crore. Blinkit consolidated from 10 Aug 2022 (acquisition), so not like-for-like with later or earlier quarters.
- #14 ETERNAL Q3FY23: Annexure E; converted at 10 million = 1 crore. Includes Blinkit.
- #15 ETERNAL Q4FY23: Annexure E (page image); converted at 10 million = 1 crore. Date read from the auditor report page 26 at low zoom: verify.
- #16 ETERNAL Q1FY24: Annexure D (page image). Date read from the auditor report page 22 at low zoom: verify.
- #17 ETERNAL Q2FY24: Annexure D (page image).
- #18 ETERNAL Q3FY24: Annexure D (page image).
- #19 ETERNAL Q4FY24: Annexure D (page image). Auditor report dated 13 May 2024 (page 26).
- #20 ETERNAL Q1FY25: Annexure D (page image). Dates printed in the PDF text layer: 01 Aug 2024 (pages 21, 24, 28).
- #21 ETERNAL Q2FY25: Annexure D (page image). Auditor report dated 22 Oct 2024 (page 19).

## Cross-checks already done (comparative columns in the following filing)

- DMART: Q1FY24 against the Q1FY25 filing, Q2FY24 against Q3FY24, Q3FY24 against Q4FY24, Q4FY24 against Q1FY25, Q1FY25 against Q2FY25. Q2FY25 has no later filing in this set (checked only against its own page).
- TITAN: Sale of products/services plus Other operating revenues equals Total income minus Other income for every quarter; comparative columns of later filings agree.
- ETERNAL: later letters' comparative columns agree (Q4FY23 2,056, Q1FY24 2,416, Q2FY24 2,848, Q3FY24 3,288, Q4FY24 3,562; nine-month FY25 sum 14,410 equals 4,206 + 4,799 + 5,405). Q2FY25 and Q1FY25 checked on their own pages.

## Availability caveat (please read)

The `available_at` you asked for is the exchange filing timestamp. BSE and NSE sit behind Akamai bot protection and may not be automated (CLAUDE.md data-ethics rule), and the company-hosted PDFs print no dissemination time. So `available_at` uses the same documented rule as the frozen seed, `rule:date_eod_ist`: the date printed on the filing (board-meeting outcome letter for DMART; the statement/auditor-report date for Titan and Eternal) at **23:59:59 IST**. That is a late bound: a result can only have been public earlier than this instant, never later, so using it cannot leak. If you want exact stamps, open the filing on BSE/NSE yourself and give me the time; I will switch that row to `exchange_timestamp` basis.

Dates to look at twice:

- **Eternal Q4FY23 (2023-05-19), Q1FY24 (2023-08-03)**: read from signature pages at low zoom. Q1FY24's date comes from the Deloitte page (`Date: August 03, 2023`, readable in the page montage).
- **Titan Q1FY24 (2023-08-02)**: the PDF on titancompany.in is a scan hosted under a 2024-06 upload path; the date is the auditor report date inside it.
- **Eternal Q4FY24 (2024-05-13), Q2FY25 (2024-10-22)**: auditor signature dates, which can sit a day or two before the board-meeting outcome release; the late bound makes that safe only if the release was not later than the printed date. Please spot-check the board-meeting date on the filing.

## Eternal quarters not collected

Q4FY22 and Q1FY23 (needed for the full 10 extra Eternal quarters) are listed in `.planning/BLOCKERS.md` B-07.

## Next step

Tell me which rows to flip to `Y` (or edit the CSV yourself). I will not run the backtest on any unverified row.

