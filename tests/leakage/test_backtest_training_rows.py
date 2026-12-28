"""LEAK-05 / T-03-11: no input behind a backtest fold is known at or after the fold instant.

The store is a reduced SYNTHETIC fixture (DMART and TITAN, revenue Q1FY23..Q2FY27, GST from a
year earlier), loaded into the temp ``migrated_db`` store; every value is invented and every
``source_ref`` lives under ``https://example.invalid/SYNTHETIC/``. Two restated revenue values
are planted for a training quarter (DMART Q1FY25): one at EXACTLY the DMART Q1FY26 fold
instant and one a day later. Neither may reach that fold.

- The correct harness, through the ``reader_cls`` under test, must show no violation. Every
  backtest-mode leaky reader (``--reader=leaky-le``, ``leaky-nofilter``, ``leaky-period``)
  lets a planted or not-yet-public row into some fold and turns the first test red.
  ``leaky-ingested`` is a live-mode leak, caught by the other leakage files.
- The deliberately wrong harness (``LeakyLabelWalkForward``: labels read with ``<=``) must be
  caught by the same check, so the check is proven to bite.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import sqlalchemy as sa
from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.pit.reader import PointInTimeReader
from calledit_data.store.writer import ObservationIn
from nowcaster.backtest import BacktestReport, WalkForward, leakage_violations, lock_instant

from tests.backtest.synthetic_helpers import (
    MeanGrowthModel,
    load_synthetic,
    plant_revenue,
    reader_factory,
    universe,
)
from tests.leakage.leaky_harness import LeakyLabelWalkForward

HORIZON = datetime(2026, 12, 12, 0, 0, 0, tzinfo=UTC)
TICKERS = ("DMART", "TITAN")
FIRST = FiscalQuarter.parse("Q1FY23")
LAST = FiscalQuarter.parse("Q2FY27")
FOLD = ("DMART", "Q1FY26")
TRAIN_QUARTER = FiscalQuarter.parse("Q1FY25")
RESTATED_AT_FOLD = Decimal("300.00")
RESTATED_A_DAY_LATER = Decimal("600.00")


def _restated(value: Decimal, at: datetime, tag: str) -> ObservationIn:
    return ObservationIn(
        series_key="rev.consolidated.DMART",
        period_date=TRAIN_QUARTER.end,
        value=value,
        available_at=at,
        availability_basis="exchange_timestamp",
        source_ref=f"https://example.invalid/SYNTHETIC/revenue/DMART/{TRAIN_QUARTER.label}/{tag}",
        vintage="restated",
        source_kind="seed_csv",
    )


def _store(engine: sa.Engine) -> tuple[datetime, Decimal]:
    """Load the reduced SYNTHETIC store and plant the two restatements; return (T, first value)."""
    rows = load_synthetic(engine, FIRST, LAST, TICKERS)
    first = next(
        r.value
        for r in rows
        if r.series_key == "rev.consolidated.DMART" and r.period_date == TRAIN_QUARTER.end
    )
    fold_at = lock_instant(universe().company("DMART"), FiscalQuarter.parse(FOLD[1]))
    plant_revenue(
        engine,
        [
            _restated(first + RESTATED_AT_FOLD, fold_at, "restated-at-fold"),
            _restated(first + RESTATED_A_DAY_LATER, fold_at + timedelta(days=1), "a-day-later"),
        ],
    )
    return fold_at, first


def _run(harness_cls: type[WalkForward], factory: object) -> BacktestReport:
    u = universe()
    harness = harness_cls(
        [u.company(t) for t in TICKERS],
        u.breaks,
        factory,  # type: ignore[arg-type]
        HORIZON,
        "SYNTHETIC",
        model=MeanGrowthModel(),
    )
    return harness.run()


def test_no_fold_input_is_known_at_or_after_the_fold_instant(
    migrated_db: sa.Engine, reader_cls: type[PointInTimeReader]
) -> None:
    fold_at, first = _store(migrated_db)
    report = _run(WalkForward, reader_factory(migrated_db, reader_cls))

    assert report.folds, "the reduced SYNTHETIC store must yield folds"
    assert leakage_violations(report) == ()
    for fold in report.folds:
        assert fold.input_max_available_at is not None
        assert fold.input_max_available_at < fold.as_of, (fold.ticker, fold.fiscal_quarter)

    # The planted fold saw the first-reported label of the training quarter, not a restatement.
    target = next(f for f in report.folds if (f.ticker, f.fiscal_quarter) == FOLD)
    assert target.as_of == fold_at
    used = next(
        t for t in target.training if (t.ticker, t.fiscal_quarter) == ("DMART", TRAIN_QUARTER)
    )
    assert used.label_obs[0].value == first
    # A later fold legitimately sees the latest restatement once it is public.
    later = next(f for f in report.folds if (f.ticker, f.fiscal_quarter) == ("DMART", "Q2FY26"))
    seen = next(
        t for t in later.training if (t.ticker, t.fiscal_quarter) == ("DMART", TRAIN_QUARTER)
    )
    assert seen.label_obs[0].value == first + RESTATED_A_DAY_LATER


def test_the_check_catches_a_harness_that_reads_labels_with_le(migrated_db: sa.Engine) -> None:
    """Meta: the wrong harness (labels at T + 1 s) must be flagged at the planted fold."""
    fold_at, _ = _store(migrated_db)
    report = _run(LeakyLabelWalkForward, reader_factory(migrated_db, PointInTimeReader))

    violations = leakage_violations(report)
    assert violations, "the leakage check failed to catch labels read with <="
    named = [v for v in violations if (v.ticker, v.fiscal_quarter) == FOLD]
    assert named, [(v.ticker, v.fiscal_quarter) for v in violations]
    assert named[0].as_of == fold_at
    assert named[0].input_max_available_at == fold_at
    assert all(
        v.input_max_available_at is not None and v.input_max_available_at >= v.as_of
        for v in violations
    )
