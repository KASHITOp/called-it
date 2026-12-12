"""The walk-forward harness (BACK-01, BACK-02, LEAK-05), proven on the SYNTHETIC fixture.

Every store in this file is the temp ``migrated_db`` store. The revenue and GST in it are
SYNTHETIC (``nowcaster.synthetic``), clearly labelled and never presented as real; the one
exception is the real-seed test, which loads the canonical verified seed CSV to state the
history limit (P-13) and asserts that nothing at all can be graded from it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

import sqlalchemy as sa
from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.calendar.reveal import earliest_plausible_reveal
from calledit_data.pit.reader import PointInTimeReader
from calledit_data.store.writer import ObservationIn
from nowcaster.backtest import (
    FINAL_LOCK_LEAD,
    LABEL,
    REASON_NO_ACTUAL,
    BacktestReport,
    Metrics,
    WalkForward,
    lock_instant,
    metrics_for,
    summarise,
)
from nowcaster.baseline import REASON_MISSING, BaselineResult, compute_baseline
from nowcaster.grading import grade

from tests.backtest.synthetic_helpers import (
    load_synthetic,
    plant_revenue,
    reader_factory,
    universe,
)

D = Decimal
HORIZON = datetime(2026, 12, 12, 0, 0, 0, tzinfo=UTC)
# After the DMART (28 Dec) and TITAN (29 Dec) Q3FY27 locks, before ETERNAL's (3 Jan 2027).
LATE_HORIZON = datetime(2026, 12, 30, 0, 0, 0, tzinfo=UTC)


def _run(engine: sa.Engine, horizon: datetime = HORIZON, **kwargs: object) -> BacktestReport:
    u = universe()
    harness = WalkForward(
        u.enabled(),
        u.breaks,
        reader_factory(engine),
        horizon,
        "SYNTHETIC",
        **kwargs,  # type: ignore[arg-type]
    )
    return harness.run()


def _values(rows: tuple[ObservationIn, ...], ticker: str) -> dict[str, Decimal]:
    key = f"rev.consolidated.{ticker}"
    return {
        FiscalQuarter.containing(r.period_date).label: r.value for r in rows if r.series_key == key
    }


# --- Task 1: the tracer ------------------------------------------------------------------


def test_synthetic_run_is_labelled_backtest_and_graded(migrated_db: sa.Engine) -> None:
    rows = load_synthetic(migrated_db)
    report = _run(migrated_db)

    assert report.label == LABEL == "BACKTEST"
    assert report.data_kind == "SYNTHETIC"
    assert report.horizon == HORIZON
    assert report.rows, "the SYNTHETIC store must yield graded rows"
    assert all(r.label == LABEL and r.data_kind == "SYNTHETIC" for r in report.rows)
    assert all(s.label == LABEL and s.data_kind == "SYNTHETIC" for s in report.skipped)

    dmart = [r for r in report.rows if r.ticker == "DMART"]
    assert dmart[0].fiscal_quarter == "Q1FY24"  # the first with Q-8..Q-1 (Q1FY22..Q4FY23)
    assert {r.ticker for r in report.rows} == {"DMART", "ETERNAL", "TITAN"}

    u = universe()
    truth = {t: _values(rows, t) for t in ("DMART", "ETERNAL", "TITAN")}
    for row in report.rows:
        company = u.company(row.ticker)
        quarter = FiscalQuarter.parse(row.fiscal_quarter)
        assert row.as_of == lock_instant(company, quarter)
        assert row.actual == truth[row.ticker][row.fiscal_quarter]
        assert row.actual_available_at > row.as_of
        baseline = compute_baseline(
            company, quarter, PointInTimeReader(migrated_db, row.as_of, "backtest"), u.breaks
        )
        assert isinstance(baseline, BaselineResult)
        assert row.baseline_point == baseline.point
        assert row.baseline_grade == grade(baseline.point, row.actual)
        assert row.model is None


def test_as_of_is_the_final_lock_offset_and_skips_are_never_graded(
    migrated_db: sa.Engine,
) -> None:
    load_synthetic(migrated_db)
    report = _run(migrated_db, LATE_HORIZON)
    u = universe()

    for item in (*report.rows, *report.skipped):
        company = u.company(item.ticker)
        quarter = FiscalQuarter.parse(item.fiscal_quarter)
        expected = earliest_plausible_reveal(quarter, company.reveal_offset_days) - timedelta(
            hours=72, minutes=43
        )
        assert item.as_of == expected
    assert timedelta(hours=72, minutes=43) == FINAL_LOCK_LEAD

    skipped = {(s.ticker, s.fiscal_quarter): s for s in report.skipped}
    graded = {(r.ticker, r.fiscal_quarter) for r in report.rows}
    assert not graded & set(skipped)

    # Locked before the horizon but not yet reported: listed, never graded.
    assert skipped[("DMART", "Q3FY27")].reason == REASON_NO_ACTUAL
    assert skipped[("TITAN", "Q3FY27")].reason == REASON_NO_ACTUAL
    assert ("ETERNAL", "Q3FY27") not in skipped  # its lock (3 Jan 2027) is after the horizon

    # The baseline needs Q-8..Q-1: the first eight quarters are refused, with the quarters named.
    for label in ("Q1FY22", "Q2FY22", "Q3FY22", "Q4FY22", "Q1FY23", "Q4FY23"):
        entry = skipped[("DMART", label)]
        assert entry.reason == REASON_MISSING
        assert entry.detail.startswith(FiscalQuarter.parse(label).shift(-8).label)
    assert ("DMART", "Q1FY24") in graded


def test_actual_is_the_first_reported_value(migrated_db: sa.Engine) -> None:
    """A later restatement is visible to later folds but never re-grades (section 9)."""
    rows = load_synthetic(migrated_db)
    first = _values(rows, "DMART")["Q1FY25"]
    q = FiscalQuarter.parse("Q1FY25")
    plant_revenue(
        migrated_db,
        [
            ObservationIn(
                series_key="rev.consolidated.DMART",
                period_date=q.end,
                value=first + D("500.00"),
                available_at=datetime(2025, 3, 1, 6, 0, 0, tzinfo=UTC),
                availability_basis="exchange_timestamp",
                source_ref="https://example.invalid/SYNTHETIC/revenue/DMART/Q1FY25/restated",
                vintage="restated",
                source_kind="seed_csv",
            )
        ],
    )
    report = _run(migrated_db)
    row = next(r for r in report.rows if (r.ticker, r.fiscal_quarter) == ("DMART", "Q1FY25"))
    assert row.actual == first
    assert row.baseline_grade == grade(row.baseline_point, first)


def test_metrics_are_exact_decimals(migrated_db: sa.Engine) -> None:
    load_synthetic(migrated_db)
    report = _run(migrated_db)

    # A three-row slice, recomputed by hand.
    three = report.rows[:3]
    grades = [r.baseline_grade for r in three]
    hits = sum(1 for g in grades if g.called_it)
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_EVEN
        expected_rate = D(hits) / D(3)
        expected_mape = (grades[0].abs_error + grades[1].abs_error + grades[2].abs_error) / D(3)
    summary = summarise(three, with_model=False)
    assert summary.baseline == Metrics(n=3, hits=hits, hit_rate=expected_rate, mape=expected_mape)
    assert summary.model is None
    assert summary.baseline_directional == "N/A"

    # Literal values: 3% is in, 10% is out, -2% is in.
    literal = metrics_for(
        [grade(D("103"), D("100")), grade(D("110"), D("100")), grade(D("98"), D("100"))]
    )
    assert literal == Metrics(
        n=3, hits=2, hit_rate=D("0.6666666666666666666666666667"), mape=D("0.05")
    )
    assert metrics_for([]) == Metrics(n=0, hits=0, hit_rate=None, mape=None)

    # Per-company and overall metrics are exactly these recomputations.
    for ticker, company_summary in report.by_company.items():
        company_rows = [r for r in report.rows if r.ticker == ticker]
        assert company_summary.baseline == metrics_for([r.baseline_grade for r in company_rows])
    assert report.overall.baseline == metrics_for([r.baseline_grade for r in report.rows])
    assert report.overall.baseline.n == len(report.rows)
    assert sum(s.baseline.n for s in report.by_company.values()) == len(report.rows)
