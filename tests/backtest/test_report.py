"""``nowcast backtest`` and the BACKTEST report files (BACK-01, BACK-02; Plan 03-04).

The CLI tests run against the temp ``migrated_db`` store with the REAL verified seed loaded
through the production seed loader; the harness proof inside the command runs on its own
in-memory SYNTHETIC store. Store checks use SQLAlchemy Core only.
"""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
import time_machine
from calledit_data.db.schema import collector_runs, observations, predictions, reveal_events
from calledit_data.db.settings import get_settings
from calledit_data.pit.reader import PointInTimeReader
from calledit_data.seed.loader import SeedCompanyRules, load_seed
from nowcaster.backtest import BacktestReport, WalkForward
from nowcaster.backtest_report import (
    GST_NOTE,
    HEAD_TO_HEAD_ZERO,
    REAL_ZERO_OPENING,
    SYNTHETIC_HEADING,
    TITLE,
    TRENDS_NOTE,
    Inventory,
    head_to_head_text,
    opening_line,
    read_inventory,
    render_json,
    render_markdown,
)
from nowcaster.cli import app
from nowcaster.ridge import RidgeGrowthModel
from typer.testing import CliRunner, Result

from tests.backtest.ridge_helpers import feature_row, linear_rows, small_synthetic_report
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


def _store_counts(engine: sa.Engine) -> tuple[int, ...]:
    with engine.connect() as conn:
        return tuple(
            int(conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one())
            for table in (predictions, observations, reveal_events, collector_runs)
        )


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
    before = _store_counts(migrated_db)
    out = tmp_path / "OUT"
    result = _invoke(["backtest", "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert _store_counts(migrated_db) == before, "the command must write nothing to the store"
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
    # Every row of either section is labelled BACKTEST and carries its data kind.
    for section, kind in ((real, "REAL"), (synthetic, "SYNTHETIC")):
        for key in ("rows", "skipped", "folds"):
            for item in section[key]:
                assert item["label"] == "BACKTEST" and item["data_kind"] == kind, (key, item)
    assert len(real["skipped"]) == 24
    assert {item["reason"] for item in real["skipped"]} == {"missing_seed_quarter"}
    text = md.decode("ascii")
    assert text.splitlines()[0] == f"# {TITLE}"
    assert text.splitlines()[2] == REAL_ZERO_OPENING
    assert SYNTHETIC_HEADING in text
    _assert_no_win_language(text)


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


# --- report content (Task 2 Test 5, as amended by the owner: no verdict, a neutral count) ----

FORBIDDEN_PHRASES = ("beats the baseline", "ridge beats")
WIN_WORDS = re.compile(r"\b(wins?|winner|won|outperform\w*|beats?)\b", re.IGNORECASE)


@pytest.fixture(scope="module")
def synthetic_report() -> BacktestReport:
    return small_synthetic_report()


def _real(engine: sa.Engine) -> tuple[BacktestReport, Inventory]:
    _load_real_seed(engine)
    u = universe()

    def make(as_of: datetime) -> PointInTimeReader:
        return PointInTimeReader(engine, as_of, "backtest")

    report = WalkForward(u.enabled(), u.breaks, make, NOW, "REAL", model=RidgeGrowthModel()).run()
    return report, read_inventory(u.enabled(), make(NOW))


def _with_head_to_head(report: BacktestReport, folds: int, lower: int) -> BacktestReport:
    overall = dataclasses.replace(
        report.overall, head_to_head_folds=folds, head_to_head_beats=lower
    )
    return dataclasses.replace(report, overall=overall)


def _assert_no_win_language(text: str) -> None:
    lowered = text.lower()
    for phrase in FORBIDDEN_PHRASES:
        assert phrase not in lowered, phrase
    assert WIN_WORDS.search(text) is None, WIN_WORDS.search(text)


def test_each_graded_row_shows_n_train_alpha_and_features_used(
    migrated_db: sa.Engine, synthetic_report: BacktestReport
) -> None:
    real, inventory = _real(migrated_db)
    markdown = render_markdown(real, synthetic_report, inventory)
    modelled = [r for r in synthetic_report.rows if r.model is not None]
    assert modelled
    lines = markdown.split(SYNTHETIC_HEADING, 1)[1].splitlines()
    for row in modelled:
        assert row.model is not None
        used = row.model.metadata["features_used"].replace("|", " ")
        prefix = f"| {row.ticker} | {row.fiscal_quarter} | "
        matches = [line for line in lines if line.startswith(prefix)]
        assert len(matches) == 1
        cells = [c.strip() for c in matches[0].strip("|").split("|")]
        assert cells[3] == str(row.n_train) == row.model.metadata["n_train"]
        assert cells[4] == row.model.metadata["alpha"]
        assert cells[5] == used


@pytest.mark.parametrize(("folds", "lower"), [(10, 6), (10, 5), (10, 0), (10, 10), (1, 1)])
def test_head_to_head_is_a_neutral_synthetic_count(
    synthetic_report: BacktestReport, folds: int, lower: int
) -> None:
    text = head_to_head_text(_with_head_to_head(synthetic_report, folds, lower))
    assert text.startswith("SYNTHETIC harness validation:")
    assert f"on {folds} graded folds" in text
    assert f"lower absolute error on {lower} " in text
    assert f"error on {folds - lower}." in text
    assert "not a performance claim" in text
    _assert_no_win_language(text)


def test_zero_folds_claims_nothing(synthetic_report: BacktestReport) -> None:
    text = head_to_head_text(_with_head_to_head(synthetic_report, 0, 0))
    assert text == HEAD_TO_HEAD_ZERO
    assert "nothing is claimed" in text


@pytest.mark.parametrize(("folds", "lower"), [(10, 9), (10, 2)])
def test_markdown_never_uses_win_language(
    migrated_db: sa.Engine, synthetic_report: BacktestReport, folds: int, lower: int
) -> None:
    real, inventory = _real(migrated_db)
    markdown = render_markdown(real, _with_head_to_head(synthetic_report, folds, lower), inventory)
    _assert_no_win_language(markdown)


# --- Task 3: the honest text ----------------------------------------------------------------


def test_real_section_states_zero_folds_and_the_reasons(
    migrated_db: sa.Engine, synthetic_report: BacktestReport
) -> None:
    real, inventory = _real(migrated_db)
    assert real.rows == ()
    markdown = render_markdown(real, synthetic_report, inventory)
    lines = markdown.splitlines()
    assert lines[0] == f"# {TITLE}"
    assert lines[1] == ""
    assert lines[2] == REAL_ZERO_OPENING
    real_part, synthetic_part = markdown.split(f"## {SYNTHETIC_HEADING}", 1)
    assert "No historical quarter can be backtested" in real_part
    assert "the verified seed (8 quarters per company, Q3FY25..Q2FY27) is too short" in real_part
    assert real_part.count("missing_seed_quarter") == 24
    assert "Graded folds per company: DMART 0, ETERNAL 0, TITAN 0." in real_part
    assert "GST rows: none visible at the horizon" in real_part
    assert "Trends rows: none visible at the horizon" in real_part
    # Trends contributes nothing; GST backfill is not point-in-time (owner addendum, item 2).
    assert TRENDS_NOTE in real_part and GST_NOTE in real_part
    assert "baseline plus GST features only" in TRENDS_NOTE
    assert "03-DATA-GAP.md" in GST_NOTE and "lookahead" in GST_NOTE
    assert "SYNTHETIC - NOT REAL DATA" in f"## {SYNTHETIC_HEADING}"
    assert "SYNTHETIC harness validation" in synthetic_part
    assert "baseline-only rule" in synthetic_part
    assert "Trends features are missing in every historical fold (P-05)" in synthetic_part
    document = json.loads(render_json(real, synthetic_report, inventory))
    assert document["opening"] == REAL_ZERO_OPENING
    assert document["real"]["zero_fold_statement"].startswith(
        "No historical quarter can be backtested"
    )


def test_opening_line_is_derived_from_the_real_folds(
    migrated_db: sa.Engine, synthetic_report: BacktestReport
) -> None:
    real, _ = _real(migrated_db)
    assert opening_line(real) == REAL_ZERO_OPENING
    counted = dict(real.by_company)
    dmart = counted["DMART"]
    counted["DMART"] = dataclasses.replace(dmart, baseline=dataclasses.replace(dmart.baseline, n=3))
    pretend = dataclasses.replace(real, by_company=counted)
    line = opening_line(pretend)
    assert line != REAL_ZERO_OPENING
    assert "DMART 3, ETERNAL 0, TITAN 0" in line
    assert "0 folds per company" not in line
