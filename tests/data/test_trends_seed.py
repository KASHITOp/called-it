"""DATA-03 (manual half), P-04, P-05: ``nowcast collect trends`` loads manual Trends exports.

Every export is SYNTHETIC text built in code (``tests/fixtures/trends_csv_SYNTHETIC.py``); nothing
touches the network and nothing reads the wall clock. Store checks use SQLAlchemy Core only.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
import time_machine
from calledit_data.calendar.reveal import (
    AVAILABILITY_BASES,
    EXPORT_TIME,
    OBSERVATION_BASES,
    event_early_bound,
)
from calledit_data.db.schema import collector_runs, observations, series
from calledit_data.store.writer import (
    ObservationIn,
    RevealEventIn,
    StoreError,
    ensure_series,
    insert_observations,
    insert_reveal_events,
)
from nowcaster.cli import app
from typer.testing import CliRunner, Result

from tests.conftest import REPO_ROOT
from tests.fixtures.trends_csv_SYNTHETIC import (
    FIRST_WEEK,
    WEEKS,
    csv_text,
    manifest_entry,
    values,
    weeks,
    write_export,
    write_manifest,
)

NOW = datetime(2026, 12, 11, 4, 30, tzinfo=UTC)  # 2026-12-11 10:00 IST
EXPORTED = datetime(2026, 12, 10, 15, 45, tzinfo=UTC)  # 2026-12-10T21:15:00+05:30
KEY = "trends.dmart.IN"


@pytest.fixture(autouse=True)
def _universe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(REPO_ROOT / "config" / "universe.toml"))


@pytest.fixture
def seed(tmp_path: Path) -> Path:
    directory = tmp_path / "trends-seed"
    directory.mkdir()
    return directory


def collect_trends(seed_dir: Path, at: datetime = NOW) -> Result:
    with time_machine.travel(at, tick=False):
        return CliRunner().invoke(app, ["collect", "trends", "--seed-dir", str(seed_dir)])


def one_export(seed_dir: Path, term: str = "DMart", name: str = "dmart.csv", **kw: str) -> str:
    digest = write_export(seed_dir, name, csv_text(term))
    return manifest_entry(file=name, term=term, sha256=digest, **kw)


def stored(engine: sa.Engine) -> list[sa.Row]:
    query = (
        sa.select(series.c.series_key, series.c.collection_mode, observations)
        .select_from(observations.join(series, series.c.series_id == observations.c.series_id))
        .order_by(observations.c.obs_id)
    )
    with engine.connect() as conn:
        return list(conn.execute(query))


def run_rows(engine: sa.Engine) -> list[sa.Row]:
    with engine.connect() as conn:
        return list(conn.execute(sa.select(collector_runs).order_by(collector_runs.c.run_id)))


# --- Test 1: the new basis is for observations only ----------------------------------------------


def test_export_time_is_an_observation_basis_only() -> None:
    assert EXPORT_TIME == "export_time"
    assert EXPORT_TIME in OBSERVATION_BASES
    assert EXPORT_TIME not in AVAILABILITY_BASES
    assert event_early_bound(EXPORTED, EXPORT_TIME) == EXPORTED  # passed through unchanged


def test_a_reveal_event_cannot_use_export_time(migrated_db: sa.Engine) -> None:
    event = RevealEventIn(
        ticker="DMART",
        fiscal_quarter="Q3FY27",
        event_kind="business_update",
        event_at=EXPORTED,
        availability_basis=EXPORT_TIME,
        source_ref="synthetic",
    )
    with (
        pytest.raises(StoreError, match="availability_basis must be one of"),
        migrated_db.begin() as conn,
    ):
        insert_reveal_events(conn, [event], NOW)


# --- Test 2: kind and basis go together -----------------------------------------------------------


@pytest.mark.parametrize(
    "kind, basis",
    [("trends_csv_export", "rule:date_eod_ist"), ("seed_csv", EXPORT_TIME)],
    ids=["kind-without-basis", "basis-without-kind"],
)
def test_trends_kind_and_export_time_go_together(
    migrated_db: sa.Engine, kind: str, basis: str
) -> None:
    instant = datetime(2026, 12, 10, 18, 29, 59, tzinfo=UTC)  # valid for both bases
    row = ObservationIn(
        series_key=KEY,
        period_date=FIRST_WEEK,
        value=Decimal(40),
        available_at=instant,
        availability_basis=basis,
        source_ref="synthetic",
        vintage="first_reported",
        source_kind=kind,
    )
    with pytest.raises(StoreError, match="go together"), migrated_db.begin() as conn:
        ensure_series(conn, KEY, "trends_csv_export", "m", "dmart", "u", "weekly", "x")
        insert_observations(conn, [row], NOW)


# --- Test 3: rows at the export instant -------------------------------------------------------------


def test_an_export_loads_every_week_at_the_export_instant(
    migrated_db: sa.Engine, seed: Path
) -> None:
    write_manifest(seed, [one_export(seed)])
    result = collect_trends(seed)
    assert result.exit_code == 0, result.output
    assert "trends dmart.csv ok rows=11 gaps=1 sha256=" in result.output

    rows = stored(migrated_db)
    assert len(rows) == WEEKS - 1  # the "<1" week is a gap, never a number
    expected = dict(zip(weeks(), values(), strict=True))
    for row in rows:
        assert row.series_key == KEY
        assert row.collection_mode == "manual_export"
        assert row.available_at == EXPORTED
        assert row.availability_basis == EXPORT_TIME
        assert row.source_kind == "trends_csv_export"
        assert row.vintage == "first_reported"
        assert row.ingested_at == NOW
        assert row.source_ref.startswith("data/seed/trends/dmart.csv#sha256=")
        assert row.value == Decimal(expected[row.period_date])
    assert weeks()[3] not in {row.period_date for row in rows}
    (run,) = run_rows(migrated_db)
    assert (run.source, run.subject, run.status, run.rows_written) == (
        "trends",
        "dmart.csv",
        "ok",
        WEEKS - 1,
    )


def test_a_rerun_adds_nothing_and_a_second_export_is_a_new_set(
    migrated_db: sa.Engine, seed: Path
) -> None:
    first = one_export(seed)
    write_manifest(seed, [first])
    assert collect_trends(seed).exit_code == 0
    rerun = collect_trends(seed, at=NOW + timedelta(hours=1))
    assert "trends dmart.csv ok rows=0" in rerun.output
    assert len(stored(migrated_db)) == WEEKS - 1

    second = one_export(seed, name="dmart-2.csv", exported_at="2026-12-11T09:00:00+05:30")
    write_manifest(seed, [first, second])
    result = collect_trends(seed, at=NOW + timedelta(hours=2))
    assert result.exit_code == 0, result.output
    rows = stored(migrated_db)
    assert len(rows) == 2 * (WEEKS - 1)  # equal values are stored again: one export alone works
    instants = {row.available_at for row in rows}
    assert instants == {EXPORTED, datetime(2026, 12, 11, 3, 30, tzinfo=UTC)}


# --- Test 4: the CSV contract ---------------------------------------------------------------------


def test_an_export_without_the_category_line_is_accepted(
    migrated_db: sa.Engine, seed: Path
) -> None:
    digest = write_export(seed, "dmart.csv", csv_text("DMart", category=False))
    write_manifest(seed, [manifest_entry(file="dmart.csv", term="DMart", sha256=digest)])
    assert collect_trends(seed).exit_code == 0
    assert len(stored(migrated_db)) == WEEKS - 1


@pytest.mark.parametrize(
    "text",
    [
        csv_text("Zomato"),  # header names another term
        csv_text("DMart", cells=["40"] * 11 + ["101"]),
        csv_text("DMart", cells=["40"] * 11 + ["4.5"]),
        csv_text("DMart", dates=[*weeks(count=11), weeks(count=12)[-1] + timedelta(days=1)]),
        "Week,DMart: (India)\n",
    ],
    ids=["term", "over-100", "decimal", "not-weekly", "no-rows"],
)
def test_a_broken_export_is_a_layout_mismatch(
    migrated_db: sa.Engine, seed: Path, text: str
) -> None:
    digest = write_export(seed, "dmart.csv", text)
    write_manifest(seed, [manifest_entry(file="dmart.csv", term="DMart", sha256=digest)])
    result = collect_trends(seed)
    assert result.exit_code == 3
    assert "trends dmart.csv failed rows=0" in result.output
    assert "error=layout_mismatch" in result.output
    assert stored(migrated_db) == []


def test_a_monthly_export_asks_for_a_shorter_window(migrated_db: sa.Engine, seed: Path) -> None:
    digest = write_export(seed, "dmart.csv", csv_text("DMart", first_column="Month"))
    write_manifest(seed, [manifest_entry(file="dmart.csv", term="DMart", sha256=digest)])
    result = collect_trends(seed)
    assert result.exit_code == 3
    assert "error=layout_mismatch" in result.output
    assert "window of 5 years or less" in result.output
    assert stored(migrated_db) == []


# --- Test 5: refusals --------------------------------------------------------------------------------


def test_a_hash_mismatch_writes_nothing(migrated_db: sa.Engine, seed: Path) -> None:
    write_export(seed, "dmart.csv", csv_text("DMart"))
    write_manifest(seed, [manifest_entry(file="dmart.csv", term="DMart", sha256="0" * 64)])
    result = collect_trends(seed)
    assert result.exit_code == 3
    assert "error=sha256_mismatch" in result.output
    assert stored(migrated_db) == []


@pytest.mark.parametrize(
    "kw",
    [
        {"exported_at": "2026-12-10T21:15:00"},  # naive
        {"exported_at": "2026-12-12T09:00:00+05:30"},  # after the clock
        {"exported_at": "2026-11-20T09:00:00+05:30"},  # before window_end
        {"term": "Nykaa"},  # not an enabled company's term
    ],
    ids=["naive", "future", "before-window-end", "unknown-term"],
)
def test_a_bad_manifest_entry_is_refused(
    migrated_db: sa.Engine, seed: Path, kw: dict[str, str]
) -> None:
    write_manifest(seed, [one_export(seed, **kw)])
    result = collect_trends(seed)
    assert result.exit_code == 3
    assert "error=manifest_invalid" in result.output
    assert stored(migrated_db) == []
    assert [r.error for r in run_rows(migrated_db)] == ["manifest_invalid"]


def test_two_exports_of_a_term_at_one_instant_are_both_refused(
    migrated_db: sa.Engine, seed: Path
) -> None:
    write_manifest(seed, [one_export(seed), one_export(seed, name="dmart-again.csv")])
    result = collect_trends(seed)
    assert result.exit_code == 3
    assert result.output.count("error=manifest_invalid") == 2
    assert stored(migrated_db) == []


def test_a_missing_file_is_failed_not_found(migrated_db: sa.Engine, seed: Path) -> None:
    write_manifest(seed, [manifest_entry(file="gone.csv", term="DMart", sha256="a" * 64)])
    result = collect_trends(seed)
    assert result.exit_code == 3
    assert "trends gone.csv failed rows=0 gaps=0 sha256=none error=not_found" in result.output


def test_an_unknown_manifest_key_is_refused(migrated_db: sa.Engine, seed: Path) -> None:
    write_manifest(seed, [one_export(seed)], extra='owner = "me"\n')
    result = collect_trends(seed)
    assert result.exit_code == 3
    assert "trends manifest.toml failed" in result.output
    assert "error=manifest_invalid" in result.output


# --- Test 6: an empty manifest -------------------------------------------------------------------


def test_an_empty_manifest_prints_no_exports_and_exits_0(
    migrated_db: sa.Engine, seed: Path
) -> None:
    write_manifest(seed, [])
    result = collect_trends(seed)
    assert result.exit_code == 0, result.output
    assert "trends: no exports in the manifest" in result.output
    assert stored(migrated_db) == []
    assert run_rows(migrated_db) == []


def test_seed_dir_does_not_apply_to_gst() -> None:
    result = CliRunner().invoke(app, ["collect", "gst", "--seed-dir", "x"])
    assert result.exit_code == 2
    assert "--seed-dir does not apply to gst" in result.output
