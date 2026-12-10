"""LEAK-01 through the REAL lock path: what ``run_lock`` hashes into the ledger is point-in-time.

The other leakage files call ``compute_baseline`` directly. This one runs the whole lock
(``nowcaster.lock.run_lock``: rules check, guard, baseline, chained append) against a scratch
store migrated to head, then exports the chain to a scratch ledger directory, and inspects the
feature snapshot that was locked.

Rows are planted next to the SYNTHETIC seed, each a restatement of DMART Q2FY27 that would WIN
the latest-vintage rule if a reader let it through:

(a) ``available_at == now``                       - caught by leaky-le
(b) ``available_at > now``                        - caught by leaky-nofilter and leaky-period
(c) ``available_at < now`` but ``ingested_at > now`` - caught by leaky-ingested (live mode)

None of them may appear in the locked snapshot or move the locked point. A control row
(``available_at < now`` and ``ingested_at <= now``) MUST appear and move the point, so the
property is not vacuous.

``--reader=<variant>`` reaches the lock path through ``run_lock(reader_factory=...)``, so every
leaky reader turns this file red. Every value here is SYNTHETIC test data, the ledger directory
is a pytest temp directory, and nothing is ever written to the repository's ``ledger/``.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.db.engine import make_engine
from calledit_data.db.schema import observations, series
from calledit_data.db.settings import get_settings
from calledit_data.pit.reader import PointInTimeReader
from calledit_data.store.writer import ObservationIn
from nowcaster.exit_codes import EXIT_OK
from nowcaster.ledger.canonical import sha256_hex
from nowcaster.ledger.export import export_ledger
from nowcaster.lock import run_lock
from typer.testing import CliRunner

from tests.leakage.store_helpers import SENTINEL, add_observations, add_stamped
from tests.ledger.lock_helpers import (
    LOCK_TIME,
    PREREG_BYTES,
    SEED_TIME,
    UNIVERSE_SOURCE,
    LockEnv,
)

KEY = "rev.consolidated.DMART"
QUARTER = FiscalQuarter.parse("Q3FY27")
ONE_SECOND = timedelta(seconds=1)
CLEAN_DMART_POINT = "10809.85"  # hand-computed in tests/nowcaster/test_baseline_e2e.py
CONTROL_VALUE = Decimal("12345.67")


def _restatement(value: Decimal, available_at: datetime, ref: str) -> ObservationIn:
    return ObservationIn(
        series_key=KEY,
        period_date=date(2026, 9, 30),  # DMART Q2FY27, inside the Q3FY27 window
        value=value,
        available_at=available_at,
        availability_basis="exchange_timestamp",
        source_ref=f"https://example.invalid/synthetic-lock-plant#{ref}",
        vintage="restated",
        source_kind="seed_csv",
    )


AT_NOW = _restatement(SENTINEL, LOCK_TIME, "a-at-now")
AFTER_NOW = _restatement(SENTINEL, LOCK_TIME + ONE_SECOND, "b-after-now")
LOADED_LATE = _restatement(SENTINEL, LOCK_TIME - timedelta(days=1), "c-ingested-late")
CONTROL = _restatement(CONTROL_VALUE, LOCK_TIME - timedelta(hours=12), "control")


@pytest.fixture
def lock_env(migrated_db: sa.Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LockEnv:
    """Scratch store + temp preregistration/universe, seeded, with a rules record before now."""
    prereg = tmp_path / "PREREGISTRATION.md"
    prereg.write_bytes(PREREG_BYTES)
    universe = tmp_path / "universe.toml"
    universe.write_bytes(UNIVERSE_SOURCE.read_bytes())
    monkeypatch.setenv("CALLEDIT_PREREG_PATH", str(prereg))
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(universe))
    env = LockEnv(engine=migrated_db, runner=CliRunner(), prereg=prereg, universe=universe)
    env.load_seed()
    assert env.rules().exit_code == 0
    return env


def _count(engine: sa.Engine) -> int:
    """Raw DMART row count, ignoring any reader (Core SQL, so the PG scratch schema applies)."""
    query = (
        sa.select(sa.func.count())
        .select_from(observations.join(series, observations.c.series_id == series.c.series_id))
        .where(series.c.series_key == KEY)
    )
    with engine.connect() as conn:
        return int(conn.execute(query).scalar_one())


def _plant_leaks(engine: sa.Engine) -> None:
    before = _count(engine)
    add_observations(engine, [AT_NOW, AFTER_NOW], SEED_TIME)
    add_stamped(engine, [(LOADED_LATE, LOCK_TIME + ONE_SECOND)])
    assert _count(engine) == before + 3  # the premise: the plants are really stored


def _lock(reader_cls: type[PointInTimeReader], tmp_path: Path) -> tuple[dict[str, Any], str]:
    """Run the real lock at LOCK_TIME, export to a scratch ledger dir; DMART payload + snapshot."""
    settings = get_settings()
    report = run_lock(settings, QUARTER, "dispatch", now=LOCK_TIME, reader_factory=reader_cls)
    assert report.exit_code == EXIT_OK, report.message
    ledger_dir = tmp_path / "scratch-ledger"
    engine = make_engine(settings)
    try:
        export_ledger(engine, ledger_dir)
    finally:
        engine.dispose()
    lines = (ledger_dir / "ledger.jsonl").read_text(encoding="ascii").splitlines()
    dmart = next(r for r in map(json.loads, lines) if r.get("ticker") == "DMART")
    snapshot = (ledger_dir / "snapshots" / f"{dmart['seq']}.json").read_bytes().decode("ascii")
    assert sha256_hex(snapshot) == dmart["feature_snapshot_sha256"]
    return dmart, snapshot


def _values_in(snapshot_text: str) -> set[str]:
    """Every decimal-looking string anywhere in the canonical snapshot JSON."""
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str):
            found.add(node)

    walk(json.loads(snapshot_text))
    return found


def _mentions(values: set[str], number: Decimal) -> bool:
    for value in values:
        try:
            if Decimal(value) == number:
                return True
        except ArithmeticError:
            continue
    return False


def test_planted_rows_never_reach_the_locked_snapshot(
    lock_env: LockEnv, reader_cls: type[PointInTimeReader], tmp_path: Path
) -> None:
    _plant_leaks(lock_env.engine)
    payload, snapshot = _lock(reader_cls, tmp_path)

    assert not _mentions(_values_in(snapshot), SENTINEL), "a planted row leaked into the lock"
    assert "synthetic-lock-plant" not in snapshot
    assert payload["point_inr_cr"] == CLEAN_DMART_POINT
    assert payload["locked_at"] == payload["data_cutoff"] == "2026-11-28T04:00:00Z"


def test_a_knowable_control_row_does_reach_the_locked_snapshot(
    lock_env: LockEnv, reader_cls: type[PointInTimeReader], tmp_path: Path
) -> None:
    """Control: available before now AND ingested by now, so it is in the lock and moves it."""
    add_stamped(lock_env.engine, [(CONTROL, LOCK_TIME - timedelta(hours=1))])
    payload, snapshot = _lock(reader_cls, tmp_path)

    assert _mentions(_values_in(snapshot), CONTROL_VALUE)
    assert "synthetic-lock-plant#control" in snapshot
    assert payload["point_inr_cr"] != CLEAN_DMART_POINT
