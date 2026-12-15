# Actuals: first-reported revenue, for grading only

`actuals.csv` holds the first-reported consolidated revenue from operations for a quarter that
has been revealed. It is read only by the paper's build (`site/build.py`), which grades the
official call against it. It ships header-only: **no actual is ever invented or estimated**.

Columns:

| Column | Meaning |
|---|---|
| `ticker` | DMART, TITAN or ETERNAL (as in config/universe.toml) |
| `fiscal_quarter` | e.g. `Q3FY27` (as in the ledger) |
| `actual_inr_cr` | first-reported consolidated revenue from operations, INR crore, 2 decimals |
| `reveal_at` | the instant the number (or the business update) first became public, UTC `YYYY-MM-DDTHH:MM:SSZ`; date-only events use D 00:00 IST (the early bound, PREREGISTRATION section 4) |
| `first_reported_at` | when the results filing was disseminated, UTC |
| `source_url` | the filing PDF itself |
| `page_ref` | page in the filing, e.g. `p8` |
| `verified` | `Y` only after the owner checked the number against the filing; other rows are ignored |
| `notes` | free text (no double quotes) |

The official call graded is the last prediction locked strictly before `reveal_at`
(PREREGISTRATION section 8). Grades follow section 9: CALLED IT when |error| <= 3%.
