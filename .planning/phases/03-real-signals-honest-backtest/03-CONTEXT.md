# Phase 3: Real Signals & Honest Backtest - Context

**Gathered:** 2026-12-11, by the unattended run (no discussion with the owner).
**Status:** Every decision below is **PROVISIONAL** until the owner reviews it. Each lists the
alternatives and how to reverse it. Branch: `phase-3` only; nothing in this phase merges to
`main` without the owner.

<domain>
## Phase Boundary

GST and Google Trends signals with honest availability, a point-in-time feature builder, a
walk-forward backtest, a ridge model evaluated out of sample, and a DRAFT of the GST 2.0 treatment.
Covers DATA-02, DATA-03, DATA-09 (sources doc), FEAT-01, LEAK-05, BACK-01, BACK-02, and the
draft half of FEAT-03.

Out of scope here, by the owner's instruction of 2026-12-11:
- No rules record, no ledger write, and the ridge model is NOT wired into `lock.py` or any
  workflow on `main`. Under the preregistration a model change is a new public rules record, and
  that is the owner's decision (this narrows ROADMAP Phase 3 success criterion 5 to a draft).
- `collect.yml` gains the GST/Trends collectors on this branch only.
</domain>

<decisions>
## Implementation Decisions (all PROVISIONAL)

Carried forward, not re-decided: no lookahead (`available_at < as_of`, strict); the read path is
only `PointInTimeReader`; never synthesise data and present it as real; a gap stays a visible gap
and is never backfilled; Decimal money; UTC storage, IST display; date-only availability is stored
at its late bound `D 23:59:59 IST` (Phase 1 D-24).

### GST
- **P-01 (source):** the GSTN statistics page `https://www.gst.gov.in/download/gststatistics`,
  per-FY `.xlsx` files, fetched through the existing collector HTTP stack (robots gate, fixed
  User-Agent, timeouts, no retry on 403). If the site refuses an automated fetch, the collector
  records `unavailable` and the owner drops the files into `data/seed/gst/` by hand with a
  SHA-256 manifest (exact instructions in `data/seed/gst/README.md`). Never scraped around a block.
  Alternatives: PIB releases (stopped July 2024, rejected); news reports (not a primary source).
- **P-02 (definition):** the national and state series are CGST + SGST + IGST, **excluding cess**,
  computed from the components, never from a headline total.
- **P-03 (availability):** a monthly figure for month M is available at the late bound of the 1st
  of M+1, i.e. `M+1-01 23:59:59 IST`, basis `rule_eod` (backfill). A live fetch uses the fetch
  time when it is later. Alternative: early bound `M+1-01 00:00 IST` (rejected: it can precede the
  real release time on that day, which is lookahead). Because GSTN overwrites the FY files in place,
  each fetched file is stored as a vintage keyed by its SHA-256, and a changed number is a new
  vintage, never an update.

### Google Trends
- **P-04 (source):** manual CSV exports from trends.google.com, one per term, placed in
  `data/seed/trends/` with a manifest giving the export time and the request window. No live
  trendspyg pull in this phase (it needs a rate-limited unofficial endpoint; deferred). Terms are
  the `trends_terms` already in `config/universe.toml`.
- **P-05 (availability):** a CSV export is "data as seen at export time": every row of a file is
  available at the export time recorded in the manifest, not at the week it describes. This makes
  Trends rows invisible to any historical lock earlier than the export, so **Trends features are
  missing in the backtest** and the model must handle them as missing. Alternatives: available at
  week end + 3 days (rejected: Trends values are rescaled per request, so a later export is not what
  was visible then; that would be lookahead); drop Trends entirely (kept as a fallback if the owner
  prefers).

### Features
- **P-06 (set):** per company-quarter at an explicit `as_of`, scale-free only:
  1. `gst_nat_yoy`: YoY growth of national GST summed over the target quarter's months that are
     available at `as_of` (same months last year).
  2. `gst_state_yoy`: the same over the company's `gst_states`.
  3. `trends_yoy`: YoY change of the mean weekly Trends index of the company's terms over the
     weeks of the target quarter available at `as_of` (missing in the backtest, P-05).
  4. `q_of_fy_2`, `q_of_fy_3`, `q_of_fy_4`: seasonality dummies.
  5. `break_in_window`: 1 when a declared break straddles the YoY comparison.
  Each value carries the observation ids it was computed from. A feature that cannot be computed is
  missing (NaN), never imputed with a made-up number.
- **P-07 (horizon):** backtest features are built at the same offset before reveal as a live final
  lock: `as_of = earliest_plausible_reveal - 72h43m` (trigger A). Alternative: the weekly offset.

### Backtest and model
- **P-08 (target and grading):** target = YoY growth of consolidated revenue from operations; the
  point = last year's same-quarter revenue x (1 + predicted growth). Grading = PREREGISTRATION
  section 9: CALLED IT when |error| <= 3% against the first-reported actual. The ridge model has no
  80% interval in this phase, so backtest hits use the baseline-only rule and are labelled so.
- **P-09 (folds):** expanding window keyed on reveal instants (the existing
  `nowcaster.splits.expanding_window_folds`); a training row is usable only if its label was
  revealed strictly before the fold's lock instant and its features were built at its own lock.
- **P-10 (ridge):** `Pipeline(StandardScaler, Ridge)` fitted inside each fold only; alpha chosen
  by an inner expanding-window CV over the fold's training rows only, from a fixed grid
  `{0.1, 1, 10, 100}`; NaN features are dropped per fold when missing in every training row, and
  otherwise imputed with the training-fold median inside the pipeline. Minimum 4 training rows per
  fold (the splitter's default); fewer means no fold.
- **P-11 (honesty):** the report states n per fold, and claims a win only if ridge beats the
  baseline (|ridge error| < |baseline error|) on more than half of the folds. Otherwise it says the
  baseline wins.
- **P-12 (storage):** backtest results go to `reports/backtest-phase3.md` and a JSON next to it,
  every row labelled `BACKTEST`; nothing is written to the `predictions` table, and a test asserts
  the backtest code never imports the ledger writer.
- **P-13 (history limit, stated plainly):** the revenue seed holds 8 quarters per company. The
  baseline needs Q-8..Q-1 for a quarter, so with this seed **no historical quarter can be
  backtested on real data**. The harness is therefore proven on the SYNTHETIC fixture, and the real
  report says "insufficient history" until the owner extends the seed with older verified quarters
  (a manual job from filings; see `.planning/BLOCKERS.md`).

### GST 2.0
- **P-14:** a DRAFT only, `docs/amendments/DRAFT-gst2.md`: what changed on 22 Sep 2025, how the GST
  features treat the Sep 2025 - Sep 2026 window (flag, not adjust, unless the downloaded files show
  restated bases), and when it would take effect. Not hashed, not a rules record, not wired in.
</decisions>
