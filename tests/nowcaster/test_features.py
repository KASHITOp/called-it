"""The P-06 feature set (FEAT-01) and horizon matching (LEAK-05).

Every stored value is SYNTHETIC test data planted through ``tests/leakage/feature_helpers.py``
(production writer, ``https://example.invalid/SYNTHETIC/`` refs). Expected numbers are computed
by hand from those values.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa
from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.calendar.reveal import earliest_plausible_reveal
from calledit_data.calendar.tz import date_eod_ist_utc
from calledit_data.pit.reader import Observation, PointInTimeReader
from calledit_data.series_keys import gst_national_key, gst_state_key, trends_key
from nowcaster.features import FEATURE_NAMES, FeatureRow, build_features
from nowcaster.universe import Universe, load_universe

from tests.conftest import REPO_ROOT
from tests.leakage.feature_helpers import (
    NATIONAL,
    month_end,
    months,
    national_row,
    obs_id_of,
    obs_ids_with_ref,
    plant,
    state_row,
    trends_rows,
)

UNIVERSE_PATH = REPO_ROOT / "config" / "universe.toml"
Q3FY27 = FiscalQuarter.parse("Q3FY27")
DMART_STATES = ("MH", "GJ", "TG", "KA")
AS_OF = datetime(2026, 12, 5, 18, 29, 59, tzinfo=UTC)  # 2026-12-05 23:59:59 IST
FINAL_LOCK_OFFSET = timedelta(hours=72, minutes=43)


@pytest.fixture(scope="module")
def universe() -> Universe:
    return load_universe(UNIVERSE_PATH)


def _build(
    engine: sa.Engine,
    universe: Universe,
    ticker: str = "DMART",
    quarter: FiscalQuarter = Q3FY27,
    as_of: datetime = AS_OF,
    mode: str = "backtest",
) -> FeatureRow:
    reader = PointInTimeReader(engine, as_of, mode)  # type: ignore[arg-type]
    return build_features(universe.company(ticker), quarter, reader, universe.breaks_for(ticker))


def _national_value(period: date) -> Decimal:
    """SYNTHETIC: Oct 2025 = 150000, +1500 per month."""
    return Decimal(150000 + 1500 * ((period.year - 2025) * 12 + period.month - 10))


def _state_value(code: str, period: date) -> Decimal:
    """SYNTHETIC: a per-state base plus 100 per month since Oct 2025."""
    base = {"MH": 30000, "GJ": 12000, "TG": 6000, "KA": 15000}[code]
    return Decimal(base + 100 * ((period.year - 2025) * 12 + period.month - 10))


# --- Test 1: gst_state_yoy ------------------------------------------------------------------


def test_state_yoy_uses_months_known_in_every_state(
    migrated_db: sa.Engine, universe: Universe
) -> None:
    span = months((2025, 10), (2026, 11))
    rows = [state_row(c, m, _state_value(c, m)) for c in DMART_STATES for m in span]
    plant(migrated_db, rows)

    row = _build(migrated_db, universe)
    item = row.get("gst_state_yoy")
    oct26, nov26 = month_end(2026, 10), month_end(2026, 11)
    oct25, nov25 = month_end(2025, 10), month_end(2025, 11)
    current = sum(_state_value(c, m) for c in DMART_STATES for m in (oct26, nov26))
    base = sum(_state_value(c, m) for c in DMART_STATES for m in (oct25, nov25))
    assert item.value == current / base - 1
    assert item.note == "states=MH|GJ|TG|KA months=2026-10|2026-11"
    assert len(item.obs_ids) == 16  # 4 states x 2 months x (current, base)


def test_one_state_missing_a_month_drops_that_month_for_every_state(
    migrated_db: sa.Engine, universe: Universe
) -> None:
    span = months((2025, 10), (2026, 11))
    rows = [
        state_row(c, m, _state_value(c, m))
        for c in DMART_STATES
        for m in span
        if not (c == "KA" and m == month_end(2026, 11))
    ]
    plant(migrated_db, rows)

    item = _build(migrated_db, universe).get("gst_state_yoy")
    oct26, oct25 = month_end(2026, 10), month_end(2025, 10)
    current = sum(_state_value(c, oct26) for c in DMART_STATES)
    base = sum(_state_value(c, oct25) for c in DMART_STATES)
    assert item.value == current / base - 1
    assert item.note == "states=MH|GJ|TG|KA months=2026-10"
    expected_ids = sorted(
        obs_id_of(migrated_db, gst_state_key(c), m, "base")
        for c in DMART_STATES
        for m in (oct26, oct25)
    )
    assert list(item.obs_ids) == expected_ids  # every state row used, and only those


def test_state_yoy_is_missing_when_no_month_pairs_in_every_state(
    migrated_db: sa.Engine, universe: Universe
) -> None:
    span = months((2025, 10), (2026, 11))
    plant(migrated_db, [state_row(c, m, 1000) for c in ("MH", "GJ", "TG") for m in span])
    item = _build(migrated_db, universe).get("gst_state_yoy")
    assert item.value is None
    assert item.obs_ids == ()
    assert item.note == "no_month_pair_in_every_state states=MH|GJ|TG|KA"


# --- Test 2: trends_yoy ---------------------------------------------------------------------

E1_AT = datetime(2026, 11, 10, 15, 45, 0, tzinfo=UTC)
E2_AT = datetime(2026, 12, 3, 15, 45, 0, tzinfo=UTC)
FIRST_WEEK = date(2026, 10, 4)  # a Sunday; Q3FY27 weeks run 2026-10-04 .. 2026-11-29
LAG = timedelta(days=364)


def _sundays(first: date, last: date) -> list[date]:
    out, day = [], first
    while day <= last:
        out.append(day)
        day += timedelta(days=7)
    return out


def _plant_dmart_exports(engine: sa.Engine) -> None:
    # Export 1 (older): every week from 2025-09-28 to 2026-11-08, value 50.
    e1 = trends_rows(
        "DMart", [(w, 50) for w in _sundays(date(2025, 9, 28), date(2026, 11, 8))], E1_AT, "e1"
    )
    # Export 2 (newer): base weeks from 2025-10-12 only (so the 2026-10-04 week has no base
    # inside export 2, while export 1 has one), current weeks to 2026-11-29. Base 40, current 60.
    e2_weeks = _sundays(date(2025, 10, 12), date(2026, 11, 29))
    e2 = trends_rows("DMart", [(w, 60 if w >= FIRST_WEEK else 40) for w in e2_weeks], E2_AT, "e2")
    # DMart Ready: one export with the current year only, so no week pairs.
    ready = trends_rows(
        "DMart Ready", [(w, 70) for w in _sundays(FIRST_WEEK, date(2026, 11, 29))], E2_AT, "r1"
    )
    plant(engine, [*e1, *e2, *ready])


def test_trends_uses_the_newest_export_only_and_never_mixes_exports(
    migrated_db: sa.Engine, universe: Universe
) -> None:
    _plant_dmart_exports(migrated_db)
    item = _build(migrated_db, universe).get("trends_yoy")
    # Export 2 pairs the 8 weeks 2026-10-11..2026-11-29 (base 2025-10-12..2025-11-30).
    assert item.value == Decimal(60 * 8) / Decimal(40 * 8) - 1
    assert item.note == "terms=dmart:8 skipped=dmart_ready:no_week_pair"
    e2_ids = obs_ids_with_ref(migrated_db, "/trends/e2#")
    e1_ids = obs_ids_with_ref(migrated_db, "/trends/e1#")
    assert len(item.obs_ids) == 16
    assert set(item.obs_ids) <= e2_ids
    assert not set(item.obs_ids) & e1_ids


def test_trends_before_the_newer_export_uses_the_older_one(
    migrated_db: sa.Engine, universe: Universe
) -> None:
    _plant_dmart_exports(migrated_db)
    as_of = datetime(2026, 11, 20, 0, 0, 0, tzinfo=UTC)
    item = _build(migrated_db, universe, as_of=as_of).get("trends_yoy")
    # Export 1 has Q3FY27 weeks 2026-10-04 .. 2026-11-08 (6 weeks), all with a base, all 50.
    assert item.value == Decimal(0)
    assert item.note == "terms=dmart:6 skipped=dmart_ready:no_export"
    assert set(item.obs_ids) <= obs_ids_with_ref(migrated_db, "/trends/e1#")


def test_trends_is_missing_when_no_export_is_visible(
    migrated_db: sa.Engine, universe: Universe
) -> None:
    _plant_dmart_exports(migrated_db)
    as_of = datetime(2026, 11, 1, 0, 0, 0, tzinfo=UTC)
    item = _build(migrated_db, universe, as_of=as_of).get("trends_yoy")
    assert item.value is None
    assert item.obs_ids == ()
    assert item.note == "no_term_with_a_week_pair skipped=dmart:no_export|dmart_ready:no_export"


# --- Test 3: break_in_window ----------------------------------------------------------------


def test_break_flag_for_dmart_and_eternal(migrated_db: sa.Engine, universe: Universe) -> None:
    expected_dmart = {
        "Q1FY26": 0,
        "Q2FY26": 1,
        "Q3FY26": 1,
        "Q4FY26": 1,
        "Q1FY27": 1,
        "Q2FY27": 1,
        "Q3FY27": 0,
    }
    for label, flag in expected_dmart.items():
        item = _build(migrated_db, universe, quarter=FiscalQuarter.parse(label)).get(
            "break_in_window"
        )
        assert item.value == Decimal(flag), label
        assert item.note == ("breaks=gst2.0" if flag else "breaks=none"), label
        assert item.obs_ids == ()

    # ETERNAL's quarter range Q2FY26..Q3FY26: a side inside it, or a pair straddling it, counts.
    expected_eternal = {
        "Q1FY26": "breaks=none",
        "Q2FY26": "breaks=eternal-blinkit-inventory|gst2.0",
        "Q3FY27": "breaks=eternal-blinkit-inventory",
        "Q1FY27": "breaks=eternal-blinkit-inventory|gst2.0",
        "Q4FY27": "breaks=none",
    }
    for label, note in expected_eternal.items():
        item = _build(
            migrated_db, universe, ticker="ETERNAL", quarter=FiscalQuarter.parse(label)
        ).get("break_in_window")
        assert item.note == note, label
        assert item.value == Decimal(0 if note == "breaks=none" else 1), label


# --- Test 4: horizon matching ---------------------------------------------------------------


def test_final_lock_horizon_pairs_october_and_november_only(
    migrated_db: sa.Engine, universe: Universe
) -> None:
    span = months((2025, 10), (2026, 12))  # Dec 2026 is published 1 Jan 2027 23:59:59 IST
    plant(migrated_db, [national_row(m, _national_value(m)) for m in span])
    epr = earliest_plausible_reveal(Q3FY27, universe.company("DMART").reveal_offset_days)
    as_of = epr - FINAL_LOCK_OFFSET
    assert as_of == datetime(2026, 12, 28, 17, 47, 0, tzinfo=UTC)

    backtest = _build(migrated_db, universe, as_of=as_of)
    live = _build(migrated_db, universe, as_of=as_of, mode="live")
    item = backtest.get("gst_nat_yoy")
    pairs = [(month_end(2026, 10), month_end(2025, 10)), (month_end(2026, 11), month_end(2025, 11))]
    current = sum(_national_value(c) for c, _ in pairs)
    base = sum(_national_value(b) for _, b in pairs)
    assert item.value == current / base - 1
    assert item.note == "months=2026-10|2026-11"
    expected_ids = sorted(
        obs_id_of(migrated_db, NATIONAL, m, "base") for pair in pairs for m in pair
    )
    assert list(item.obs_ids) == expected_ids
    # A live final lock at the same instant (rows ingested at publication) sees the same thing.
    assert live.values == backtest.values


# --- Test 5: missing, no imputation, Decimal only -------------------------------------------


def test_an_empty_store_gives_missing_values_never_imputed(
    migrated_db: sa.Engine, universe: Universe
) -> None:
    row = _build(migrated_db, universe)
    fields = _fields(row)
    for name in ("gst_nat_yoy", "gst_state_yoy", "trends_yoy"):
        assert row.get(name).value is None
        assert row.get(name).obs_ids == ()
        assert fields[name] == "missing"
        assert fields[f"{name}_obs"] == "none"
    assert row.max_input_available_at is None
    assert [v.name for v in row.values] == list(FEATURE_NAMES)


def test_a_month_without_its_base_is_not_filled_in(
    migrated_db: sa.Engine, universe: Universe
) -> None:
    # Oct and Nov 2026 present; only the Nov 2025 base exists. October is dropped, not filled.
    rows = [
        national_row(month_end(2026, 10), 160000),
        national_row(month_end(2026, 11), 165000),
        national_row(month_end(2025, 11), 150000),
    ]
    plant(migrated_db, rows)
    item = _build(migrated_db, universe).get("gst_nat_yoy")
    assert item.value == Decimal(165000) / Decimal(150000) - 1
    assert item.note == "months=2026-11"


def test_a_non_positive_base_is_missing(migrated_db: sa.Engine, universe: Universe) -> None:
    plant(
        migrated_db,
        [national_row(month_end(2026, 10), 160000), national_row(month_end(2025, 10), 0)],
    )
    item = _build(migrated_db, universe).get("gst_nat_yoy")
    assert item.value is None
    assert item.note == "invalid_base_sum months=2026-10"


class _FloatReader:
    """A stand-in reader whose one series carries a binary float (never a real store)."""

    def __init__(self, float_key: str) -> None:
        self.as_of = AS_OF
        self.mode = "backtest"
        self._float_key = float_key

    def series(self, key: str) -> tuple[Observation, ...]:
        if key != self._float_key:
            return ()
        periods = [month_end(2025, 10), month_end(2026, 10)]
        if key.startswith("trends."):
            periods = [FIRST_WEEK - LAG, FIRST_WEEK]
        return tuple(
            Observation(
                obs_id=i,
                series_key=key,
                period_date=p,
                value=1.5,  # type: ignore[arg-type]
                available_at=AS_OF - timedelta(days=3),
                availability_basis="exchange_timestamp",
                ingested_at=AS_OF - timedelta(days=3),
                vintage="first_reported",
                source_ref="https://example.invalid/SYNTHETIC/float-export",
                source_kind="seed_csv",
                content_hash=f"{i:064x}",
            )
            for i, p in enumerate(periods, start=1)
        )


@pytest.mark.parametrize(
    "key", [gst_national_key(), gst_state_key("MH"), trends_key("DMart")], ids=lambda k: k
)
def test_a_float_value_raises_type_error(universe: Universe, key: str) -> None:
    company = universe.company("DMART")
    if key.startswith("gst.state."):
        company = company.model_copy(update={"gst_states": ("MH",)})
    with pytest.raises(TypeError, match="Decimal"):
        build_features(company, Q3FY27, _FloatReader(key), universe.breaks_for("DMART"))  # type: ignore[arg-type]


def test_a_sub_second_as_of_is_refused(migrated_db: sa.Engine, universe: Universe) -> None:
    with pytest.raises(ValueError, match="whole second"):
        _build(migrated_db, universe, as_of=AS_OF.replace(microsecond=1))


# --- Test 6: determinism and max_input_available_at -----------------------------------------


def _fields(row: FeatureRow) -> dict[str, str]:
    return json.loads(row.canonical)


def test_same_store_same_as_of_same_bytes(migrated_db: sa.Engine, universe: Universe) -> None:
    span = months((2025, 10), (2026, 11))
    plant(migrated_db, [national_row(m, _national_value(m)) for m in span])
    plant(migrated_db, [state_row(c, m, _state_value(c, m)) for c in DMART_STATES for m in span])
    _plant_dmart_exports(migrated_db)

    first, second = _build(migrated_db, universe), _build(migrated_db, universe)
    assert first.canonical == second.canonical
    assert first.sha256 == second.sha256
    assert first == second

    fields = _fields(first)
    assert fields["scheme"] == "calledit-features-v1"
    assert fields["as_of"] == "2026-12-05T18:29:59Z"
    assert set(fields) == {"scheme", "ticker", "fiscal_quarter", "as_of", "mode"} | {
        f"{n}{s}" for n in FEATURE_NAMES for s in ("", "_obs", "_note")
    }
    # Newest input: export 2 of DMart (3 Dec), later than the November GST release (1 Dec EOD).
    assert first.max_input_available_at == E2_AT
    assert date_eod_ist_utc(date(2026, 12, 1)) < E2_AT


def test_max_input_available_at_is_the_newest_row_used(
    migrated_db: sa.Engine, universe: Universe
) -> None:
    span = months((2025, 10), (2026, 11))
    plant(migrated_db, [national_row(m, _national_value(m)) for m in span])
    row = _build(migrated_db, universe)
    assert row.max_input_available_at == date_eod_ist_utc(date(2026, 12, 1))  # Nov 2026
    early = _build(migrated_db, universe, as_of=datetime(2026, 11, 15, 0, 0, 0, tzinfo=UTC))
    assert early.max_input_available_at == date_eod_ist_utc(date(2026, 11, 1))  # Oct 2026
