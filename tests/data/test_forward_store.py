"""D-10 / D-12: a forward-collected observation is point-in-time correct and cannot be
back-dated, future-dated or overwritten.

All values and instants here are SYNTHETIC test data (literals; nothing reads the wall clock).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa
from calledit_data.calendar.reveal import (
    AVAILABILITY_BASES,
    COLLECTOR_FETCH_TIME,
    OBSERVATION_BASES,
    event_early_bound,
)
from calledit_data.db.schema import observations
from calledit_data.pit.reader import PointInTimeReader
from calledit_data.seed.loader import SeedCompanyRules, parse_seed_csv
from calledit_data.store.writer import (
    FORWARD_MAX_INGEST_LAG,
    ObservationIn,
    RevealEventIn,
    StoreError,
    ensure_series,
    insert_observations,
    insert_reveal_events,
)

from tests.conftest import REPO_ROOT

KEY = "rank.appstore.zomato"
T = datetime(2026, 12, 1, 3, 30, 0, tzinfo=UTC)
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "seed_fixture_SYNTHETIC.csv"

FWD = ObservationIn(
    series_key=KEY,
    period_date=date(2026, 12, 1),
    value=Decimal(12),
    available_at=T,
    availability_basis=COLLECTOR_FETCH_TIME,
    source_ref="synthetic-forward-source",
    vintage="first_reported",
    source_kind="forward_collected",
)


def _write(engine: sa.Engine, rows: list[ObservationIn], ingested_at: datetime) -> int:
    with engine.begin() as conn:
        ensure_series(conn, KEY, "appstore", "rank", "zomato", "rank", "daily", "forward_collected")
        return insert_observations(conn, rows, ingested_at)


def _count(engine: sa.Engine) -> int:
    with engine.connect() as conn:
        return conn.execute(sa.select(sa.func.count()).select_from(observations)).scalar_one()


def _values(engine: sa.Engine, as_of: datetime, mode: str) -> list[Decimal]:
    reader = PointInTimeReader(engine, as_of, mode)  # type: ignore[arg-type]
    return [o.value for o in reader.series(KEY)]


# --- Test 1: the tracer ----------------------------------------------------------------


def test_forward_row_travels_writer_store_and_reader(migrated_sqlite: sa.Engine) -> None:
    assert _write(migrated_sqlite, [FWD], T + timedelta(seconds=5)) == 1
    # Live: not known until it was both available and ingested.
    assert _values(migrated_sqlite, T + timedelta(seconds=2), "live") == []
    assert _values(migrated_sqlite, T + timedelta(seconds=10), "live") == [Decimal("12.000000")]
    # Backtest: available_at < as_of is enough.
    assert _values(migrated_sqlite, T + timedelta(seconds=1), "backtest") == [Decimal("12.000000")]
    # Strictly before: not yet known, in either mode.
    assert _values(migrated_sqlite, T, "backtest") == []


def test_forward_row_keeps_its_kind_and_basis(migrated_sqlite: sa.Engine) -> None:
    _write(migrated_sqlite, [FWD], T + timedelta(seconds=5))
    reader = PointInTimeReader(migrated_sqlite, T + timedelta(hours=1), "live")
    (row,) = reader.series(KEY)
    assert row.source_kind == "forward_collected"
    assert row.availability_basis == COLLECTOR_FETCH_TIME
    assert row.vintage == "first_reported"


# --- Tests 2 and 3: neither future-dated nor back-dated --------------------------------


@pytest.mark.parametrize(
    "lag",
    [timedelta(seconds=-1), timedelta(microseconds=-1), timedelta(hours=-6)],
    ids=["1s-early", "1us-early", "6h-early"],
)
def test_future_dated_forward_row_is_refused(migrated_sqlite: sa.Engine, lag: timedelta) -> None:
    with pytest.raises(StoreError, match="future-dated"):
        _write(migrated_sqlite, [FWD], T + lag)
    assert _count(migrated_sqlite) == 0


@pytest.mark.parametrize(
    "lag",
    [FORWARD_MAX_INGEST_LAG + timedelta(microseconds=1), timedelta(hours=3), timedelta(days=2)],
    ids=["30min+1us", "3h", "2d"],
)
def test_back_dated_forward_row_is_refused(migrated_sqlite: sa.Engine, lag: timedelta) -> None:
    with pytest.raises(StoreError, match="back-dated"):
        _write(migrated_sqlite, [FWD], T + lag)
    assert _count(migrated_sqlite) == 0


@pytest.mark.parametrize("lag", [timedelta(0), FORWARD_MAX_INGEST_LAG])
def test_lag_bounds_are_inclusive(migrated_sqlite: sa.Engine, lag: timedelta) -> None:
    assert _write(migrated_sqlite, [FWD], T + lag) == 1


def test_lag_bound_is_thirty_minutes() -> None:
    assert FORWARD_MAX_INGEST_LAG == timedelta(minutes=30)


def test_one_bad_forward_row_writes_nothing(migrated_sqlite: sa.Engine) -> None:
    good = FWD
    bad = replace(FWD, available_at=T - timedelta(hours=2), value=Decimal(13))
    with pytest.raises(StoreError, match="back-dated"):
        _write(migrated_sqlite, [good, bad], T + timedelta(seconds=5))
    assert _count(migrated_sqlite) == 0


# --- Test 4: kind and basis go together ------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"source_kind": "seed_csv"},
        {"source_kind": "seed_csv_unverified"},
        {"availability_basis": "exchange_timestamp"},
        {"availability_basis": "rule:date_eod_ist"},
        {"vintage": "restated"},
    ],
    ids=lambda c: next(iter(c)) + "=" + repr(next(iter(c.values()))),
)
def test_forward_kind_and_basis_must_agree(migrated_sqlite: sa.Engine, change: dict) -> None:
    with pytest.raises(StoreError):
        _write(migrated_sqlite, [replace(FWD, **change)], T + timedelta(seconds=5))
    assert _count(migrated_sqlite) == 0


def test_seed_row_cannot_use_the_fetch_time_basis(migrated_sqlite: sa.Engine) -> None:
    seed = replace(
        FWD,
        source_kind="seed_csv",
        availability_basis=COLLECTOR_FETCH_TIME,
        vintage="first_reported",
    )
    with pytest.raises(StoreError, match="go together"):
        _write(migrated_sqlite, [seed], T + timedelta(seconds=5))


# --- Test 5: events and the seed loader keep AVAILABILITY_BASES ------------------------


def test_availability_bases_are_unchanged() -> None:
    assert AVAILABILITY_BASES == ("exchange_timestamp", "rule:date_eod_ist")
    assert OBSERVATION_BASES == (*AVAILABILITY_BASES, COLLECTOR_FETCH_TIME)


def test_reveal_event_cannot_use_the_fetch_time_basis(migrated_sqlite: sa.Engine) -> None:
    event = RevealEventIn(
        ticker="DMART",
        fiscal_quarter="Q3FY27",
        event_kind="business_update",
        event_at=T,
        availability_basis=COLLECTOR_FETCH_TIME,
        source_ref="synthetic-forward-source",
    )
    with (
        pytest.raises(StoreError, match="availability_basis must be one of"),
        migrated_sqlite.begin() as conn,
    ):
        insert_reveal_events(conn, [event], T + timedelta(seconds=5))


def test_seed_loader_still_rejects_the_new_basis(tmp_path) -> None:
    text = FIXTURE.read_text(encoding="utf-8")
    assert "exchange_timestamp" in text
    bad = tmp_path / "bad.csv"
    bad.write_text(text.replace("exchange_timestamp", COLLECTOR_FETCH_TIME), encoding="utf-8")
    rules = {
        "DMART": SeedCompanyRules("INE192R01011", True),
        "ETERNAL": SeedCompanyRules("INE758T01015", False),
        "TITAN": SeedCompanyRules("INE280A01028", True),
    }
    result = parse_seed_csv(
        bad, rules, require_verified=False, now=datetime(2026, 11, 18, 6, 0, 0, tzinfo=UTC)
    )
    reasons = [e.reason for e in result.errors]
    assert reasons
    assert any("must be one of exchange_timestamp, rule:date_eod_ist" in r for r in reasons)
    # Rows that used the new basis are refused; none reaches the store with it.
    assert all(r.observation.availability_basis in AVAILABILITY_BASES for r in result.rows)
    assert all(e.availability_basis in AVAILABILITY_BASES for r in result.rows for e in r.events)


def test_event_early_bound_returns_fetch_time_unchanged() -> None:
    assert event_early_bound(T, COLLECTOR_FETCH_TIME) == T


def test_event_early_bound_still_refuses_unknown_basis() -> None:
    with pytest.raises(ValueError, match="unknown availability_basis"):
        event_early_bound(T, "rule:guess")


# --- Test 6: a rerun is a new row, never an overwrite ----------------------------------


def test_same_day_rerun_is_a_new_row_and_the_reader_orders_it(migrated_sqlite: sa.Engine) -> None:
    later = replace(FWD, available_at=T + timedelta(hours=6), value=Decimal(9))
    assert _write(migrated_sqlite, [FWD], T + timedelta(seconds=5)) == 1
    assert _write(migrated_sqlite, [later], T + timedelta(hours=6, seconds=5)) == 1
    assert _count(migrated_sqlite) == 2
    # Before the rerun was available, the first value stands; from then on, the later one.
    assert _values(migrated_sqlite, T + timedelta(hours=5), "backtest") == [Decimal("12.000000")]
    assert _values(migrated_sqlite, T + timedelta(hours=7), "backtest") == [Decimal("9.000000")]
    assert _values(migrated_sqlite, T + timedelta(hours=7), "live") == [Decimal("9.000000")]


def test_identical_forward_row_is_idempotent(migrated_sqlite: sa.Engine) -> None:
    assert _write(migrated_sqlite, [FWD], T + timedelta(seconds=5)) == 1
    assert _write(migrated_sqlite, [FWD], T + timedelta(seconds=9)) == 0
    assert _count(migrated_sqlite) == 1
