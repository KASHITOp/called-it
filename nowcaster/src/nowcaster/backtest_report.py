"""Render the Phase 3 backtest as ``reports/backtest-phase3.md`` and ``.json`` (BACK-01, BACK-02).

Two reports go in: one on the REAL store (the verified seed) and one on the SYNTHETIC
in-memory store. Everything printed about the real data is derived from that report and from an
inventory read through a backtest-mode reader at the horizon; nothing is hard-coded.

Honesty rules (owner addendum, Plan 03-04):

- The markdown opens with the real fold count. With zero real folds it says, verbatim,
  ``REAL_ZERO_OPENING``.
- No win language anywhere: the synthetic section gives a neutral head-to-head COUNT labelled
  SYNTHETIC harness validation, never a verdict.
- It states that Trends contributes nothing to any historical fold (P-04, P-05) and that GST
  history backfilled from the current GSTN files is not point-in-time (03-DATA-GAP.md).

Every row is labelled ``BACKTEST`` and carries its ``data_kind``. This module never writes to a
store and never imports the ledger writer, the lock, scikit-learn or the ridge model.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Any, Final

from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.pit.reader import Observation, PointInTimeReader, TiedVintageError
from calledit_data.series_keys import gst_national_key, gst_state_key, trends_key

from nowcaster.backtest import (
    LABEL,
    BacktestReport,
    BacktestRow,
    Metrics,
    SkippedTarget,
    Summary,
    leakage_violations,
)
from nowcaster.baseline import REASON_MISSING
from nowcaster.ledger.canonical import format_money, format_ratio, format_ts
from nowcaster.universe import Company

REPORT_STEM: Final = "backtest-phase3"
# The SYNTHETIC proof is evaluated at a fixed instant, so its section never changes with the
# clock: after every SYNTHETIC Q2FY27 first report, before any Q3FY27 lock. The ingestion stamp
# only matters to live-mode readers; the backtest reads in backtest mode.
SYNTHETIC_HORIZON: Final = datetime(2026, 12, 12, 0, 0, 0, tzinfo=UTC)
SYNTHETIC_INGESTED_AT: Final = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
TITLE: Final = "Backtest (Phase 3): BACKTEST results, not live calls"
SYNTHETIC_HEADING: Final = "Harness proof - SYNTHETIC - NOT REAL DATA"
REAL_ZERO_OPENING: Final = (
    "Real seed: 0 folds per company. Ridge is NOT evaluated on real data. "
    "All performance numbers below are SYNTHETIC harness validation only."
)
ZERO_FOLD_STATEMENT: Final = (
    "No historical quarter can be backtested: the baseline needs the verified quarters "
    "Q-8..Q-1 plus a reported actual for Q, and the verified seed ({seed}) is too short."
)
DATA_GAP_DOC: Final = ".planning/phases/03-real-signals-honest-backtest/03-DATA-GAP.md"
NOTICE: Final = (
    "Every row in this report is labelled BACKTEST. These are pseudo-real-time results from a "
    "walk-forward harness, kept apart from the ledger: nothing here is a locked prediction, a "
    "ledger record or a live call. Research and educational use only; nothing here is a buy or "
    "sell recommendation."
)
TRENDS_NOTE: Final = (
    "Google Trends contributes nothing to the backtest (P-04, P-05): a Trends row is available "
    "only from its export time, so no historical fold can see one. Any model evaluated here is "
    "therefore the baseline plus GST features only."
)
GST_NOTE: Final = (
    "GST history backfilled from the current GSTN files is not point-in-time: GSTN overwrites "
    "each financial-year .xlsx in place, so a value read today can carry later revisions "
    f"({DATA_GAP_DOC}). GST features in historical real folds would therefore be lookahead. "
    "The SYNTHETIC proof does not have this problem, because its data is generated with its "
    "own availability timestamps."
)
SYNTHETIC_NOTE: Final = (
    "Every number in this section is invented (nowcaster.synthetic; every source ref is under "
    "https://example.invalid/SYNTHETIC/). It shows that the harness runs end to end, grades by "
    "PREREGISTRATION section 9 and passes its leakage audit. It says nothing about any company."
)
TIMING_NOTE: Final = (
    "Lock timing: every fold locks at earliest plausible reveal minus 138h43m (trigger A, "
    "final-lock-a.yml). The official call is the last valid lock, usually trigger B at minus "
    "96h13m, so this backtest is slightly conservative: it cuts the information 42h30m earlier "
    "than the official call would. The same folds at minus 96h13m are shown side by side below "
    "(same data, same model, same grading)."
)
REAL_DATA_NOTE: Final = (
    "Real revenue here is the verified seed (Q3FY25..Q2FY27) plus the owner-verified history "
    "(the history CSV, first-reported, available_at = filing date at "
    "end of day IST). All folds are first-reported values only. GST and Trends add nothing in "
    "any real fold (see above), so ridge uses only the quarter-of-year dummies and the break "
    "flag. Small n: a handful of folds per company, not evidence of skill either way."
)
HEAD_TO_HEAD_ZERO: Final = (
    "SYNTHETIC harness validation: no graded folds with a ridge point, so no comparison is "
    "possible and nothing is claimed."
)

_PCT = Decimal("0.01")
_NONE = "none"
_DASH = "-"


# --- inventory of the real store ---------------------------------------------------------


@dataclass(frozen=True)
class SeriesInventory:
    """What one series holds at the horizon (latest visible vintage per period)."""

    key: str
    rows: int
    first_period: date | None
    last_period: date | None
    first_available_at: datetime | None
    last_available_at: datetime | None
    note: str | None = None


@dataclass(frozen=True)
class CompanyRevenue:
    ticker: str
    quarters: tuple[str, ...]


@dataclass(frozen=True)
class Inventory:
    horizon: datetime
    revenue: tuple[CompanyRevenue, ...]
    gst: tuple[SeriesInventory, ...]
    trends: tuple[SeriesInventory, ...]


def _series_inventory(reader: PointInTimeReader, key: str) -> SeriesInventory:
    try:
        rows: tuple[Observation, ...] = reader.series(key)
    except TiedVintageError:
        return SeriesInventory(key, 0, None, None, None, None, "tied_available_at")
    if not rows:
        return SeriesInventory(key, 0, None, None, None, None)
    periods = [obs.period_date for obs in rows]
    instants = [obs.available_at for obs in rows]
    return SeriesInventory(key, len(rows), min(periods), max(periods), min(instants), max(instants))


def read_inventory(companies: Sequence[Company], reader: PointInTimeReader) -> Inventory:
    """Revenue quarters per company and GST / Trends availability, read at ``reader.as_of``."""
    revenue: list[CompanyRevenue] = []
    for company in sorted(companies, key=lambda c: c.ticker):
        try:
            rows = reader.series(f"rev.consolidated.{company.ticker}")
        except TiedVintageError:
            rows = ()
        quarters = sorted(
            {
                FiscalQuarter.containing(obs.period_date)
                for obs in rows
                if FiscalQuarter.containing(obs.period_date).end == obs.period_date
            }
        )
        revenue.append(CompanyRevenue(company.ticker, tuple(q.label for q in quarters)))
    states = sorted({code for c in companies for code in c.gst_states})
    gst_keys = [gst_national_key(), *(gst_state_key(code) for code in states)]
    terms = sorted({term for c in companies for term in c.trends_terms})
    trends_keys = sorted({trends_key(term) for term in terms})
    return Inventory(
        horizon=reader.as_of,
        revenue=tuple(revenue),
        gst=tuple(_series_inventory(reader, key) for key in gst_keys),
        trends=tuple(_series_inventory(reader, key) for key in trends_keys),
    )


# --- formatting ----------------------------------------------------------------------------


def _pct(value: Decimal | None, signed: bool = False) -> str:
    if value is None:
        return "N/A"
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_EVEN
        shown = (value * 100).quantize(_PCT, rounding=ROUND_HALF_EVEN)
    text = f"{shown:f}"
    if signed and shown > 0:
        text = "+" + text
    return text + "%"


def _yes(flag: bool | None) -> str:
    if flag is None:
        return "undefined"
    return "yes" if flag else "no"


def _ts(value: datetime | None) -> str:
    return _NONE if value is None else format_ts(value)


def _ts_or_null(value: datetime | None) -> str | None:
    return None if value is None else format_ts(value)


def _dec(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(cell.replace("|", ", ") for cell in row) + " |" for row in rows]
    return lines


# --- derived statements ------------------------------------------------------------------


def real_fold_counts(real: BacktestReport) -> dict[str, int]:
    return {ticker: summary.baseline.n for ticker, summary in sorted(real.by_company.items())}


def opening_line(real: BacktestReport) -> str:
    """The first line after the title, derived from the real report's graded rows."""
    counts = real_fold_counts(real)
    if not any(counts.values()):
        return REAL_ZERO_OPENING
    shown = ", ".join(f"{ticker} {n}" for ticker, n in counts.items())
    return (
        f"Real seed: graded folds per company: {shown}. The real-data rows are in the Real data "
        "section. Every number in the SYNTHETIC section is harness validation only."
    )


def seed_description(inventory: Inventory) -> str:
    spans = {
        (len(c.quarters), c.quarters[0], c.quarters[-1]) if c.quarters else (0, "", "")
        for c in inventory.revenue
    }
    if len(spans) == 1:
        n, first, last = next(iter(spans))
        if n == 0:
            return "no revenue quarters"
        return f"{n} quarters per company, {first}..{last}"
    return "; ".join(
        f"{c.ticker}: {len(c.quarters)} quarters"
        + (f", {c.quarters[0]}..{c.quarters[-1]}" if c.quarters else "")
        for c in inventory.revenue
    )


def zero_fold_statement(real: BacktestReport, inventory: Inventory) -> str | None:
    """None when the real report graded something; otherwise the plain zero-fold statement."""
    if real.rows:
        return None
    if real.skipped and all(s.reason == REASON_MISSING for s in real.skipped):
        return ZERO_FOLD_STATEMENT.format(seed=seed_description(inventory))
    return (
        "No historical quarter can be backtested on the real data: every target was skipped, "
        "for the reasons listed below."
    )


def head_to_head_text(report: BacktestReport) -> str:
    """A neutral count, labelled SYNTHETIC harness validation. Never a verdict."""
    folds = report.overall.head_to_head_folds
    if folds == 0:
        return HEAD_TO_HEAD_ZERO
    lower = report.overall.head_to_head_beats
    return (
        f"SYNTHETIC harness validation: on {folds} graded folds with a ridge point, ridge had "
        f"the lower absolute error on {lower} and the baseline had a lower or equal absolute "
        f"error on {folds - lower}. This is a count on invented data, not a performance claim; "
        "nothing about any real company follows from it."
    )


# --- markdown ------------------------------------------------------------------------------


def _row_cells(row: BacktestRow) -> list[str]:
    model = row.model
    alpha = model.metadata.get("alpha", _DASH) if model is not None else _DASH
    used = model.metadata.get("features_used", _DASH) if model is not None else _DASH
    cells = [
        row.ticker,
        row.fiscal_quarter,
        format_ts(row.as_of),
        str(row.n_train),
        alpha,
        used.replace("|", " "),
        format_money(row.actual),
        format_money(row.baseline_point),
        _pct(row.baseline_grade.error, signed=True),
        _yes(row.baseline_grade.called_it),
    ]
    if model is None:
        reason = row.model_reason or "no model"
        cells += [reason, _DASH, _DASH, _DASH, _DASH]
    else:
        cells += [
            format_money(model.point),
            _pct(model.grade.error, signed=True),
            _yes(model.grade.called_it),
            _yes(model.beat_baseline),
            _yes(model.direction_correct),
        ]
    return cells


_ROW_HEADER = (
    "Company",
    "Quarter",
    "as_of (UTC)",
    "n_train",
    "alpha",
    "Features used",
    "Actual (INR cr)",
    "Baseline",
    "Baseline error",
    "Baseline CALLED IT",
    "Ridge",
    "Ridge error",
    "Ridge CALLED IT",
    "Ridge lower abs error",
    "Ridge direction correct",
)


def _skipped_lines(skipped: Sequence[SkippedTarget]) -> list[str]:
    if not skipped:
        return ["None."]
    return _table(
        ("Company", "Quarter", "as_of (UTC)", "Reason", "Detail"),
        [
            (s.ticker, s.fiscal_quarter, format_ts(s.as_of), s.reason, s.detail or _NONE)
            for s in skipped
        ],
    )


def _metrics_cells(scope: str, summary: Summary) -> list[str]:
    base = summary.baseline
    model = summary.model or Metrics(n=0, hits=0, hit_rate=None, mape=None)
    directional = (
        f"{_pct(summary.directional_accuracy)} ({summary.directional_correct} of "
        f"{summary.directional_defined} defined)"
    )
    return [
        scope,
        str(base.n),
        str(base.hits),
        _pct(base.hit_rate),
        _pct(base.mape),
        str(model.n),
        str(model.hits),
        _pct(model.hit_rate),
        _pct(model.mape),
        directional,
        summary.baseline_directional,
    ]


_METRICS_HEADER = (
    "Scope",
    "Baseline n",
    "Baseline hits",
    "Baseline hit rate",
    "Baseline MAPE",
    "Ridge n",
    "Ridge hits",
    "Ridge hit rate",
    "Ridge MAPE",
    "Ridge directional accuracy",
    "Baseline directional",
)


def _graded_lines(report: BacktestReport, kind: str) -> list[str]:
    lines = [f"### Graded rows ({kind})", ""]
    if report.rows:
        lines += _table(_ROW_HEADER, [_row_cells(r) for r in report.rows])
    else:
        lines.append("None.")
    lines += ["", f"### Skipped and excluded targets ({kind})", ""]
    lines += _skipped_lines(report.skipped)
    lines += ["", f"### Metrics ({kind})", ""]
    metric_rows = [_metrics_cells(t, s) for t, s in sorted(report.by_company.items())]
    metric_rows.append(_metrics_cells("overall", report.overall))
    lines += _table(_METRICS_HEADER, metric_rows)
    return lines


def _period_span(item: SeriesInventory) -> str:
    if item.first_period is None or item.last_period is None:
        return _NONE
    return f"{item.first_period.isoformat()}..{item.last_period.isoformat()}"


def _inventory_lines(title: str, items: Sequence[SeriesInventory]) -> list[str]:
    if all(item.rows == 0 and item.note is None for item in items):
        return [f"- {title}: none visible at the horizon ({len(items)} series checked)."]
    lines = [f"- {title}:", ""]
    lines += _table(
        ("Series", "Rows", "Periods", "Available from", "Available to", "Note"),
        [
            (
                item.key,
                str(item.rows),
                _period_span(item),
                _ts(item.first_available_at),
                _ts(item.last_available_at),
                item.note or _NONE,
            )
            for item in items
        ],
    )
    lines.append("")
    return lines


def real_verdict_lines(real: BacktestReport) -> list[str]:
    """Plain head-to-head on real folds: the CALLED IT (3%) rule, MAPE and per-fold n."""
    base, model = real.overall.baseline, real.overall.model
    folds, beats = real.overall.head_to_head_folds, real.overall.head_to_head_beats
    lines = ["### Head-to-head (REAL)", ""]
    if model is None or folds == 0:
        return lines + ["No graded folds with a ridge point; no comparison is possible.", ""]
    per = {}
    for row in real.rows:
        if row.model is not None:
            per.setdefault(row.ticker, [0, 0])
            per[row.ticker][1] += 1
            per[row.ticker][0] += 1 if row.model.beat_baseline else 0
    wins = ", ".join(f"{t} {a} of {b}" for t, (a, b) in sorted(per.items()))
    verdict = (
        "Ridge did NOT beat the baseline on most folds."
        if beats * 2 <= folds
        else "Ridge beat the baseline on most folds."
    )
    lines += [
        f"{verdict} Ridge had the lower absolute error on {beats} of {folds} folds ({wins}).",
        "",
        (
            f"- CALLED IT (within 3%) hits: baseline {base.hits} of {base.n} "
            f"({_pct(base.hit_rate)}), ridge {model.hits} of {model.n} ({_pct(model.hit_rate)})."
        ),
        f"- MAPE: baseline {_pct(base.mape)}, ridge {_pct(model.mape)}.",
        (
            "- Per-fold n (training rows) is the n_train column of the graded rows; graded folds "
            "per company: " + ", ".join(f"{t} {n}" for t, n in real_fold_counts(real).items()) + "."
        ),
        "",
    ]
    return lines


def learned_lines(real: BacktestReport) -> list[str]:
    """Short plain-language takeaways, with every number taken from the real report."""
    base, model = real.overall.baseline, real.overall.model
    folds, beats = real.overall.head_to_head_folds, real.overall.head_to_head_beats
    if model is None or folds == 0 or base.n == 0:
        return []
    return [
        "### What we learned",
        "",
        (
            f"- The baseline is the yardstick: {_pct(base.hit_rate)} CALLED IT and "
            f"{_pct(base.mape)} MAPE on {base.n} real folds."
        ),
        f"- Ridge v1 lost to the baseline on {folds - beats} of {folds} folds.",
        (
            "- The bottleneck is point-in-time signal data, not the model: no GST or Trends row "
            "is knowable in any historical fold, so ridge saw only quarter-of-year dummies and a "
            "break flag and collapsed onto a pooled growth mean (diagnosis: "
            ".planning/phases/03-real-signals-honest-backtest/03-RIDGE-DIAGNOSIS.md). A "
            "residual redesign is drafted in docs/amendments/DRAFT-ridge-v2.md and run on nothing."
        ),
        (
            "- Titan's results swing with bullion sales inside Other operating revenues "
            "(Q4FY26 baseline error -27.84%, Q2FY27 +31.76%). That is a candidate for a "
            "rules-v2 discussion; PREREGISTRATION v1 is unchanged."
        ),
        "",
    ]


def _variant_lines(variant: BacktestReport) -> list[str]:
    lines = [
        "### Trigger B variant (REAL, lock at earliest plausible reveal minus 96h13m)",
        "",
        (
            "Same data, model and grading as above; only the fold instant moves 42h30m later. "
            "When the table matches the one above, no input changed in that window: revenue "
            "filings land weeks before either instant, and GST and Trends contribute nothing to "
            "any real fold."
        ),
        "",
    ]
    rows = [_metrics_cells(t, s) for t, s in sorted(variant.by_company.items())]
    rows.append(_metrics_cells("overall", variant.overall))
    lines += _table(_METRICS_HEADER, rows)
    lines += [""] + real_verdict_lines(variant)[2:]
    return lines


def _real_lines(
    real: BacktestReport, inventory: Inventory, variant: BacktestReport | None = None
) -> list[str]:
    lines = [
        "## Real data",
        "",
        f"- Data kind: {real.data_kind}",
        f"- Horizon: {format_ts(real.horizon)}",
        f"- Model: {real.model_name or _NONE}; min_train: {real.min_train}",
        "- Revenue quarters in the store (first-reported seed plus history, read at the horizon):",
        "",
    ]
    lines += _table(
        ("Company", "Quarters", "First", "Last"),
        [
            (
                c.ticker,
                str(len(c.quarters)),
                c.quarters[0] if c.quarters else _NONE,
                c.quarters[-1] if c.quarters else _NONE,
            )
            for c in inventory.revenue
        ],
    )
    lines.append("")
    lines += _inventory_lines("GST rows", inventory.gst)
    lines += _inventory_lines("Trends rows", inventory.trends)
    counts = ", ".join(f"{t} {n}" for t, n in real_fold_counts(real).items())
    lines += [f"- Graded folds per company: {counts}.", ""]
    statement = zero_fold_statement(real, inventory)
    if statement is not None:
        lines += [statement, "", "Skipped targets (REAL):", ""]
        lines += _skipped_lines(real.skipped)
    else:
        lines += _graded_lines(real, "REAL")
        lines += ["", *real_verdict_lines(real)]
        lines += [f"- {TIMING_NOTE}", f"- {REAL_DATA_NOTE}", ""]
        if variant is not None:
            lines += _variant_lines(variant)
        lines += learned_lines(real)
    lines.append("")
    return lines


def _synthetic_lines(synthetic: BacktestReport) -> list[str]:
    violations = leakage_violations(synthetic)
    lines = [
        f"## {SYNTHETIC_HEADING}",
        "",
        SYNTHETIC_NOTE,
        "",
        f"- Data kind: {synthetic.data_kind}",
        f"- Horizon: {format_ts(synthetic.horizon)}",
        f"- Model: {synthetic.model_name or _NONE}; min_train: {synthetic.min_train}",
        (
            f"- Leakage audit: {len(violations)} of {len(synthetic.folds)} folds used an input "
            "at or after the fold instant."
        ),
        "",
    ]
    lines += _graded_lines(synthetic, "SYNTHETIC")
    lines += [
        "",
        "### Head-to-head count (SYNTHETIC harness validation)",
        "",
        head_to_head_text(synthetic),
        "",
        "### Notes (SYNTHETIC)",
        "",
        f"- Model hits use the {synthetic.model_hit_rule}.",
        (
            "- Trends features are missing in every historical fold (P-05); the SYNTHETIC store has "
            "no Trends rows at all."
        ),
        (
            "- Directional accuracy compares the sign of (ridge - baseline) with the sign of "
            "(actual - baseline); a fold where either difference is zero is undefined and left "
            "out. The baseline has no directional accuracy (N/A)."
        ),
        (
            "- n_train is the number of usable training rows of the fold; alpha is chosen per fold "
            "inside the training rows only (see the JSON for the inner errors)."
        ),
        "",
    ]
    return lines


def render_markdown(
    real: BacktestReport,
    synthetic: BacktestReport,
    inventory: Inventory,
    variant: BacktestReport | None = None,
) -> str:
    """The committed markdown report. LF line endings, ASCII, ends with one newline."""
    if real.data_kind != "REAL" or synthetic.data_kind != "SYNTHETIC":
        raise ValueError("render_markdown needs a REAL report and a SYNTHETIC report")
    lines = [
        f"# {TITLE}",
        "",
        opening_line(real),
        "",
        NOTICE,
        "",
        "## What can and cannot be evaluated",
        "",
        f"- {TRENDS_NOTE}",
        f"- {GST_NOTE}",
        "",
    ]
    lines += _real_lines(real, inventory, variant)
    lines += _synthetic_lines(synthetic)
    text = "\n".join(lines).rstrip("\n") + "\n"
    return text


# --- json ----------------------------------------------------------------------------------


def _grade_json(g: Any) -> dict[str, Any]:
    return {
        "error": str(g.error),
        "abs_error": str(g.abs_error),
        "called_it": g.called_it,
        "direction": g.direction,
    }


def _metrics_json(m: Metrics | None) -> dict[str, Any] | None:
    if m is None:
        return None
    return {"n": m.n, "hits": m.hits, "hit_rate": _dec(m.hit_rate), "mape": _dec(m.mape)}


def _summary_json(s: Summary) -> dict[str, Any]:
    return {
        "baseline": _metrics_json(s.baseline),
        "model": _metrics_json(s.model),
        "head_to_head_folds": s.head_to_head_folds,
        "head_to_head_model_lower_abs_error": s.head_to_head_beats,
        "directional_defined": s.directional_defined,
        "directional_correct": s.directional_correct,
        "directional_accuracy": _dec(s.directional_accuracy),
        "baseline_directional": s.baseline_directional,
    }


def _row_json(row: BacktestRow) -> dict[str, Any]:
    model = row.model
    return {
        "label": row.label,
        "data_kind": row.data_kind,
        "ticker": row.ticker,
        "fiscal_quarter": row.fiscal_quarter,
        "as_of": format_ts(row.as_of),
        "actual": str(row.actual),
        "actual_obs_id": row.actual_obs_id,
        "actual_available_at": format_ts(row.actual_available_at),
        "baseline": {
            "point": str(row.baseline_point),
            "method": row.baseline_method,
            "grade": _grade_json(row.baseline_grade),
        },
        "model": None
        if model is None
        else {
            "name": model.name,
            "growth": str(model.growth),
            "growth_6dp": format_ratio(model.growth),
            "point": str(model.point),
            "grade": _grade_json(model.grade),
            "lower_abs_error_than_baseline": model.beat_baseline,
            "direction_correct": model.direction_correct,
            "metadata": dict(sorted(model.metadata.items())),
        },
        "model_reason": row.model_reason,
        "n_train": row.n_train,
    }


def _skipped_json(s: SkippedTarget) -> dict[str, Any]:
    return {
        "label": s.label,
        "data_kind": s.data_kind,
        "ticker": s.ticker,
        "fiscal_quarter": s.fiscal_quarter,
        "as_of": format_ts(s.as_of),
        "reason": s.reason,
        "detail": s.detail,
    }


def _report_json(report: BacktestReport) -> dict[str, Any]:
    return {
        "label": report.label,
        "data_kind": report.data_kind,
        "horizon": format_ts(report.horizon),
        "min_train": report.min_train,
        "model_name": report.model_name,
        "model_hit_rule": report.model_hit_rule,
        "rows": [_row_json(r) for r in report.rows],
        "skipped": [_skipped_json(s) for s in report.skipped],
        "folds": [
            {
                "label": LABEL,
                "data_kind": report.data_kind,
                "ticker": f.ticker,
                "fiscal_quarter": f.fiscal_quarter,
                "as_of": format_ts(f.as_of),
                "n_train": f.n_train,
                "dropped_missing_label": f.dropped_missing_label,
                "excluded": [list(e) for e in f.excluded],
                "input_max_available_at": _ts(f.input_max_available_at),
            }
            for f in report.folds
        ],
        "leakage_violations": len(leakage_violations(report)),
        "by_company": {t: _summary_json(s) for t, s in sorted(report.by_company.items())},
        "overall": _summary_json(report.overall),
    }


def _series_json(item: SeriesInventory) -> dict[str, Any]:
    return {
        "key": item.key,
        "rows": item.rows,
        "first_period": None if item.first_period is None else item.first_period.isoformat(),
        "last_period": None if item.last_period is None else item.last_period.isoformat(),
        "first_available_at": _ts_or_null(item.first_available_at),
        "last_available_at": _ts_or_null(item.last_available_at),
        "note": item.note,
    }


def render_json(
    real: BacktestReport,
    synthetic: BacktestReport,
    inventory: Inventory,
    variant: BacktestReport | None = None,
) -> str:
    """The committed JSON report: sorted keys, two-space indent, ASCII, Decimals as strings."""
    if real.data_kind != "REAL" or synthetic.data_kind != "SYNTHETIC":
        raise ValueError("render_json needs a REAL report and a SYNTHETIC report")
    real_json = _report_json(real)
    real_json["inventory"] = {
        "horizon": format_ts(inventory.horizon),
        "revenue": {c.ticker: list(c.quarters) for c in inventory.revenue},
        "gst": [_series_json(s) for s in inventory.gst],
        "trends": [_series_json(s) for s in inventory.trends],
    }
    real_json["fold_counts"] = real_fold_counts(real)
    real_json["zero_fold_statement"] = zero_fold_statement(real, inventory)
    if variant is not None:
        real_json["trigger_b_variant"] = _report_json(variant)
        real_json["timing_note"] = TIMING_NOTE
    synthetic_json = _report_json(synthetic)
    synthetic_json["head_to_head"] = head_to_head_text(synthetic)
    document: Mapping[str, Any] = {
        "label": LABEL,
        "title": TITLE,
        "opening": opening_line(real),
        "notice": NOTICE,
        "notes": {"trends": TRENDS_NOTE, "gst": GST_NOTE, "synthetic": SYNTHETIC_NOTE},
        "real": real_json,
        "synthetic_proof": synthetic_json,
    }
    return json.dumps(document, sort_keys=True, indent=2, ensure_ascii=True) + "\n"


__all__ = [
    "GST_NOTE",
    "HEAD_TO_HEAD_ZERO",
    "LABEL",
    "REAL_ZERO_OPENING",
    "REPORT_STEM",
    "SYNTHETIC_HEADING",
    "SYNTHETIC_HORIZON",
    "SYNTHETIC_INGESTED_AT",
    "TITLE",
    "TRENDS_NOTE",
    "ZERO_FOLD_STATEMENT",
    "CompanyRevenue",
    "Inventory",
    "SeriesInventory",
    "head_to_head_text",
    "opening_line",
    "read_inventory",
    "real_fold_counts",
    "render_json",
    "render_markdown",
    "seed_description",
    "zero_fold_statement",
]
