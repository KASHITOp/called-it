"""LEAK-05: the feature builder is invariant under rows that were not knowable at ``as_of``.

Build DMART Q3FY27 features at T = 2026-12-05 23:59:59 IST through ``reader_cls`` (the
``--reader`` option), then plant rows that a correct reader must not see:

(a) a restated October 2026 national GST value available at exactly T     - leaky-le
(b) a restated November 2026 national value available at T + 1 day EOD     - leaky-nofilter, leaky-period
(c) live mode only: a restated October 2026 MH value available at T - 1 day
    EOD but ingested at T + 1 second                                        - leaky-ingested, leaky-period
(d) two DMart Trends exports, one at exactly T and one after T              - leaky-le, leaky-nofilter, leaky-period
(e) a December 2026 national value (published 1 Jan 2027 EOD)               - leaky-nofilter

Each plant is proven stored with a Core count, then the features are rebuilt at T: the
canonical string must be byte-identical and no planted row may appear in the lineage. In
backtest mode (c) is not planted, because a row available before T is legitimately known there.

A control (both modes) plants a row available before T and ingested by T: it MUST change the
canonical string, so the property is not vacuous.

Every value is SYNTHETIC test data (``tests/leakage/feature_helpers.py``).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa
from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.calendar.tz import date_eod_ist_utc
from calledit_data.pit.reader import PointInTimeReader
from nowcaster.features import FeatureRow, build_features
from nowcaster.universe import Universe, load_universe

from tests.conftest import REPO_ROOT
from tests.leakage.feature_helpers import (
    month_end,
    months,
    national_row,
    obs_ids_with_ref,
    plant,
    state_row,
    trends_rows,
)
from tests.leakage.store_helpers import SENTINEL

QUARTER = FiscalQuarter.parse("Q3FY27")
T = date_eod_ist_utc(date(2026, 12, 5))  # 2026-12-05T18:29:59Z
ONE_SECOND = timedelta(seconds=1)
STATES = ("MH", "GJ", "TG", "KA")
SPAN = months((2025, 10), (2026, 11))
PLANT = "plant-"
MODES = ("backtest", "live")


@pytest.fixture(scope="module")
def universe() -> Universe:
    return load_universe(REPO_ROOT / "config" / "universe.toml")


def _sundays(first: date, last: date) -> list[date]:
    out, day = [], first
    while day <= last:
        out.append(day)
        day += timedelta(days=7)
    return out


WEEKS = _sundays(date(2025, 9, 28), date(2026, 11, 29))


def _seed(engine: sa.Engine) -> None:
    """The store as it stood at T: every row available before T and ingested by then."""
    rows = [national_row(m, 150000 + 1000 * i) for i, m in enumerate(SPAN)]
    rows += [state_row(c, m, 20000 + 100 * i) for c in STATES for i, m in enumerate(SPAN)]
    rows += trends_rows(
        "DMart",
        [(w, 50 if w < date(2026, 10, 1) else 55) for w in WEEKS],
        T - timedelta(days=2),
        "export-known",
    )
    plant(engine, rows)


def _build(
    engine: sa.Engine, universe: Universe, reader_cls: type[PointInTimeReader], mode: str
) -> FeatureRow:
    reader = reader_cls(engine, T, mode)  # type: ignore[arg-type]
    company = universe.company("DMART")
    return build_features(company, QUARTER, reader, universe.breaks_for("DMART"))


def _plant_unknowable(engine: sa.Engine, mode: str) -> int:
    oct26, nov26, dec26 = month_end(2026, 10), month_end(2026, 11), month_end(2026, 12)
    rows = [
        national_row(oct26, SENTINEL, available_at=T, vintage="restated", ref="plant-a"),
        national_row(
            nov26,
            SENTINEL,
            available_at=date_eod_ist_utc(date(2026, 12, 6)),
            vintage="restated",
            ref="plant-b",
        ),
        national_row(dec26, SENTINEL, ref="plant-e"),
    ]
    sentinel_weeks = [(w, 99 if w >= date(2026, 10, 1) else 11) for w in WEEKS]
    rows += trends_rows("DMart", sentinel_weeks, T, "plant-d-at")
    rows += trends_rows("DMart", sentinel_weeks, T + timedelta(hours=1), "plant-d-after")
    plant(engine, rows)
    planted = len(rows)
    if mode == "live":
        loaded_late = state_row(
            "MH",
            oct26,
            SENTINEL,
            available_at=date_eod_ist_utc(date(2026, 12, 4)),
            vintage="restated",
            ref="plant-c",
        )
        plant(engine, [loaded_late], ingested_at=T + ONE_SECOND)
        planted += 1
    return planted


@pytest.mark.parametrize("mode", MODES)
def test_unknowable_rows_never_change_the_features(
    migrated_db: sa.Engine,
    universe: Universe,
    reader_cls: type[PointInTimeReader],
    mode: str,
) -> None:
    _seed(migrated_db)
    before = _build(migrated_db, universe, reader_cls, mode)
    assert before.get("gst_nat_yoy").value is not None  # the premise: features are populated
    assert before.get("gst_state_yoy").value is not None
    assert before.get("trends_yoy").value is not None

    planted = _plant_unknowable(migrated_db, mode)
    planted_ids = obs_ids_with_ref(migrated_db, PLANT)
    assert len(planted_ids) == planted  # the premise: every plant is really stored

    after = _build(migrated_db, universe, reader_cls, mode)
    assert after.canonical == before.canonical, "a row not knowable at as_of changed a feature"
    assert after.sha256 == before.sha256
    used = {i for item in after.values for i in item.obs_ids}
    assert not used & planted_ids, "a planted row reached the feature lineage"
    assert format(SENTINEL, "f") not in after.canonical
    assert after.max_input_available_at is not None and after.max_input_available_at < T


@pytest.mark.parametrize("mode", MODES)
def test_a_knowable_control_row_does_change_the_features(
    migrated_db: sa.Engine,
    universe: Universe,
    reader_cls: type[PointInTimeReader],
    mode: str,
) -> None:
    _seed(migrated_db)
    before = _build(migrated_db, universe, reader_cls, mode)
    control = national_row(
        month_end(2026, 10),
        Decimal("170000.00"),
        available_at=date_eod_ist_utc(date(2026, 12, 4)),
        vintage="restated",
        ref="control",
    )
    plant(migrated_db, [control], ingested_at=T - timedelta(hours=1))
    control_ids = obs_ids_with_ref(migrated_db, "/control#")
    assert len(control_ids) == 1

    after = _build(migrated_db, universe, reader_cls, mode)
    assert after.canonical != before.canonical
    assert control_ids <= set(after.get("gst_nat_yoy").obs_ids)
    assert after.max_input_available_at == datetime(2026, 12, 4, 18, 29, 59, tzinfo=UTC)


def test_a_value_loaded_after_the_lock_is_invisible_to_live_features(
    migrated_db: sa.Engine,
    universe: Universe,
    reader_cls: type[PointInTimeReader],
) -> None:
    """Only ``ingested_at`` can hide this row: it was public (available_at < T) but our store
    did not hold it yet at T, so a live lock could not have used it. Fails only leaky-ingested."""
    _seed(migrated_db)
    before = _build(migrated_db, universe, reader_cls, "live")
    late = national_row(
        month_end(2026, 10),
        SENTINEL,
        available_at=date_eod_ist_utc(date(2026, 12, 3)),
        vintage="restated",
        ref="plant-late",
    )
    plant(migrated_db, [late], ingested_at=T + ONE_SECOND)
    late_ids = obs_ids_with_ref(migrated_db, "plant-late")
    assert len(late_ids) == 1  # the premise: really stored

    after = _build(migrated_db, universe, reader_cls, "live")
    assert after.canonical == before.canonical
    assert not {i for item in after.values for i in item.obs_ids} & late_ids
    # The same row is legitimately known to a backtest at T (it was public), so it does count there.
    backtest = _build(migrated_db, universe, reader_cls, "backtest")
    assert late_ids <= set(backtest.get("gst_nat_yoy").obs_ids)
