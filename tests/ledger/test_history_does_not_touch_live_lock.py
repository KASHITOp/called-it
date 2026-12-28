"""The live lock is unaffected by the Phase 3 history (``data/history``).

Two identical stores get the same synthetic seed and the same lock instant. One of them also
has every real history row loaded (as unverified candidates). The Q3FY27 lock outputs
(ledger hashes, canonical payloads, feature snapshots) must be byte-identical. A static check
adds that nothing under ``nowcaster/src`` imports or names the history package or file.

Synthetic seed only; no real prediction is locked.
"""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from calledit_data.db.engine import make_engine
from calledit_data.db.settings import get_settings
from calledit_data.history import HISTORY_CSV, load_history
from typer.testing import CliRunner

from tests.conftest import REPO_ROOT, alembic_config, sqlite_url
from tests.ledger.lock_helpers import PREREG_BYTES, UNIVERSE_SOURCE, LockEnv

HISTORY_LOADED_AT = datetime(2026, 11, 28, 2, 0, 0, tzinfo=UTC)


def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> LockEnv:
    # One directory for both runs (cleared between them): the rules record hashes its path.
    tmp_path = tmp_path / "run"
    shutil.rmtree(tmp_path, ignore_errors=True)
    tmp_path.mkdir()
    monkeypatch.setenv("DATABASE_URL", sqlite_url(tmp_path / "ledger-test.db"))
    monkeypatch.setenv("CALLEDIT_ENV", "test")
    command.upgrade(alembic_config(), "head")
    engine = make_engine(get_settings())
    prereg = tmp_path / "PREREGISTRATION.md"
    prereg.write_bytes(PREREG_BYTES)
    universe = tmp_path / "universe.toml"
    universe.write_bytes(UNIVERSE_SOURCE.read_bytes())
    monkeypatch.setenv("CALLEDIT_PREREG_PATH", str(prereg))
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(universe))
    return LockEnv(engine=engine, runner=CliRunner(), prereg=prereg, universe=universe)


def _lock(env: LockEnv) -> list[tuple]:
    env.load_seed()
    assert env.rules().exit_code == 0
    result = env.predict()
    assert result.exit_code == 0, result.output
    with env.engine.connect() as conn:
        rows = conn.execute(
            sa.text(
                "select seq, record_kind, hash, prev_hash, payload_canonical from predictions order by seq"
            )
        ).all()
    assert len(rows) == 4
    return [tuple(r) for r in rows]


def test_q3fy27_lock_is_byte_identical_with_and_without_the_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    without = _env(tmp_path, monkeypatch, "without")
    rows_without = _lock(without)
    without.engine.dispose()

    with_history = _env(tmp_path, monkeypatch, "with")
    loaded = load_history(
        with_history.engine,
        REPO_ROOT / HISTORY_CSV,
        now=HISTORY_LOADED_AT,
        allow_unverified=True,
    )
    assert loaded == 21
    rows_with = _lock(with_history)
    with_history.engine.dispose()

    assert rows_with == rows_without


def test_nothing_in_the_live_path_reads_the_history() -> None:
    offenders = [
        str(path.relative_to(REPO_ROOT))
        for path in (REPO_ROOT / "nowcaster" / "src").rglob("*.py")
        if "calledit_data.history" in path.read_text(encoding="utf-8")
        or "data/history" in path.read_text(encoding="utf-8")
        or "quarterly_revenue_history" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
