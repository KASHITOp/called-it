"""Tracer: SYNTHETIC GST rows -> store -> PointInTimeReader -> build_features -> ``nowcast features``.

Every value here is SYNTHETIC test data (see ``tests/leakage/feature_helpers.py``). The wall
clock is moved far away with time_machine to prove the command never reads it: the instant is
the explicit ``--as-of``.
"""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
import time_machine
from nowcaster.cli import app
from typer.testing import CliRunner

from tests.conftest import REPO_ROOT
from tests.leakage.feature_helpers import (
    NATIONAL,
    month_end,
    months,
    national_row,
    obs_id_of,
    plant,
)

UNIVERSE = REPO_ROOT / "config" / "universe.toml"
FAR_AWAY = datetime(2031, 6, 15, 9, 0, 0, tzinfo=UTC)
GST_MONTHS = months((2025, 10), (2026, 11))


def _value(period: date) -> Decimal:
    """SYNTHETIC: 100000 + 1000 per month since Oct 2025 (Oct 2025 = 100000)."""
    index = (period.year - 2025) * 12 + period.month - 10
    return Decimal(100000 + 1000 * index)


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(UNIVERSE))
    return CliRunner()


@pytest.fixture
def gst_store(migrated_db: sa.Engine) -> sa.Engine:
    plant(migrated_db, [national_row(m, _value(m)) for m in GST_MONTHS])
    return migrated_db


def _features(runner: CliRunner, *args: str) -> tuple[int, str]:
    with time_machine.travel(FAR_AWAY, tick=False):
        result = runner.invoke(app, ["features", *args])
    return result.exit_code, result.output


def _lines(output: str) -> dict[str, dict[str, str]]:
    """Feature lines ``NAME value=V obs=IDS note=N`` as {NAME: {value, obs, note}}."""
    found: dict[str, dict[str, str]] = {}
    for line in output.splitlines():
        head, _, rest = line.partition(" value=")
        if not rest:
            continue
        value, _, rest = rest.partition(" obs=")
        obs, _, note = rest.partition(" note=")
        found[head] = {"value": value, "obs": obs, "note": note}
    return found


def _header(output: str, key: str) -> str:
    prefix = f"{key}: "
    return next(line[len(prefix) :] for line in output.splitlines() if line.startswith(prefix))


def test_dmart_gst_nat_yoy_with_lineage_and_dummies(
    gst_store: sa.Engine, runner: CliRunner
) -> None:
    code, out = _features(runner, "--ticker", "DMART", "--as-of", "2026-12-01")
    assert code == 0, out
    assert _header(out, "ticker") == "DMART"
    assert _header(out, "quarter").startswith("Q3FY27 ")
    assert _header(out, "as_of") == "2026-11-30T18:30:00Z (2026-12-01 00:00:00 IST)"
    assert _header(out, "mode") == "backtest"

    feats = _lines(out)
    # Nov 2026 is published 1 Dec 23:59:59 IST, after as_of: only the October pair is known.
    oct26, oct25 = month_end(2026, 10), month_end(2025, 10)
    expected = _value(oct26) / _value(oct25) - 1
    assert Decimal(feats["gst_nat_yoy"]["value"]) == expected.quantize(Decimal("0.000001"))
    ids = sorted(
        [
            obs_id_of(gst_store, NATIONAL, oct26, "base"),
            obs_id_of(gst_store, NATIONAL, oct25, "base"),
        ]
    )
    assert feats["gst_nat_yoy"]["obs"] == "|".join(str(i) for i in ids)
    assert feats["gst_nat_yoy"]["note"] == "months=2026-10"
    assert Decimal(feats["q_of_fy_3"]["value"]) == 1
    assert Decimal(feats["q_of_fy_2"]["value"]) == 0
    assert Decimal(feats["q_of_fy_4"]["value"]) == 0
    assert list(feats) == [
        "gst_nat_yoy",
        "gst_state_yoy",
        "trends_yoy",
        "q_of_fy_2",
        "q_of_fy_3",
        "q_of_fy_4",
        "break_in_window",
    ]
    sha = _header(out, "features_sha256")
    assert len(sha) == 64 and all(c in "0123456789abcdef" for c in sha)

    # Same store, same as_of, different wall clock: byte-identical output.
    with time_machine.travel(FAR_AWAY + timedelta(days=400), tick=False):
        again = runner.invoke(app, ["features", "--ticker", "DMART", "--as-of", "2026-12-01"])
    assert again.output == out


def test_an_instant_after_the_november_release_pairs_two_months(
    gst_store: sa.Engine, runner: CliRunner
) -> None:
    code, out = _features(runner, "--ticker", "DMART", "--as-of", "2026-12-02T00:00:00+05:30")
    assert code == 0, out
    assert _lines(out)["gst_nat_yoy"]["note"] == "months=2026-10|2026-11"


@pytest.mark.parametrize(
    "args",
    [
        ["--ticker", "NOPE", "--as-of", "2026-12-01"],
        ["--ticker", "dmart", "--as-of", "2026-12-01"],
        ["--ticker", "DMART", "--as-of", "2026-12-01T00:00:00"],
        ["--ticker", "DMART", "--as-of", "2026-12-01T00:00:00.5+00:00"],
        ["--ticker", "DMART", "--as-of", "yesterday"],
        ["--ticker", "DMART", "--as-of", "2026-12-01", "--quarter", "Q5FY27"],
        ["--ticker", "DMART", "--as-of", "2026-12-01", "--mode", "future"],
    ],
    ids=["unknown", "wrong-case", "naive", "sub-second", "garbage", "bad-quarter", "bad-mode"],
)
def test_bad_arguments_exit_2(gst_store: sa.Engine, runner: CliRunner, args: list[str]) -> None:
    code, out = _features(runner, *args)
    assert code == 2, out
    assert "features_sha256" not in out


def test_a_disabled_ticker_exits_2(
    gst_store: sa.Engine, runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = UNIVERSE.read_bytes().decode("utf-8")
    marker = 'ticker = "TITAN"'
    head, _, tail = text.partition(marker)
    tail = tail.replace("enabled = true", "enabled = false", 1)
    disabled = tmp_path / "universe-titan-disabled.toml"
    disabled.write_bytes((head + marker + tail).encode("utf-8"))
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(disabled))
    code, out = _features(runner, "--ticker", "TITAN", "--as-of", "2026-12-01")
    assert code == 2, out
    code, out = _features(runner, "--ticker", "DMART", "--as-of", "2026-12-01")
    assert code == 0, out


def test_quarter_overrides_the_derived_quarter(gst_store: sa.Engine, runner: CliRunner) -> None:
    code, out = _features(
        runner, "--ticker", "DMART", "--as-of", "2026-12-01", "--quarter", "Q2FY27"
    )
    assert code == 0, out
    assert _header(out, "quarter").startswith("Q2FY27 ")
    feats = _lines(out)
    assert Decimal(feats["q_of_fy_2"]["value"]) == 1
    assert Decimal(feats["q_of_fy_3"]["value"]) == 0
    # Q2FY27 is Jul-Sep 2026; the store has no 2025 base for those months.
    assert feats["gst_nat_yoy"]["value"] == "missing"
    assert feats["gst_nat_yoy"]["obs"] == "none"


def test_live_mode_also_requires_ingested_at(gst_store: sa.Engine, runner: CliRunner) -> None:
    # A SYNTHETIC restated October 2026, available before as_of but loaded after it.
    as_of = datetime(2026, 11, 30, 18, 30, 0, tzinfo=UTC)
    late = national_row(
        month_end(2026, 10),
        "999999.00",
        available_at=datetime(2026, 11, 20, 18, 29, 59, tzinfo=UTC),
        vintage="restated",
        ref="loaded-late",
    )
    plant(gst_store, [late], ingested_at=as_of + timedelta(seconds=1))
    _, backtest = _features(runner, "--ticker", "DMART", "--as-of", "2026-12-01")
    code, live = _features(runner, "--ticker", "DMART", "--as-of", "2026-12-01", "--mode", "live")
    assert code == 0, live
    assert _header(live, "mode") == "live"
    late_id = str(obs_id_of(gst_store, NATIONAL, month_end(2026, 10), "loaded-late"))
    assert late_id in _lines(backtest)["gst_nat_yoy"]["obs"].split("|")
    assert late_id not in _lines(live)["gst_nat_yoy"]["obs"].split("|")
    expected = _value(month_end(2026, 10)) / _value(month_end(2025, 10)) - 1
    assert Decimal(_lines(live)["gst_nat_yoy"]["value"]) == expected.quantize(Decimal("0.000001"))


def test_no_local_store_exits_1_and_creates_nothing(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "nowhere" / "absent.db"
    secret_url = f"sqlite:///{missing.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", secret_url)
    monkeypatch.setenv("CALLEDIT_ENV", "test")
    result = runner.invoke(app, ["features", "--ticker", "DMART", "--as-of", "2026-12-01"])
    assert result.exit_code == 1, result.output
    assert "features: no store to read (nothing was created)" in result.output
    assert secret_url not in result.output
    assert missing.as_posix() not in result.output
    assert not missing.exists()
    assert not missing.parent.exists()


def test_output_never_contains_the_database_url(
    gst_store: sa.Engine, runner: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = os.environ["DATABASE_URL"]
    _, out = _features(runner, "--ticker", "DMART", "--as-of", "2026-12-01")
    assert url not in out
