"""BACK-02 / T-03-12: the backtest has no path to the ledger.

- Importing the backtest, grading, feature and SYNTHETIC modules in a fresh interpreter loads
  none of the lock, official-call, rules or ledger-writing modules.
- ``BACKTEST`` is not a ledger record kind, and a harness run leaves the predictions table
  untouched.
- The ridge model is not wired into the lock or the CLI (Plan 03-04): importing
  ``nowcaster.lock`` and ``nowcaster.cli`` in a fresh interpreter loads neither
  ``nowcaster.ridge`` nor scikit-learn; ``nowcast backtest`` imports them inside the command.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa
from calledit_data.db.schema import predictions
from nowcaster.backtest import LABEL, WalkForward
from nowcaster.ledger.records import RECORD_KINDS, RESERVED_RECORD_KINDS

from tests.backtest.synthetic_helpers import (
    MeanGrowthModel,
    load_synthetic,
    observation_count,
    reader_factory,
    universe,
)

BACKTEST_MODULES = (
    "nowcaster.backtest",
    "nowcaster.grading",
    "nowcaster.features",
    "nowcaster.synthetic",
    "nowcaster.backtest_report",
    "nowcaster.ridge",
)
FORBIDDEN = (
    "nowcaster.lock",
    "nowcaster.official",
    "nowcaster.rules",
    "nowcaster.ledger.chain",
    "nowcaster.ledger.records",
    "nowcaster.ledger.export",
)

RIDGE_MODULES = ("nowcaster.ridge", "nowcaster.backtest_report", "sklearn")

_PROBE = """
import importlib, json, sys
for name in sys.argv[1].split(","):
    importlib.import_module(name)
print(json.dumps(sorted(m for m in sys.argv[2].split(",") if m in sys.modules)))
"""


def _loaded_after_import(
    modules: tuple[str, ...], cwd: Path, watch: tuple[str, ...] = FORBIDDEN
) -> list[str]:
    result = subprocess.run(
        [sys.executable, "-c", _PROBE, ",".join(modules), ",".join(watch)],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_backtest_modules_never_load_the_ledger_or_the_lock(tmp_path: Path) -> None:
    empty = tmp_path / "empty-cwd"
    empty.mkdir()
    assert _loaded_after_import(BACKTEST_MODULES, empty) == []


def test_the_probe_detects_a_ledger_import(tmp_path: Path) -> None:
    """Self-check: importing the lock really does show up, so an empty list means something."""
    empty = tmp_path / "empty-cwd"
    empty.mkdir()
    assert "nowcaster.lock" in _loaded_after_import(("nowcaster.lock",), empty)


def test_backtest_is_not_a_record_kind() -> None:
    assert LABEL == "BACKTEST"
    assert LABEL not in RECORD_KINDS
    assert LABEL.lower() not in RECORD_KINDS
    assert LABEL not in RESERVED_RECORD_KINDS
    assert LABEL.lower() not in RESERVED_RECORD_KINDS


def _prediction_count(engine: sa.Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(sa.select(sa.func.count()).select_from(predictions)).scalar_one())


def test_a_harness_run_writes_nothing(migrated_db: sa.Engine) -> None:
    load_synthetic(migrated_db, tickers=("DMART",))
    before = (_prediction_count(migrated_db), observation_count(migrated_db))
    u = universe()
    report = WalkForward(
        [u.company("DMART")],
        u.breaks,
        reader_factory(migrated_db),
        datetime(2026, 12, 12, tzinfo=UTC),
        "SYNTHETIC",
        model=MeanGrowthModel(),
    ).run()
    assert report.rows
    assert (_prediction_count(migrated_db), observation_count(migrated_db)) == before


def test_lock_and_cli_never_load_ridge_or_sklearn(tmp_path: Path) -> None:
    empty = tmp_path / "empty-cwd"
    empty.mkdir()
    assert _loaded_after_import(("nowcaster.lock", "nowcaster.cli"), empty, RIDGE_MODULES) == []


def test_the_probe_detects_sklearn(tmp_path: Path) -> None:
    """Self-check: importing the ridge module really does load scikit-learn."""
    empty = tmp_path / "empty-cwd"
    empty.mkdir()
    loaded = _loaded_after_import(("nowcaster.ridge",), empty, RIDGE_MODULES)
    assert loaded == ["nowcaster.ridge", "sklearn"]
