# Phase 3: data gap for a real backtest - PROVISIONAL

**Written:** 2026-12-12, unattended run, branch `phase-3`. Facts and arithmetic only; every
recommendation is PROVISIONAL and the owner's to decide. Quarter arithmetic was computed with
`calledit_data.calendar.fiscal.FiscalQuarter` (command at the end).

## Where we are

- Verified seed: 8 first-reported quarters per company, Q3FY25..Q2FY27 (24 rows,
  `data/seed/quarterly_revenue.csv`).
- A backtest target Q needs its baseline (verified Q-8..Q-1, BASE-01) and its own first-reported
  actual. The only quarter the seed can compute a baseline for is Q3FY27, which is not reported
  yet. **Real folds today: 0 per company** (P-13).
- A model training row q needs a growth label `rev(q) / rev(q-4) - 1` revealed before the fold
  instant (P-09); training rows are pooled across companies, minimum 4 (P-10). With the counts
  below every target has at least 12 pooled training rows, so the baseline window, not the
  training set, is the binding constraint.

## Quarters needed for at least 6 real folds per company

Latest reported quarter: Q2FY27. Six targets per company each need Q-8..Q-1 plus Q itself:
6 + 8 = **14 consecutive verified quarters per company**.

| Company | 6 targets | Verified quarters needed | Have | Missing |
|---|---|---|---|---|
| DMART | Q1FY26..Q2FY27 | Q1FY24..Q2FY27 (14) | Q3FY25..Q2FY27 (8) | Q1FY24..Q2FY25 (6) |
| TITAN | Q1FY26..Q2FY27 | Q1FY24..Q2FY27 (14) | Q3FY25..Q2FY27 (8) | Q1FY24..Q2FY25 (6) |
| ETERNAL | Q4FY24..Q1FY26 | Q4FY22..Q1FY26 (14) | Q3FY25..Q1FY26 (4 of them) | Q4FY22..Q2FY25 (10) |

Total extra verified rows: 6 + 6 + 10 = 22, each a first-reported consolidated revenue from
operations figure from the original results filing (verified = Y by the owner), never a later
restated comparative.

## Eternal

- Listed on the exchanges in July 2021 (as Zomato). The first quarterly results it filed as a
  listed company are for Q1FY22 (quarter starting 2021-04-01). Q4FY22 (2022-01-01), the earliest
  quarter needed above, is after listing, so every needed quarter has a first-reported filing.
  Pre-listing numbers (offer document) are not first-reported quarterly disclosures and should
  not be used.
- Blinkit inventory break `eternal-blinkit-inventory`, quarter range Q2FY26..Q3FY26
  (config/universe.toml, confirmed 24 Nov 2026). A YoY pair (q, q-4) compares like with like only
  when both quarters are before Q2FY26 or both after Q3FY26.
  - Excluded by a "touches the range" rule (the rule written in plan 03-03): q in
    Q2FY26, Q3FY26, Q2FY27 (and Q3FY27).
  - Also distorted, because q is post-break and q-4 pre-break ("straddling"): Q4FY26, Q1FY27.
  - **Recommendation (PROVISIONAL):** exclude straddling pairs too, matching the baseline's own
    D-06 treatment of a window that mixes pre and post. As built, 03-03 already does this
    (`breaks_touching`, excluding Q2FY26..Q3FY27). Then Eternal's last five reported quarters
    (Q2FY26..Q2FY27) give no comparable YoY target, the six usable targets are Q4FY24..Q1FY26
    (all pre-break), and the first post-break comparable target is **Q4FY27** (its Q-4, Q4FY26,
    is the first full post-break quarter). Alternative: "touches" only, which keeps Q4FY26 and
    Q1FY27 as targets with growth inflated by the model switch.

## COVID quarters Q1FY21..Q2FY21

- They are not needed for 6 folds: the earliest quarter required above is Q4FY22 (Eternal) and
  Q1FY24 (DMART, TITAN).
- If history is ever extended back past FY22, they would enter as targets (Q1FY21, Q2FY21), as
  YoY bases (Q1FY22, Q2FY22 against them) and inside 8-quarter baseline windows up to Q2FY23.
- **Recommendation (PROVISIONAL):** exclude. Do not seed them; if history is extended, declare
  `covid-lockdown` as a quarter-range break Q1FY21..Q2FY21 for all companies by a dated
  amendment (a config/universe.toml change, so a new rules record), so pairs touching or
  straddling it are excluded the same way as Blinkit. Flag-only is the alternative, but a
  lockdown quarter is not a signal the model should learn from. Eternal has no listed quarters
  then in any case.

## GST vintage history: can past values be point-in-time?

- GSTN publishes one `.xlsx` per financial year and **overwrites it in place** when a month is
  added or revised (CLAUDE.md, GST Collections; 03-RESEARCH section 1). There is no vintage
  archive on gst.gov.in.
- The definition changed around GST 2.0: the October 2026 components exclude compensation cess,
  and the October 2025 base is quoted as 1,88,125 crore against about 1.96 lakh crore reported at
  the time (CLAUDE.md, rated MEDIUM, unverified against the files; B-05).
- A value read today from the current file is "as seen today". Stamping it available at the 1st
  of M+1 (the P-03 backfill rule, as implemented in 03-01 `--backfill`) asserts that today's
  number was public then. Where the month was revised or restated since, **that is lookahead**.
- Reconstruction would need contemporaneous copies of the files or the figures as first
  published (for example dated web-archive captures of the `.xlsx`, or the release-day figures in
  dated news reports, which are often headline totals including cess, a different definition).
  The run found none in the repository and downloaded nothing (RUN-LOG D7).
- **Conclusion (PROVISIONAL):** unless the owner reconstructs first-published values month by
  month with dated sources, **GST history is unusable for point-in-time features before the GST
  collector's first live fetch.** The 03-01 backfill path should then be used for exploration
  only, never for a scored backtest, and the GST features of every historical fold are lookahead
  by construction.
- Consequence: an honest GST feature needs both the target-year months and the prior-year months
  fetched live. The first quarter that satisfies this starts 12 months after the first live-fetched
  month. Example: if live fetching begins with the November 2026 figure (published 1 Dec 2026),
  the first fully live YoY quarter is the one containing November 2027's comparison, i.e.
  Q3FY28 (Oct-Dec 2027) has two of three months; Q4FY28 (Jan-Mar 2028) is the first with all
  three. Note: the collector exists only on branch `phase-3` and is not scheduled anywhere, so
  live fetching has not started.

## What this means for the evaluated model

- Trends contributes nothing to any historical fold (P-04, P-05: rows are available only at
  their export time).
- With GST history unusable point-in-time, the only honest real-data model today is the
  baseline itself; a baseline-plus-GST model can be evaluated on real data only on quarters whose
  GST months were all fetched live.

## Command used

```
uv run python -c "from calledit_data.calendar.fiscal import FiscalQuarter as F; ..."
```
(the full snippet computed the target lists and the 14-quarter windows above; the Eternal
comparable targets used "both before Q2FY26 or both after Q3FY26").
