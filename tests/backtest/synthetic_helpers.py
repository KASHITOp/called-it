"""Load the SYNTHETIC backtest fixture into a test store, and a test-only growth model.

Every value loaded here is SYNTHETIC (``nowcaster.synthetic``), never real revenue or GST, and
every ``source_ref`` lives under ``https://example.invalid/SYNTHETIC/``. Rows go in through the
production writer (``ensure_series`` then ``insert_observations``, SQLAlchemy Core), and only
into the engine a test passes in, which is always the temp ``migrated_db`` store.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Final

import sqlalchemy as sa
from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.db.schema import observations, series
from calledit_data.pit.reader import PointInTimeReader
from calledit_data.store.writer import ObservationIn, ensure_series, insert_observations
from nowcaster.backtest import GrowthPrediction, TrainingRow
from nowcaster.features import FeatureRow
from nowcaster.synthetic import (
    DEFAULT_FIRST,
    DEFAULT_LAST,
    SYNTHETIC_TICKERS,
    revenue_series_meta,
    synthetic_rows,
)
from nowcaster.universe import Universe, load_universe

from tests.conftest import REPO_ROOT

UNIVERSE_PATH = REPO_ROOT / "config" / "universe.toml"
INGESTED_AT: Final = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)


def universe() -> Universe:
    return load_universe(UNIVERSE_PATH)


def load_synthetic(
    engine: sa.Engine,
    first: FiscalQuarter = DEFAULT_FIRST,
    last: FiscalQuarter = DEFAULT_LAST,
    tickers: tuple[str, ...] = SYNTHETIC_TICKERS,
) -> tuple[ObservationIn, ...]:
    """Insert the SYNTHETIC rows into the test store ``engine``; return the rows."""
    data = synthetic_rows(first, last, tickers)
    with engine.begin() as conn:
        for key in sorted(data.series):
            ensure_series(conn, key, **data.series[key])
        insert_observations(conn, data.rows, INGESTED_AT)
    return data.rows


def plant_revenue(engine: sa.Engine, rows: Sequence[ObservationIn]) -> None:
    """Insert extra SYNTHETIC revenue rows (restatements), each stamped at its availability."""
    with engine.begin() as conn:
        for key in sorted({row.series_key for row in rows}):
            ensure_series(conn, key, **revenue_series_meta(key.rsplit(".", 1)[-1]))
        for row in rows:
            insert_observations(conn, [row], row.available_at)


def reader_factory(
    engine: sa.Engine, reader_cls: type[PointInTimeReader] = PointInTimeReader
) -> Callable[[datetime], PointInTimeReader]:
    def make(as_of: datetime) -> PointInTimeReader:
        return reader_cls(engine, as_of, "backtest")

    return make


def observation_count(engine: sa.Engine) -> int:
    query = sa.select(sa.func.count()).select_from(
        observations.join(series, observations.c.series_id == series.c.series_id)
    )
    with engine.connect() as conn:
        return int(conn.execute(query).scalar_one())


class MeanGrowthModel:
    """TEST-ONLY model: predicts the mean training growth. Exists to exercise the model hook."""

    name = "test-mean-growth"

    def __init__(self) -> None:
        self.calls: list[tuple[tuple[TrainingRow, ...], FeatureRow]] = []

    def fit_predict(
        self, train_rows: Sequence[TrainingRow], target_features: FeatureRow
    ) -> GrowthPrediction:
        self.calls.append((tuple(train_rows), target_features))
        with localcontext() as ctx:
            ctx.prec = 28
            ctx.rounding = ROUND_HALF_EVEN
            mean = sum((row.growth for row in train_rows), Decimal(0)) / len(train_rows)
        return GrowthPrediction(growth=mean, metadata={"n_train": str(len(train_rows))})
