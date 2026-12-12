"""Hand-built rows for the ridge tests, and a small SYNTHETIC ridge backtest.

The hand-built values are made up for the unit tests of the model's arithmetic; they never
reach a store, a report or the ledger. ``small_synthetic_report`` runs the harness on the
SYNTHETIC in-memory store (``nowcaster.synthetic``), never on real or configured data.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.pit.reader import PointInTimeReader
from nowcaster.backtest import BacktestReport, TrainingRow, WalkForward
from nowcaster.backtest_report import SYNTHETIC_HORIZON, SYNTHETIC_INGESTED_AT
from nowcaster.features import FEATURE_NAMES, FeatureRow, FeatureValue
from nowcaster.ridge import RidgeGrowthModel
from nowcaster.synthetic import synthetic_store

from tests.backtest.synthetic_helpers import universe

T0 = datetime(2024, 1, 1, tzinfo=UTC)


def feature_row(
    values: Mapping[str, Decimal | None],
    ticker: str = "DMART",
    quarter: str = "Q1FY25",
    as_of: datetime = T0,
) -> FeatureRow:
    """A FeatureRow with ``values`` (absent names are missing)."""
    items = tuple(FeatureValue(name, values.get(name), (), "test") for name in FEATURE_NAMES)
    return FeatureRow(
        ticker=ticker,
        fiscal_quarter=quarter,
        as_of=as_of,
        mode="backtest",
        values=items,
        max_input_available_at=None,
        canonical="test",
        sha256="0" * 64,
    )


def training_row(
    index: int, values: Mapping[str, Decimal | None], growth: Decimal, ticker: str = "DMART"
) -> TrainingRow:
    """Training row ``index`` in lock order: its own lock is ``T0 + index`` weeks."""
    quarter = FiscalQuarter.parse("Q1FY22").shift(index)
    as_of = T0 + timedelta(weeks=index)
    return TrainingRow(
        ticker=ticker,
        fiscal_quarter=quarter,
        features_as_of=as_of,
        features=feature_row(values, ticker, quarter.label, as_of),
        growth=growth,
        label_obs=(),  # type: ignore[arg-type]  # the model never reads the label observations
    )


def linear_rows(n: int, slope: Decimal = Decimal("0.5")) -> list[TrainingRow]:
    """``growth = slope x gst_nat_yoy`` exactly, with dyadic values (exact in float)."""
    rows = []
    for i in range(n):
        x = Decimal(i % 7) / Decimal(8) - Decimal("0.25")
        values = {"gst_nat_yoy": x, "q_of_fy_2": Decimal(i % 2)}
        rows.append(training_row(i, values, slope * x))
    return rows


def small_synthetic_report() -> BacktestReport:
    """SYNTHETIC: DMART only, its own in-memory store, ridge with the four alphas."""
    u = universe()
    engine = synthetic_store(
        SYNTHETIC_INGESTED_AT,
        first=FiscalQuarter.parse("Q1FY22"),
        last=FiscalQuarter.parse("Q2FY27"),
        tickers=("DMART",),
    )
    try:
        return WalkForward(
            [u.company("DMART")],
            u.breaks,
            lambda as_of: PointInTimeReader(engine, as_of, "backtest"),
            SYNTHETIC_HORIZON,
            "SYNTHETIC",
            model=RidgeGrowthModel(),
        ).run()
    finally:
        engine.dispose()
