"""LEAK-01 for forward-collected series: rows that are not knowable at the cutoff must not move
what the reader returns, whatever the collector wrote later.

A forward series is built through the production writer, so every row obeys the forward
invariants (basis ``collector_fetch_time``, ``0 <= ingested_at - available_at <= 30 min``).
The perturbed store then gains rows the reader must not see at the cutoff:

- backtest and live: rows available exactly at the cutoff, one second later, a day later, and a
  later "rerun" of an already-known period with a different value (the period date is old, the
  availability is not: a reader that filters on the period leaks it);
- live only: a row available before the cutoff but ingested after it.

The test takes ``reader_cls``, so ``--reader=<leaky variant>`` turns it red too (tests/meta).
A control proves a row that IS knowable before the cutoff does change the read.

All values and instants are SYNTHETIC literals; nothing reads the wall clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa
from calledit_data.pit.reader import Mode, Observation, PointInTimeReader
from calledit_data.store.writer import (
    FORWARD_MAX_INGEST_LAG,
    ObservationIn,
    ensure_series,
    insert_observations,
)
from hypothesis import Phase, given, settings
from hypothesis import strategies as st

from tests.leakage.store_helpers import SENTINEL, fresh_store

KEY = "rank.appstore.zomato"
CUTOFF = datetime(2026, 12, 6, 0, 0, 0, tzinfo=UTC)
FETCH_TIME_OF_DAY = timedelta(hours=3, minutes=30)
LAG = timedelta(seconds=5)
MODES: tuple[Mode, ...] = ("backtest", "live")


@dataclass(frozen=True)
class Stamped:
    row: ObservationIn
    ingested_at: datetime


def _row(period: date, value: Decimal, available_at: datetime) -> ObservationIn:
    return ObservationIn(
        series_key=KEY,
        period_date=period,
        value=value,
        available_at=available_at,
        availability_basis="collector_fetch_time",
        source_ref="synthetic-forward-source",
        vintage="first_reported",
        source_kind="forward_collected",
    )


def _daily_history() -> list[Stamped]:
    """Five daily fetches before the cutoff, each ingested five seconds after its fetch."""
    rows = []
    for back in range(5, 0, -1):
        day = CUTOFF.date() - timedelta(days=back)
        fetched = datetime.combine(day, datetime.min.time(), UTC) + FETCH_TIME_OF_DAY
        rows.append(Stamped(_row(day, Decimal(10 + back), fetched), fetched + LAG))
    return rows


def _future_rows(extra_offset: timedelta = timedelta(0)) -> list[Stamped]:
    """Rows not knowable at CUTOFF in either mode."""
    old_day = CUTOFF.date() - timedelta(days=1)
    out = []
    for offset in (
        timedelta(0),  # exactly at the cutoff: strict < means it is not known yet
        timedelta(seconds=1),
        timedelta(days=1),
        extra_offset,
    ):
        at = CUTOFF + offset
        out.append(Stamped(_row(at.date(), SENTINEL, at), at + LAG))
    # A later rerun of an old period: old period_date, new availability, different value.
    rerun_at = CUTOFF + timedelta(hours=6)
    out.append(Stamped(_row(old_day, SENTINEL, rerun_at), rerun_at + LAG))
    return out


def _late_ingest_row() -> Stamped:
    """Available before the cutoff but only ingested after it (valid: lag 15 minutes)."""
    at = CUTOFF - timedelta(minutes=10)
    stamp = CUTOFF + timedelta(minutes=5)
    assert stamp - at <= FORWARD_MAX_INGEST_LAG
    return Stamped(_row(CUTOFF.date() - timedelta(days=2), SENTINEL, at), stamp)


def _build(rows: list[Stamped]) -> sa.Engine:
    engine = fresh_store()
    with engine.begin() as conn:
        ensure_series(conn, KEY, "appstore", "rank", "zomato", "rank", "daily", "forward_collected")
        for item in rows:
            insert_observations(conn, [item.row], item.ingested_at)
    return engine


def _read(
    reader_cls: type[PointInTimeReader], engine: sa.Engine, as_of: datetime, mode: Mode
) -> tuple[tuple, ...]:
    """The observable result of a read, without store-assigned row ids."""
    rows: tuple[Observation, ...] = reader_cls(engine, as_of, mode).series(KEY)
    return tuple(
        (r.period_date, r.value, r.available_at, r.ingested_at, r.content_hash, r.source_kind)
        for r in rows
    )


@pytest.mark.parametrize("mode", MODES)
def test_future_forward_rows_do_not_move_the_read(
    reader_cls: type[PointInTimeReader], mode: Mode
) -> None:
    history = _daily_history()
    perturbed = [*history, *_future_rows()]
    if mode == "live":
        perturbed.append(_late_ingest_row())
    clean_engine, perturbed_engine = _build(history), _build(perturbed)
    try:
        clean = _read(reader_cls, clean_engine, CUTOFF, mode)
        assert len(clean) == 5
        assert _read(reader_cls, perturbed_engine, CUTOFF, mode) == clean
        assert SENTINEL not in {row[1] for row in clean}
    finally:
        clean_engine.dispose()
        perturbed_engine.dispose()


@pytest.mark.parametrize("mode", MODES)
def test_a_forward_row_known_before_the_cutoff_does_change_the_read(
    reader_cls: type[PointInTimeReader], mode: Mode
) -> None:
    """Control: the invariance above is not vacuous, a knowable row is visible."""
    history = _daily_history()
    at = CUTOFF - timedelta(minutes=10)
    known = Stamped(_row(CUTOFF.date() - timedelta(days=1), Decimal(77), at), at + LAG)
    clean_engine, with_known = _build(history), _build([*history, known])
    try:
        clean = _read(reader_cls, clean_engine, CUTOFF, mode)
        after = _read(reader_cls, with_known, CUTOFF, mode)
        assert after != clean
        # The later vintage of that period wins from its availability instant on.
        assert {r[0]: r[1] for r in after}[known.row.period_date] == Decimal(77)
    finally:
        clean_engine.dispose()
        with_known.dispose()


@settings(max_examples=8, phases=(Phase.generate,))
@given(
    offset_s=st.integers(min_value=0, max_value=3 * 86_400),
    cutoff_shift_s=st.integers(min_value=-3_600, max_value=3_600),
    mode=st.sampled_from(MODES),
)
def test_random_future_offsets_never_move_the_read(
    reader_cls: type[PointInTimeReader], offset_s: int, cutoff_shift_s: int, mode: Mode
) -> None:
    cutoff = CUTOFF + timedelta(seconds=cutoff_shift_s)
    history = _daily_history()
    at = cutoff + timedelta(seconds=offset_s)
    future = Stamped(_row(at.date(), SENTINEL, at), at + LAG)
    clean_engine, perturbed_engine = _build(history), _build([*history, future])
    try:
        expected = _read(reader_cls, clean_engine, cutoff, mode)
        assert _read(reader_cls, perturbed_engine, cutoff, mode) == expected
    finally:
        clean_engine.dispose()
        perturbed_engine.dispose()
