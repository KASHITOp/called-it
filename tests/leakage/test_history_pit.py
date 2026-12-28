"""Leakage tests for the extended revenue history (``data/history``).

The history reaches the model only through ``PointInTimeReader``, keyed on ``available_at``:

- a row is invisible before its ``available_at`` (and at exactly that instant: strict ``<``);
- a restated value never appears before its own filing, so a call made between the first report
  and the restatement still sees the first-reported number;
- a value loaded after the call instant is invisible in live mode (``ingested_at``).

Every deliberately leaky reader (``--reader=leaky-*``) must fail this file, which
``tests/meta/test_history_leakage_catches_leaks.py`` asserts with exit code exactly 1.

The real history rows are read from ``data/history`` (all ``verified = N`` today, so they are
loaded with ``allow_unverified=True``: this exercises the point-in-time rule, not the numbers).
The restatement cases use SYNTHETIC values.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa
from calledit_data.history import (
    HISTORY_CSV,
    HistoryRow,
    history_observations,
    load_history,
    parse_history_csv,
)
from calledit_data.pit.reader import PointInTimeReader

from tests.conftest import REPO_ROOT
from tests.leakage.store_helpers import add_observations, fresh_store

ONE_US = timedelta(microseconds=1)
INGESTED = datetime(2026, 12, 1, 0, 0, 0, tzinfo=UTC)
ReaderFactory = Callable[..., PointInTimeReader]

REAL_ROWS = parse_history_csv(REPO_ROOT / HISTORY_CSV)


@pytest.fixture
def make_reader(reader_cls: type[PointInTimeReader]) -> ReaderFactory:
    def build(engine: sa.Engine, as_of: datetime, mode: str = "backtest") -> PointInTimeReader:
        return reader_cls(engine, as_of, mode)  # type: ignore[arg-type]

    return build


def _key(row: HistoryRow) -> str:
    return f"rev.consolidated.{row.ticker}"


def _store(rows: list[HistoryRow]) -> sa.Engine:
    engine = fresh_store()
    add_observations(engine, history_observations(rows, allow_unverified=True), INGESTED)
    return engine


@pytest.fixture(scope="module")
def real_engine() -> sa.Engine:
    return _store(list(REAL_ROWS))


def _quarters(reader: PointInTimeReader, row: HistoryRow) -> dict[str, Decimal]:
    return {o.period_date.isoformat(): o.value for o in reader.series(_key(row))}


@pytest.mark.parametrize("row", REAL_ROWS, ids=lambda r: f"{r.ticker}-{r.fiscal_quarter}")
def test_a_history_row_is_invisible_before_and_at_its_available_at(
    row: HistoryRow, real_engine: sa.Engine, make_reader: ReaderFactory
) -> None:
    period = row.period_end.isoformat()
    for as_of in (
        row.available_at - timedelta(days=3),
        row.available_at - ONE_US,
        row.available_at,
    ):
        assert period not in _quarters(make_reader(real_engine, as_of), row), as_of.isoformat()


@pytest.mark.parametrize("row", REAL_ROWS, ids=lambda r: f"{r.ticker}-{r.fiscal_quarter}")
def test_a_history_row_is_visible_just_after_its_available_at(
    row: HistoryRow, real_engine: sa.Engine, make_reader: ReaderFactory
) -> None:
    seen = _quarters(make_reader(real_engine, row.available_at + ONE_US), row)
    assert seen[row.period_end.isoformat()] == row.value


def test_a_quarter_that_has_ended_is_not_known_until_its_filing(
    real_engine: sa.Engine, make_reader: ReaderFactory
) -> None:
    """The day after quarter end is not the day the number was public (filings come weeks later)."""
    for row in REAL_ROWS:
        as_of = datetime.combine(row.period_end, datetime.min.time(), UTC) + timedelta(days=2)
        assert row.period_end.isoformat() not in _quarters(make_reader(real_engine, as_of), row)


def test_the_history_reveals_one_quarter_at_a_time(
    real_engine: sa.Engine, make_reader: ReaderFactory
) -> None:
    for ticker in sorted({r.ticker for r in REAL_ROWS}):
        mine = sorted((r for r in REAL_ROWS if r.ticker == ticker), key=lambda r: r.available_at)
        for known, row in enumerate(mine, start=1):
            reader = make_reader(real_engine, row.available_at + ONE_US)
            assert len(_quarters(reader, row)) == known, (ticker, row.fiscal_quarter)


def _restated_pair() -> tuple[HistoryRow, HistoryRow]:
    first = replace(REAL_ROWS[0], value=Decimal("1000.00"), verified="N", vintage="first_reported")
    restated = replace(
        first,
        value=Decimal("1100.00"),
        vintage="restated",
        available_at=first.available_at + timedelta(days=370),
    )
    return first, restated


def test_a_restated_value_never_appears_before_its_own_filing(
    make_reader: ReaderFactory,
) -> None:
    first, restated = _restated_pair()
    engine = _store([first, restated])
    period = first.period_end.isoformat()
    before_first = make_reader(engine, first.available_at - ONE_US)
    assert period not in _quarters(before_first, first)
    for as_of in (
        first.available_at + ONE_US,
        restated.available_at - timedelta(days=1),
        restated.available_at - ONE_US,
        restated.available_at,
    ):
        assert _quarters(make_reader(engine, as_of), first)[period] == Decimal("1000.00"), (
            as_of.isoformat()
        )
    after = make_reader(engine, restated.available_at + ONE_US)
    assert _quarters(after, first)[period] == Decimal("1100.00")


def test_a_restatement_is_a_new_row_not_an_overwrite(make_reader: ReaderFactory) -> None:
    first, restated = _restated_pair()
    engine = _store([first, restated])
    with engine.connect() as conn:
        count = conn.execute(sa.text("select count(*) from observations")).scalar_one()
    assert count == 2


def test_a_value_loaded_after_the_call_instant_is_invisible_in_live_mode(
    make_reader: ReaderFactory,
) -> None:
    row = replace(REAL_ROWS[0], verified="N")
    engine = fresh_store()
    ingested_late = row.available_at + timedelta(days=30)
    add_observations(engine, history_observations([row], allow_unverified=True), ingested_late)
    as_of = row.available_at + timedelta(days=1)  # public by then, but not yet loaded
    assert row.period_end.isoformat() not in _quarters(make_reader(engine, as_of, "live"), row)
    assert row.period_end.isoformat() in _quarters(make_reader(engine, as_of, "backtest"), row)


def test_the_history_loader_stamps_ingestion_so_a_live_read_before_loading_sees_nothing(
    make_reader: ReaderFactory,
) -> None:
    """Through the real loader: rows loaded at ``now`` are public earlier (``available_at``) but
    were not in the store before ``now``, so a live read before ``now`` must not see them."""
    now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
    engine = fresh_store()
    assert load_history(engine, REPO_ROOT / HISTORY_CSV, now=now) == len(REAL_ROWS)
    row = REAL_ROWS[-1]
    before_load = now - timedelta(days=1)
    assert row.available_at < before_load
    assert row.period_end.isoformat() not in _quarters(
        make_reader(engine, before_load, "live"), row
    )
    assert row.period_end.isoformat() in _quarters(
        make_reader(engine, before_load, "backtest"), row
    )
    assert row.period_end.isoformat() in _quarters(make_reader(engine, now + ONE_US, "live"), row)
