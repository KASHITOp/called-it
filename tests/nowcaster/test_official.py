"""LEDG-06: the official call is derived on read from the public ledger and stored nowhere.

Tracer tests run against the real committed ``ledger/ledger.jsonl``; the expected value is
found independently in the file, so the test stays true as later weekly locks append.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from nowcaster.cli import app
from typer.testing import CliRunner

from tests.conftest import REPO_ROOT

LEDGER_DIR = REPO_ROOT / "ledger"
UNIVERSE = REPO_ROOT / "config" / "universe.toml"
TICKERS = ("DMART", "ETERNAL", "TITAN")


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch) -> CliRunner:
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(UNIVERSE))
    return CliRunner()


def _real_records() -> list[dict[str, str]]:
    lines = (LEDGER_DIR / "ledger.jsonl").read_text(encoding="ascii").splitlines()
    return [json.loads(line) for line in lines]


def _expected_seq(ticker: str, quarter: str) -> int:
    """Highest-seq valid prediction, found independently of ``derive``."""
    records = _real_records()
    best = -1
    for rec in records:
        if (
            rec["record_kind"] == "prediction"
            and rec["ticker"] == ticker
            and rec["fiscal_quarter"] == quarter
            and records[int(rec["rules_seq"])]["record_kind"] == "rules"
            and rec["locked_at"] < rec["earliest_plausible_reveal"]
        ):
            best = max(best, int(rec["seq"]))
    return best


def test_tracer_prints_one_official_line_per_company(runner: CliRunner) -> None:
    result = runner.invoke(
        app, ["official", "--quarter", "Q3FY27", "--ledger-dir", str(LEDGER_DIR)]
    )
    assert result.exit_code == 0, result.output
    lines = {
        line.split()[0]: line for line in result.output.splitlines() if " OFFICIAL seq=" in line
    }
    assert tuple(sorted(lines)) == TICKERS
    for ticker in TICKERS:
        expected = _expected_seq(ticker, "Q3FY27")
        assert expected >= 1
        assert f" OFFICIAL seq={expected} " in lines[ticker]
        record = _real_records()[expected]
        assert f"locked_at={record['locked_at']}" in lines[ticker]
        assert f"point_inr_cr={record['point_inr_cr']}" in lines[ticker]
        assert f"model_version={record['model_version']}" in lines[ticker]
        assert f"lock_kind={record['lock_kind']}" in lines[ticker]
        assert f"rules_seq={record['rules_seq']}" in lines[ticker]


def test_quarter_without_a_lock_has_no_official_call(runner: CliRunner) -> None:
    result = runner.invoke(
        app, ["official", "--quarter", "Q2FY27", "--ledger-dir", str(LEDGER_DIR)]
    )
    assert result.exit_code == 0, result.output
    missing = [line for line in result.output.splitlines() if "NO OFFICIAL CALL" in line]
    assert len(missing) == 3
    assert " OFFICIAL seq=" not in result.output


def test_bad_quarter_exits_2(runner: CliRunner) -> None:
    result = runner.invoke(app, ["official", "--quarter", "nonsense"])
    assert result.exit_code == 2


def test_missing_ledger_dir_exits_1(runner: CliRunner, tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["official", "--quarter", "Q3FY27", "--ledger-dir", str(tmp_path / "nowhere")]
    )
    assert result.exit_code == 1
