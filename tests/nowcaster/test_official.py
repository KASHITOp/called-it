"""LEDG-06: the official call is derived on read from the public ledger and stored nowhere.

Tracer tests run against the real committed ``ledger/ledger.jsonl``; the expected value is
found independently in the file, so the test stays true as later weekly locks append.

The rule tests further down use SYNTHETIC ledgers built in tmp_path with the production
canonicaliser and hash. None of those values is a real prediction.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.db.schema import metadata, predictions
from nowcaster.cli import app
from nowcaster.ledger.canonical import GENESIS_PREV_HASH, canonicalize, sha256_hex
from nowcaster.official import LedgerRecord, OfficialCall, OfficialError, derive, load_ledger
from typer.testing import CliRunner

from tests.conftest import REPO_ROOT
from tests.ledger_fixtures import live_ledger_dir

# The live ledger (or the future-lock regression test's copy): the tests that read it carry the
# live_ledger marker and assert only invariants (the official call is the highest valid lock).
LEDGER_DIR = live_ledger_dir()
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


@pytest.mark.live_ledger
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


@pytest.mark.live_ledger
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


@pytest.mark.live_ledger
def test_real_ledger_passes_the_chain_check() -> None:
    records = load_ledger(LEDGER_DIR / "ledger.jsonl")
    assert records[0].payload["record_kind"] == "rules"
    assert [r.seq for r in records] == list(range(len(records)))


# ---------------------------------------------------------------------------------------------
# Full derivation rules on SYNTHETIC ledgers.
# ---------------------------------------------------------------------------------------------

QUARTER = FiscalQuarter.parse("Q3FY27")
EPR = {"DMART": "2026-12-31T18:30:00Z", "TITAN": "2027-01-01T18:30:00Z"}
T0 = datetime(2026, 12, 1, 6, 0, 0, tzinfo=UTC)


def _ts(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


class Chain:
    """A SYNTHETIC valid chain: a rules record at seq 0, then whatever the test appends."""

    def __init__(self) -> None:
        self.payloads: list[dict[str, str]] = []
        self.hashes: list[str] = []
        self._append({"record_kind": "rules", "rules_id": "synthetic-rules"})

    def _append(self, fields: dict[str, str]) -> int:
        seq = len(self.payloads)
        payload = {
            "scheme": "calledit-ledger-v1",
            "seq": str(seq),
            "prev_hash": self.hashes[-1] if self.hashes else GENESIS_PREV_HASH,
            **fields,
        }
        self.payloads.append(payload)
        self.hashes.append(sha256_hex(canonicalize(payload)))
        return seq

    def prediction(
        self,
        ticker: str = "DMART",
        *,
        locked_at: datetime = T0,
        model: str = "baseline-sqly@1.0.0",
        kind: str = "weekly",
        rules_seq: str = "0",
        rules_hash: str | None = None,
        quarter: str = "Q3FY27",
    ) -> int:
        return self._append(
            {
                "record_kind": "prediction",
                "ticker": ticker,
                "fiscal_quarter": quarter,
                "point_inr_cr": "1000.00",
                "model_version": model,
                "lock_kind": kind,
                "locked_at": _ts(locked_at),
                "earliest_plausible_reveal": EPR[ticker],
                "rules_seq": rules_seq,
                "rules_hash": self.hashes[0] if rules_hash is None else rules_hash,
            }
        )

    def gap(self, ticker: str = "DMART", reason: str = "tied_available_at") -> int:
        return self._append(
            {
                "record_kind": "gap",
                "ticker": ticker,
                "fiscal_quarter": "Q3FY27",
                "reason_code": reason,
            }
        )

    def rules(self) -> int:
        return self._append({"record_kind": "rules", "rules_id": "synthetic-amendment"})

    def lines(self) -> list[bytes]:
        return [canonicalize(p).encode("ascii") for p in self.payloads]

    def write(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "ledger.jsonl"
        path.write_bytes(b"".join(line + b"\n" for line in self.lines()))
        return path

    def loaded(self, tmp_path: Path) -> tuple[LedgerRecord, ...]:
        return load_ledger(self.write(tmp_path / "chain"))


def _one(
    chain: Chain,
    tmp_path: Path,
    ticker: str = "DMART",
    reveal_at: dict[str, datetime | None] | None = None,
) -> OfficialCall:
    return derive(chain.loaded(tmp_path), [ticker], QUARTER, reveal_at)[0]


def test_last_valid_lock_is_official(tmp_path: Path) -> None:
    chain = Chain()
    first = chain.prediction(locked_at=T0)
    second = chain.prediction(locked_at=T0 + timedelta(days=7))
    third = chain.prediction(locked_at=T0 + timedelta(days=14), kind="final")
    call = _one(chain, tmp_path)
    assert call.official is not None and call.official.seq == third
    assert call.official.payload["lock_kind"] == "final"
    assert first != third and second != third
    assert call.notes == ()


def test_later_gap_never_voids_an_earlier_valid_prediction(tmp_path: Path) -> None:
    chain = Chain()
    good = chain.prediction()
    gap = chain.gap(reason="missing_seed_quarter")
    call = _one(chain, tmp_path)
    assert call.official is not None and call.official.seq == good
    assert any(f"gap seq={gap}" in n and "missing_seed_quarter" in n for n in call.notes)


def test_lock_at_or_after_known_reveal_at_is_void(tmp_path: Path) -> None:
    chain = Chain()
    early = chain.prediction(locked_at=T0)
    late = chain.prediction(locked_at=T0 + timedelta(days=10))
    call = _one(chain, tmp_path, reveal_at={"DMART": T0 + timedelta(days=5)})
    assert call.official is not None and call.official.seq == early
    assert any(n.startswith(f"VOID seq={late}") for n in call.notes)
    # With reveal_at unknown only the earliest plausible reveal applies: the late lock stands.
    unknown = _one(chain, tmp_path, reveal_at={"DMART": None})
    assert unknown.official is not None and unknown.official.seq == late
    # A lock at exactly reveal_at is VOID too (strict before).
    exact = _one(chain, tmp_path, reveal_at={"DMART": T0})
    assert exact.official is None
    assert any(n.startswith(f"VOID seq={early}") for n in exact.notes)


def test_lock_exactly_at_earliest_plausible_reveal_is_not_valid(tmp_path: Path) -> None:
    chain = Chain()
    epr = datetime(2026, 12, 31, 18, 30, 0, tzinfo=UTC)
    before = chain.prediction(locked_at=epr - timedelta(seconds=1))
    at_epr = chain.prediction(locked_at=epr)
    call = _one(chain, tmp_path)
    assert call.official is not None and call.official.seq == before
    assert any(f"invalid seq={at_epr}" in n for n in call.notes)


def test_rules_binding_is_checked(tmp_path: Path) -> None:
    chain = Chain()
    good = chain.prediction()
    wrong_hash = chain.prediction(rules_hash="f" * 64)
    names_a_prediction = chain.prediction(rules_seq=str(good), rules_hash=chain.hashes[good])
    names_nothing = chain.prediction(rules_seq="99")
    not_a_number = chain.prediction(rules_seq="zero")
    call = _one(chain, tmp_path)
    assert call.official is not None and call.official.seq == good
    for seq in (wrong_hash, names_a_prediction, names_nothing, not_a_number):
        assert any(f"invalid seq={seq}" in n for n in call.notes)


def test_rules_record_must_precede_the_prediction() -> None:
    # A forward binding cannot exist in a real hash chain (the hash of a later record depends
    # on this one), so derive is fed hand-made records to prove it refuses one anyway.
    forward_hash = "b" * 64
    rules = {"record_kind": "rules"}
    prediction = {
        "record_kind": "prediction",
        "ticker": "DMART",
        "fiscal_quarter": "Q3FY27",
        "model_version": "baseline-sqly@1.0.0",
        "locked_at": _ts(T0),
        "earliest_plausible_reveal": EPR["DMART"],
        "rules_seq": "2",
        "rules_hash": forward_hash,
    }
    records = (
        LedgerRecord(0, "a" * 64, rules),
        LedgerRecord(1, "c" * 64, prediction),
        LedgerRecord(2, forward_hash, rules),
    )
    call = derive(records, ["DMART"], QUARTER)[0]
    assert call.official is None
    assert any("invalid seq=1" in n and "rules_binding" in n for n in call.notes)


def test_amended_rules_binding_is_honoured(tmp_path: Path) -> None:
    chain = Chain()
    amendment = chain.rules()
    seq = chain.prediction(rules_seq=str(amendment), rules_hash=chain.hashes[amendment])
    call = _one(chain, tmp_path)
    assert call.official is not None and call.official.seq == seq


def test_no_valid_lock_reads_no_official_call(tmp_path: Path) -> None:
    chain = Chain()
    chain.prediction(rules_hash="e" * 64)
    chain.gap()
    call = _one(chain, tmp_path)
    assert call.official is None
    assert any(
        "no valid lock: 1 prediction record(s) examined, 1 not valid, 1 gap" in n
        for n in call.notes
    )
    nothing = _one(chain, tmp_path, ticker="TITAN")
    assert nothing.official is None
    assert any("no valid lock: 0 prediction record(s)" in n for n in nothing.notes)


def test_other_quarter_and_other_company_records_are_ignored(tmp_path: Path) -> None:
    chain = Chain()
    chain.prediction(quarter="Q2FY27")
    chain.prediction(ticker="TITAN")
    assert _one(chain, tmp_path).official is None


def test_headline_ignores_model_version_and_per_model_is_exposed(tmp_path: Path) -> None:
    chain = Chain()
    base_a = chain.prediction(model="baseline-sqly@1.0.0", locked_at=T0)
    ridge = chain.prediction(model="ridge@0.1.0", locked_at=T0 + timedelta(days=1))
    base_b = chain.prediction(model="baseline-sqly@1.0.0", locked_at=T0 + timedelta(days=2))
    call = _one(chain, tmp_path)
    assert call.official is not None and call.official.seq == base_b
    assert {m: r.seq for m, r in call.per_model.items()} == {
        "baseline-sqly@1.0.0": base_b,
        "ridge@0.1.0": ridge,
    }
    assert base_a not in {r.seq for r in call.per_model.values()}
    # The ridge lock is later than every other model's lock: the headline follows the overall
    # last valid lock, whichever model made it (PREREGISTRATION section 8).
    last = chain.prediction(model="ridge@0.1.0", locked_at=T0 + timedelta(days=3))
    assert _one(chain, tmp_path).official.seq == last  # type: ignore[union-attr]


def test_derive_is_pure_and_repeatable(tmp_path: Path) -> None:
    chain = Chain()
    chain.prediction()
    chain.gap()
    chain.prediction(locked_at=T0 + timedelta(days=7))
    records = chain.loaded(tmp_path)
    snapshot = [(r.seq, r.hash, dict(r.payload)) for r in records]
    reveal: dict[str, datetime | None] = {"DMART": None}
    first = derive(records, ["DMART", "TITAN"], QUARTER, reveal)
    second = derive(records, ["DMART", "TITAN"], QUARTER, reveal)
    assert first == second
    assert snapshot == [(r.seq, r.hash, dict(r.payload)) for r in records]
    assert reveal == {"DMART": None}
    with pytest.raises(TypeError):
        records[0].payload["seq"] = "9"  # type: ignore[index]


def _dir_state(directory: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(directory)): p.read_bytes() for p in directory.rglob("*") if p.is_file()
    }


def test_cli_writes_nothing(runner: CliRunner, tmp_path: Path) -> None:
    chain = Chain()
    chain.prediction()
    chain.write(tmp_path / "ledger")
    before = _dir_state(tmp_path / "ledger")
    work_before = sorted(str(p) for p in Path.cwd().rglob("*"))
    result = runner.invoke(
        app, ["official", "--quarter", "Q3FY27", "--ledger-dir", str(tmp_path / "ledger")]
    )
    assert result.exit_code == 0, result.output
    assert _dir_state(tmp_path / "ledger") == before
    assert sorted(str(p) for p in Path.cwd().rglob("*")) == work_before
    assert " OFFICIAL seq=1 " in result.output


def test_no_official_column_anywhere_in_the_schema() -> None:
    for table in metadata.tables.values():
        for column in table.columns:
            assert "official" not in column.name.lower(), f"{table.name}.{column.name}"
    assert "official" not in {c.name for c in predictions.columns}


def _tamper_cases(chain: Chain) -> dict[str, bytes]:
    lines = chain.lines()
    original = b"".join(line + b"\n" for line in lines)
    return {
        "changed-byte": original.replace(b"1000.00", b"1000.01", 1),
        "missing-line": b"".join(line + b"\n" for i, line in enumerate(lines) if i != 1),
        "swapped-pair": b"".join(
            line + b"\n" for line in [lines[0], lines[2], lines[1], *lines[3:]]
        ),
        "no-trailing-newline": original[:-1],
        "crlf": original.replace(b"\n", b"\r\n"),
        "empty": b"",
    }


@pytest.mark.parametrize(
    "case",
    ["changed-byte", "missing-line", "swapped-pair", "no-trailing-newline", "crlf", "empty"],
)
def test_forged_ledger_is_refused(runner: CliRunner, tmp_path: Path, case: str) -> None:
    chain = Chain()
    chain.prediction("DMART")
    chain.prediction("TITAN")
    chain.prediction("DMART", locked_at=T0 + timedelta(days=7))
    directory = tmp_path / "forged"
    directory.mkdir()
    (directory / "ledger.jsonl").write_bytes(_tamper_cases(chain)[case])
    result = runner.invoke(app, ["official", "--quarter", "Q3FY27", "--ledger-dir", str(directory)])
    assert result.exit_code == 1, result.output
    assert " OFFICIAL seq=" not in result.output
    with pytest.raises(OfficialError):
        load_ledger(directory / "ledger.jsonl")


def test_refusal_names_a_seq_and_no_payload_content(tmp_path: Path) -> None:
    chain = Chain()
    chain.prediction()
    chain.prediction()
    path = chain.write(tmp_path / "edited")
    path.write_bytes(path.read_bytes().replace(b"1000.00", b"1000.01", 1))
    with pytest.raises(OfficialError) as info:
        load_ledger(path)
    message = str(info.value)
    assert "seq" in message
    assert "1000" not in message and "DMART" not in message
