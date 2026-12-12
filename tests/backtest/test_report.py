"""``nowcast backtest`` and the BACKTEST report files (BACK-01, BACK-02; Plan 03-04).

The CLI tests run against the temp ``migrated_db`` store with the REAL verified seed loaded
through the production seed loader; the harness proof inside the command runs on its own
in-memory SYNTHETIC store. Store checks use SQLAlchemy Core only.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import sqlalchemy as sa
import time_machine
from calledit_data.db.settings import get_settings
from calledit_data.seed.loader import SeedCompanyRules, load_seed
from nowcaster.cli import app
from nowcaster.ridge import RidgeGrowthModel
from typer.testing import CliRunner, Result

from tests.backtest.ridge_helpers import feature_row, linear_rows
from tests.backtest.synthetic_helpers import UNIVERSE_PATH, universe
from tests.conftest import REPO_ROOT

REAL_SEED = REPO_ROOT / "data" / "seed" / "quarterly_revenue.csv"
NOW = datetime(2026, 12, 12, 6, 0, 0, tzinfo=UTC)


def _load_real_seed(engine: sa.Engine) -> None:
    u = universe()
    rules = {
        c.ticker: SeedCompanyRules(isin=c.isin, has_business_update=c.has_business_update)
        for c in u.companies
    }
    loaded = load_seed(
        engine, REAL_SEED, rules, get_settings(), now=NOW, dry_run=False, require_verified=True
    )
    assert loaded.ok and loaded.observations_inserted == 24, loaded.errors


def _invoke(args: list[str]) -> Result:
    with time_machine.travel(NOW, tick=False):
        return CliRunner().invoke(app, args)


# --- Test 1: the ridge tracer -------------------------------------------------------------


def test_ridge_fits_a_fold_and_returns_a_decimal_growth() -> None:
    rows = linear_rows(8)
    target = feature_row({"gst_nat_yoy": Decimal("0.125"), "q_of_fy_2": Decimal(0)})
    prediction = RidgeGrowthModel().fit_predict(rows, target)
    assert type(prediction.growth) is Decimal
    assert prediction.growth == Decimal(repr(float(prediction.growth)))
    assert Decimal("-0.5") < prediction.growth < Decimal("0.5")
    meta = prediction.metadata
    assert meta["n_train"] == "8"
    assert meta["alpha"] in {"0.1", "1", "10", "100"}
    assert meta["features_used"].split("|")[:1] == ["gst_nat_yoy"]
    assert "gst_state_yoy" in meta["features_dropped"].split("|")
    assert "trends_yoy" in meta["features_dropped"].split("|")


# --- Test 2: the command writes both files --------------------------------------------------


def test_backtest_command_writes_both_report_files(
    migrated_db: sa.Engine, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(UNIVERSE_PATH))
    _load_real_seed(migrated_db)
    out = tmp_path / "OUT"
    result = _invoke(["backtest", "--out", str(out)])
    assert result.exit_code == 0, result.output
    md = (out / "backtest-phase3.md").read_bytes()
    raw = (out / "backtest-phase3.json").read_bytes()
    assert b"\r" not in md and b"\r" not in raw
    document = json.loads(raw)
    assert document["label"] == "BACKTEST"
    real, synthetic = document["real"], document["synthetic_proof"]
    assert real["data_kind"] == "REAL"
    assert real["rows"] == []
    assert real["fold_counts"] == {"DMART": 0, "ETERNAL": 0, "TITAN": 0}
    assert synthetic["data_kind"] == "SYNTHETIC"
    graded = [r for r in synthetic["rows"] if r["model"] is not None]
    assert graded, "the SYNTHETIC proof must grade at least one ridge row"
    assert {"error", "abs_error", "called_it", "direction"} <= set(graded[0]["model"]["grade"])
    assert synthetic["leakage_violations"] == 0
    assert "DATABASE_URL" not in result.output and "sqlite:" not in result.output


# --- Test 3: failures -----------------------------------------------------------------------


def test_missing_local_store_exits_1_and_writes_nothing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(UNIVERSE_PATH))
    db = tmp_path / "absent.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db.as_posix()}")
    monkeypatch.setenv("CALLEDIT_ENV", "test")
    out = tmp_path / "OUT"
    result = _invoke(["backtest", "--out", str(out)])
    assert result.exit_code == 1
    assert "backtest: no store to read (no local database; nothing was created)" in result.output
    assert not db.exists()
    assert not out.exists()


def test_database_failure_exits_5_with_the_class_name_only(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(UNIVERSE_PATH))
    db = tmp_path / "broken.db"
    db.write_bytes(b"this is not a sqlite database, " * 64)
    url = f"sqlite:///{db.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("CALLEDIT_ENV", "test")
    out = tmp_path / "OUT"
    result = _invoke(["backtest", "--out", str(out)])
    assert result.exit_code == 5, result.output
    assert "backtest: failed reading the store (DatabaseError)" in result.output
    assert url not in result.output and "broken.db" not in result.output
    assert not out.exists()


def test_help_lists_out() -> None:
    result = CliRunner().invoke(app, ["backtest", "--help"])
    assert result.exit_code == 0
    assert "--out" in result.output
