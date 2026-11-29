"""Plan 02-10: ``nowcast watchdog`` and the pure evaluator behind it.

Tracer (Task 1): the command over a REAL chain in a temp SQLite store with the SYNTHETIC seed:
healthy exits 0, a database ahead of git exits 1, an unreachable database exits 1.

Every instant is a literal and ``time_machine`` freezes the clock for the CLI; nothing here reads
the wall clock, touches the network or uses real predictions.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from nowcaster.exit_codes import EXIT_OK

from tests.ledger.lock_helpers import LOCK_TIME, LockEnv

QUARTER = "Q3FY27"


def _lock_and_export(env: LockEnv, tmp_path: Path) -> Path:
    """Rules record and three SYNTHETIC predictions locked at LOCK_TIME, exported to a temp dir."""
    env.load_seed()
    assert env.rules().exit_code == 0
    assert env.predict().exit_code == EXIT_OK
    out = tmp_path / "exported-ledger"
    exported = env.invoke(["ledger", "export", "--out", str(out)], LOCK_TIME)
    assert exported.exit_code == 0, exported.output
    return out


def _watchdog(env: LockEnv, ledger_dir: Path, at, tmp_path: Path, *extra: str):
    report = tmp_path / "report" / "watchdog-report.md"
    result = env.invoke(
        [
            "watchdog",
            "--quarter",
            QUARTER,
            "--ledger-dir",
            str(ledger_dir),
            "--report",
            str(report),
            *extra,
        ],
        at,
    )
    return result, report


def test_a_healthy_chain_exits_0_with_no_alert_line(lock_env: LockEnv, tmp_path: Path) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    result, report = _watchdog(lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path)
    assert result.exit_code == 0, result.output
    assert "ALERT" not in result.output
    assert "0 alert(s)" in result.output
    assert report.is_file()


def test_a_database_ahead_of_git_for_more_than_three_hours_exits_1(
    lock_env: LockEnv, tmp_path: Path
) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    # one more lock reaches the database but is never exported (the git witness push failed)
    later = LOCK_TIME + timedelta(hours=1)
    assert lock_env.predict("Q3FY27", later).exit_code == EXIT_OK
    assert lock_env.count() == 7

    result, _ = _watchdog(lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path)
    assert result.exit_code == 1, result.output
    assert "ALERT git_behind_db ledger:" in result.output

    # inside the 3 hour lag the same state is not yet a problem
    result, _ = _watchdog(lock_env, ledger, later + timedelta(hours=3), tmp_path)
    assert result.exit_code == 0, result.output
    result, _ = _watchdog(lock_env, ledger, later + timedelta(hours=3, seconds=1), tmp_path)
    assert result.exit_code == 1, result.output


def test_an_unreachable_database_is_a_loud_alert_never_a_fallback(
    lock_env: LockEnv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    missing = tmp_path / "secret-dir" / "gone.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{missing.as_posix()}")
    result, _ = _watchdog(lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path)
    assert result.exit_code == 1, result.output
    assert "ALERT db_unreachable database:" in result.output
    assert "secret-dir" not in result.output and "gone.db" not in result.output
    assert not missing.exists() and not missing.parent.exists()  # nothing was created either


def test_alert_lines_and_the_report_carry_no_url_at_sign_or_sqlite_path(
    lock_env: LockEnv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'nowhere.db').as_posix()}")
    result, report = _watchdog(lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path)
    assert result.exit_code == 1
    for text in (result.output, report.read_text(encoding="utf-8")):
        assert "http" not in text.lower()
        assert "@" not in text
        assert "sqlite" not in text.lower()
        assert ".db" not in text
        assert str(tmp_path) not in text and tmp_path.as_posix() not in text
