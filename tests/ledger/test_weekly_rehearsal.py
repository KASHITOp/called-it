"""02-14 rehearsal, offline: the scheduled weekly lock on top of the real chain, into scratch.

The chain as it stood before that lock (the FROZEN seq 0-3 fixture, tests/ledger_fixtures.py,
never the live head, which has since moved on) is replayed, byte for byte, into a scratch store
migrated to head. The real seed CSV, the real ``PREREGISTRATION.md`` and the real
``config/universe.toml`` are used read-only. Then exactly what ``lock.yml`` runs on
the Tuesday 06:00 UTC schedule event is run against that scratch store:

    nowcast predict --quarter Q3FY27 --kind weekly --skip-expired

and the result is exported to a scratch ledger directory, checked with the standalone
``scripts/verify_ledger.py`` (including the rules-file drift gate), and the OpenTimestamps stamp
input is formed exactly as the workflow forms it (nothing is submitted to any calendar).

Nothing here writes the repository's ``ledger/``: the test asserts its bytes are unchanged (it is
only hashed, never read for records). The four guard refusals run on the same replayed chain.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
from calledit_data.db.schema import predictions
from calledit_data.store.writer import RevealEventIn
from nowcaster.exit_codes import EXIT_OK, EXIT_PARTIAL, EXIT_REFUSED
from typer.testing import CliRunner

from tests.conftest import REPO_ROOT
from tests.leakage.store_helpers import add_events
from tests.ledger.lock_helpers import LockEnv
from tests.ledger_fixtures import FROZEN_SEQ3

LIVE_LEDGER = REPO_ROOT / "ledger"  # only hashed, to prove this test never writes it
CHAIN = FROZEN_SEQ3  # the chain the 15 Dec weekly lock was made on
SEED_CSV = REPO_ROOT / "data" / "seed" / "quarterly_revenue.csv"
PREREG = REPO_ROOT / "PREREGISTRATION.md"
UNIVERSE = REPO_ROOT / "config" / "universe.toml"

# The first scheduled weekly lock after go-live: Tuesday 15 Dec 2026, cron "0 6 * * 2".
WEEKLY_AT = datetime(2026, 12, 15, 6, 0, 0, tzinfo=UTC)
SEED_AT = WEEKLY_AT - timedelta(minutes=2)  # the workflow loads the seed just before predicting
WEEKLY_ARGS = ["--quarter", "Q3FY27", "--kind", "weekly", "--skip-expired"]


def _parse_ts(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def _live_lines() -> list[str]:
    return (CHAIN / "ledger.jsonl").read_bytes().decode("ascii").splitlines()


def _tree_digest(folder: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        digest.update(path.relative_to(folder).as_posix().encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _replay_live_chain(engine: sa.Engine) -> None:
    """Insert every committed live record into the scratch store, byte for byte."""
    with engine.begin() as conn:
        for line in _live_lines():
            payload = json.loads(line)
            kind = payload["record_kind"]
            values: dict[str, object] = {
                "seq": int(payload["seq"]),
                "record_kind": kind,
                "payload_canonical": line,
                "hash": hashlib.sha256(line.encode("ascii")).hexdigest(),
                "prev_hash": payload["prev_hash"],
            }
            if kind == "rules":
                values["created_at"] = _parse_ts(payload["recorded_at"])
            elif kind == "prediction":
                snapshot = CHAIN / "snapshots" / f"{payload['seq']}.json"
                values.update(
                    created_at=_parse_ts(payload["locked_at"]),
                    ticker=payload["ticker"],
                    fiscal_quarter=payload["fiscal_quarter"],
                    model_version=payload["model_version"],
                    predicted_revenue_cr=Decimal(payload["point_inr_cr"]),
                    baseline_cr=Decimal(payload["baseline_inr_cr"]),
                    feature_snapshot=snapshot.read_bytes().decode("ascii"),
                )
            elif kind == "gap":
                values.update(
                    created_at=_parse_ts(payload["attempted_at"]),
                    ticker=payload["ticker"],
                    fiscal_quarter=payload["fiscal_quarter"],
                    model_version=payload["model_version"],
                )
            else:  # pragma: no cover - a new record kind must be taught to this replay
                raise AssertionError(f"unknown record kind {kind}")
            conn.execute(sa.insert(predictions).values(**values))


def _latest_rules() -> tuple[int, str, datetime]:
    for line in reversed(_live_lines()):
        payload = json.loads(line)
        if payload["record_kind"] == "rules":
            digest = hashlib.sha256(line.encode("ascii")).hexdigest()
            return int(payload["seq"]), digest, _parse_ts(payload["recorded_at"])
    raise AssertionError("the live ledger has no rules record")


@pytest.fixture
def rehearsal(migrated_db: sa.Engine, monkeypatch: pytest.MonkeyPatch) -> LockEnv:
    monkeypatch.setenv("CALLEDIT_PREREG_PATH", str(PREREG))
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(UNIVERSE))
    env = LockEnv(engine=migrated_db, runner=CliRunner(), prereg=PREREG, universe=UNIVERSE)
    _replay_live_chain(migrated_db)
    loaded = env.invoke(["seed", "load", "--csv", str(SEED_CSV), "--require-verified"], SEED_AT)
    assert loaded.exit_code == 0, loaded.output
    return env


def test_the_replayed_chain_is_the_live_chain(rehearsal: LockEnv) -> None:
    rows = rehearsal.rows()
    assert [r["payload_canonical"] for r in rows] == _live_lines()
    assert [r["seq"] for r in rows] == list(range(len(rows)))


def test_weekly_lock_rehearsal_on_the_live_chain(rehearsal: LockEnv, tmp_path: Path) -> None:
    live_before = _tree_digest(LIVE_LEDGER)
    start = len(_live_lines())
    rules_seq, rules_hash, _ = _latest_rules()

    result = rehearsal.invoke(["predict", *WEEKLY_ARGS], WEEKLY_AT)
    assert result.exit_code == EXIT_OK, result.output
    assert result.output.count(" LOCKED seq=") == 3

    new = rehearsal.rows()[start:]
    assert [r["seq"] for r in new] == [start, start + 1, start + 2]
    assert [r["payload"]["ticker"] for r in new] == ["DMART", "ETERNAL", "TITAN"]
    for row in new:
        payload = row["payload"]
        assert payload["record_kind"] == "prediction"
        assert payload["fiscal_quarter"] == "Q3FY27"
        assert payload["lock_kind"] == "weekly"
        assert payload["rules_seq"] == str(rules_seq)
        assert payload["rules_hash"] == rules_hash
        assert payload["locked_at"] == payload["data_cutoff"] == "2026-12-15T06:00:00Z"
        assert payload["locked_at"] < payload["earliest_plausible_reveal"]

    # Export to a scratch ledger dir and check it with the standalone verifier.
    scratch = tmp_path / "scratch-ledger"
    exported = rehearsal.invoke(["ledger", "export", "--out", str(scratch)], WEEKLY_AT)
    assert exported.exit_code == 0, exported.output
    for seq in range(1, start + 3):
        assert (scratch / "snapshots" / f"{seq}.json").is_file()
    verify = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "verify_ledger.py"),
            str(scratch / "ledger.jsonl"),
            "--check-rules-files",
            str(PREREG),
            str(UNIVERSE),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert verify.returncode == 0, verify.stdout + verify.stderr

    # The OTS stamp request, formed exactly as lock.yml forms it, and not submitted.
    head = rehearsal.invoke(["ledger", "head", "--ledger-dir", str(scratch)], WEEKLY_AT)
    assert head.exit_code == 0, head.output
    head_line = head.output.strip()
    assert head_line.startswith(f"seq={start + 2} ")
    want = head_line.rsplit("hash=", 1)[1]
    stamp_input = tmp_path / f"{start + 2}"
    written = rehearsal.invoke(
        ["ledger", "head", "--ledger-dir", str(scratch), "--write-bytes", str(stamp_input)],
        WEEKLY_AT,
    )
    assert written.exit_code == 0, written.output
    assert hashlib.sha256(stamp_input.read_bytes()).hexdigest() == want == new[-1]["hash"]

    assert _tree_digest(LIVE_LEDGER) == live_before, "the live ledger/ directory changed"


def _reveal_event(at: datetime) -> RevealEventIn:
    return RevealEventIn(
        ticker="DMART",
        fiscal_quarter="Q3FY27",
        event_kind="business_update",
        event_at=at,
        availability_basis="exchange_timestamp",
        source_ref="https://example.invalid/synthetic-rehearsal-event",
    )


def test_guard_quarter_not_started(rehearsal: LockEnv) -> None:
    before = rehearsal.count()
    result = rehearsal.invoke(["predict", "--quarter", "Q4FY27", "--kind", "weekly"], WEEKLY_AT)
    assert result.exit_code == EXIT_REFUSED, result.output
    assert "quarter_not_started" in result.output
    assert rehearsal.count() == before


def test_guard_past_earliest_plausible_reveal(rehearsal: LockEnv) -> None:
    before = rehearsal.count()
    after_every_reveal = datetime(2027, 1, 7, 0, 0, 0, tzinfo=UTC)
    result = rehearsal.invoke(["predict", "--quarter", "Q3FY27"], after_every_reveal)
    assert result.exit_code == EXIT_REFUSED, result.output
    assert "past_earliest_plausible_reveal" in result.output
    assert rehearsal.count() == before


def test_guard_reveal_event_known(rehearsal: LockEnv) -> None:
    add_events(rehearsal.engine, [_reveal_event(WEEKLY_AT - timedelta(hours=1))], SEED_AT)
    before = rehearsal.count()
    result = rehearsal.invoke(["predict", *WEEKLY_ARGS], WEEKLY_AT)
    assert result.exit_code == EXIT_PARTIAL, result.output
    assert "reveal_event_known" in result.output
    tickers = [r["payload"]["ticker"] for r in rehearsal.rows()[before:]]
    assert tickers == ["ETERNAL", "TITAN"]


def test_guard_lock_before_rules(rehearsal: LockEnv) -> None:
    before = rehearsal.count()
    _, _, rules_at = _latest_rules()
    result = rehearsal.invoke(["predict", "--quarter", "Q3FY27"], rules_at - timedelta(hours=1))
    assert result.exit_code == EXIT_REFUSED, result.output
    assert "lock_before_rules" in result.output
    assert rehearsal.count() == before
