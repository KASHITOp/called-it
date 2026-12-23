"""``scripts/proof_status.py``: explorer-check exit code and commit time per proof, offline.

Everything is SYNTHETIC: the ledger lines are made-up JSON, the ``.ots`` files are arbitrary
bytes and the explorer check is replaced by a stub script that exits with a chosen code, so no
test touches the network or a real proof.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "proof_status.py"
spec = importlib.util.spec_from_file_location("proof_status", SCRIPT)
assert spec is not None and spec.loader is not None
proof_status = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proof_status)

COMMIT_AT = datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC)

STUB = """\
import json
import pathlib
import sys
import time

here = pathlib.Path(__file__).parent
args = sys.argv[1:]
proof = pathlib.Path(args[0]).name
digest = args[args.index("--digest") + 1]
before = args[args.index("--before") + 1]
with (here / "calls.jsonl").open("a", encoding="utf-8") as log:
    log.write(json.dumps({"proof": proof, "digest": digest, "before": before}) + "\\n")
plan = json.loads((here / "plan.json").read_text(encoding="utf-8"))
step = plan.get(proof, 0)
if step == "sleep":
    time.sleep(30)
print("PASS https://example.invalid/explorer-output-that-must-not-be-echoed")
sys.exit(step)
"""


def line(seq: int, kind: str = "prediction", epr: str | None = None) -> bytes:
    payload = {"seq": str(seq), "record_kind": kind}
    if epr is not None:
        payload["earliest_plausible_reveal"] = epr
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")


def make_ledger(root: Path, lines: list[bytes], proofs: dict[int, bytes | None]) -> Path:
    ledger = root / "ledger"
    (ledger / "proofs").mkdir(parents=True)
    (ledger / "ledger.jsonl").write_bytes(b"\n".join(lines) + b"\n")
    for seq, data in proofs.items():
        (ledger / "proofs" / f"{seq}.ots").write_bytes(data or b"synthetic proof bytes")
    return ledger


def make_stub(root: Path, plan: dict[str, int | str]) -> Path:
    directory = root / "stub"
    directory.mkdir()
    (directory / "plan.json").write_text(json.dumps(plan))
    script = directory / "explorer_stub.py"
    script.write_text(STUB)
    return script


def calls(stub: Path) -> list[dict[str, str]]:
    log = stub.parent / "calls.jsonl"
    if not log.exists():
        return []
    return [json.loads(row) for row in log.read_text(encoding="utf-8").splitlines()]


def git(repo: Path, *args: str) -> None:
    stamp = COMMIT_AT.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-C",
            str(repo),
            *args,
        ],
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp},
    )


@pytest.fixture
def lines() -> list[bytes]:
    return [
        line(0, "rules"),
        line(1, epr="2026-12-31T18:30:00Z"),  # DMART, the earliest bound
        line(2, epr="2027-01-06T18:30:00Z"),
        line(3, epr="2027-01-01T18:30:00Z"),
    ]


def run_main(ledger: Path, out: Path, stub: Path, repo: Path) -> int:
    return proof_status.main(
        [
            "--ledger-dir",
            str(ledger),
            "--out",
            str(out),
            "--repo-dir",
            str(repo),
            "--explorer-check",
            str(stub),
        ]
    )


def test_writes_each_proofs_exit_code_and_its_git_commit_time(
    tmp_path: Path, lines: list[bytes]
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    ledger = make_ledger(repo, lines, {0: None, 3: None})
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    git(repo, "add", "ledger/proofs/0.ots")
    git(repo, "commit", "-q", "-m", "stamp 0")  # proof 3 stays untracked
    stub = make_stub(tmp_path, {"0.ots": 0, "3.ots": 2})
    out = tmp_path / "build" / "proof-status.json"

    assert run_main(ledger, out, stub, repo) == 0  # a pending proof never fails the script
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data == {
        "proofs": {
            "0": {"committed_at": int(COMMIT_AT.timestamp()), "exit": 0},
            "3": {"committed_at": None, "exit": 2},
        }
    }
    assert out.read_text(encoding="utf-8").index('"0"') < out.read_text(encoding="utf-8").index(
        '"3"'
    )


def bounds(root: Path, lines: list[bytes], proofs: list[int]) -> dict[int, str]:
    """``{seq: --before}`` as the explorer check really receives it."""
    ledger = make_ledger(root, lines, dict.fromkeys(proofs))
    stub = make_stub(root, {})
    assert run_main(ledger, root / "o.json", stub, root) == 0
    return {int(c["proof"].removesuffix(".ots")): c["before"] for c in calls(stub)}


def test_the_before_bound_is_the_earliest_reveal_among_the_predictions_a_proof_newly_covers(
    tmp_path: Path, lines: list[bytes]
) -> None:
    more = [*lines, line(4, epr="2027-01-06T18:30:00Z"), line(5, "gap")]
    assert bounds(tmp_path, more, [0, 3, 4, 5]) == {
        0: "2026-12-31T18:30:00Z",  # rules: covers no prediction, so the ledger-wide minimum
        3: "2026-12-31T18:30:00Z",  # newly covers 1 to 3: the earliest of them, not its own
        4: "2027-01-06T18:30:00Z",  # newly covers 4 only: 1 to 3 are proven by 3.ots
        5: "2026-12-31T18:30:00Z",  # a gap is not a prediction: the ledger-wide minimum again
    }


def test_a_missing_earlier_proof_never_loosens_the_bound(
    tmp_path: Path, lines: list[bytes]
) -> None:
    # Without 3.ots, 4.ots is the first proof of records 1 to 3 and must predate their reveals too.
    more = [*lines, line(4, epr="2027-01-06T18:30:00Z")]
    assert bounds(tmp_path, more, [0, 4])[4] == "2026-12-31T18:30:00Z"


# The Q3FY27 ledger as scheduled, seq 0 to 19: one entry per proof, the records it newly covers.
LIMITS = {
    "DMART": "2026-12-31T18:30:00Z",
    "TITAN": "2027-01-01T18:30:00Z",
    "ETERNAL": "2027-01-06T18:30:00Z",
}
WEEK = ["DMART", "ETERNAL", "TITAN"]
RUNS = [
    *(WEEK, WEEK, WEEK),  # seq 1 to 9, on the ledger today
    *(["DMART"], ["TITAN"], ["DMART"], ["TITAN"]),  # seq 10 to 13, the final locks
    WEEK,  # seq 14 to 16, weekly 29 Dec
    *(["ETERNAL"], ["ETERNAL"], ["ETERNAL"]),  # seq 17 to 19, all after 31 Dec 18:30 UTC
]


@pytest.fixture(scope="module")
def season(tmp_path_factory: pytest.TempPathFactory) -> tuple[list[str], dict[int, str]]:
    """The company of each seq (index 0 is the rules record) and the bound of each proof."""
    tickers = [""] + [ticker for run in RUNS for ticker in run]
    proofs = [0]
    for run in RUNS:
        proofs.append(proofs[-1] + len(run))
    ledger = [line(0, "rules")] + [
        line(seq, epr=LIMITS[ticker]) for seq, ticker in enumerate(tickers) if seq
    ]
    return tickers, bounds(tmp_path_factory.mktemp("season"), ledger, proofs)


def test_eternals_locks_after_31_dec_are_bound_by_eternals_own_limit(
    season: tuple[list[str], dict[int, str]],
) -> None:
    tickers, bound = season
    assert len(tickers) == 20
    for seq in (17, 18, 19):
        assert tickers[seq] == "ETERNAL"
        assert bound[seq] == "2027-01-06T18:30:00Z"


@pytest.mark.parametrize("seq", range(17))
def test_every_earlier_record_is_proven_before_its_own_companys_limit(
    season: tuple[list[str], dict[int, str]], seq: int
) -> None:
    tickers, bound = season
    first_proof = min(p for p in bound if p >= seq)  # the proof that newly covers this record
    limit = LIMITS[tickers[seq]] if seq else min(LIMITS.values())
    assert bound[first_proof] <= limit


def test_with_no_prediction_at_all_the_exit_is_not_checked_and_no_bound_is_invented(
    tmp_path: Path,
) -> None:
    ledger = make_ledger(tmp_path, [line(0, "rules")], {0: None})
    stub = make_stub(tmp_path, {})
    out = tmp_path / "o.json"
    assert run_main(ledger, out, stub, tmp_path) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["proofs"]["0"]["exit"] is None
    assert calls(stub) == []


@pytest.mark.parametrize(
    ("stub_exit", "recorded"), [(0, 0), (1, 1), (2, 2), (3, 1), (7, 1), (255, 1)]
)
def test_an_unexpected_explorer_exit_is_recorded_as_failed_never_as_pending(
    tmp_path: Path, lines: list[bytes], stub_exit: int, recorded: int
) -> None:
    ledger = make_ledger(tmp_path, lines, {3: None})
    stub = make_stub(tmp_path, {"3.ots": stub_exit})
    out = tmp_path / "o.json"
    run_main(ledger, out, stub, tmp_path)
    assert json.loads(out.read_text(encoding="utf-8"))["proofs"]["3"]["exit"] == recorded


def test_a_timeout_is_recorded_as_failed(
    tmp_path: Path, lines: list[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proof_status, "TIMEOUT_SECONDS", 1)
    ledger = make_ledger(tmp_path, lines, {3: None})
    stub = make_stub(tmp_path, {"3.ots": "sleep"})
    out = tmp_path / "o.json"
    run_main(ledger, out, stub, tmp_path)
    assert json.loads(out.read_text(encoding="utf-8"))["proofs"]["3"]["exit"] == 1


def test_the_digest_is_the_sha256_of_the_ledger_line_exactly_and_a_proof_beyond_the_ledger_fails(
    tmp_path: Path, lines: list[bytes]
) -> None:
    ledger = make_ledger(tmp_path, lines, {0: None, 2: None, 9: None})
    stub = make_stub(tmp_path, {})
    out = tmp_path / "o.json"
    run_main(ledger, out, stub, tmp_path)
    digests = {c["proof"]: c["digest"] for c in calls(stub)}
    assert digests == {
        "0.ots": hashlib.sha256(lines[0]).hexdigest(),
        "2.ots": hashlib.sha256(lines[2]).hexdigest(),
    }
    proofs = json.loads(out.read_text(encoding="utf-8"))["proofs"]
    assert proofs["9"]["exit"] == 1  # no ledger line 9: failed, and the explorer never ran for it
    assert "9.ots" not in digests


def test_the_script_is_stdlib_only_prints_no_url_and_writes_only_its_out_file(
    tmp_path: Path, lines: list[bytes], capsys: pytest.CaptureFixture[str]
) -> None:
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert imported <= set(sys.stdlib_module_names)

    ledger = make_ledger(tmp_path, lines, {0: None, 3: None})
    stub = make_stub(tmp_path, {"3.ots": 2})
    before = _tree(ledger)
    out = tmp_path / "deep" / "dir" / "o.json"
    assert run_main(ledger, out, stub, tmp_path) == 0
    assert _tree(ledger) == before  # no proof and not the ledger was touched
    printed = capsys.readouterr().out
    assert "http" not in printed.lower() and "example.invalid" not in printed
    assert out.is_file()


def test_a_missing_ledger_is_exit_2_and_writes_nothing(tmp_path: Path) -> None:
    out = tmp_path / "o.json"
    stub = make_stub(tmp_path, {})
    assert run_main(tmp_path / "ledger", out, stub, tmp_path) == 2
    assert not out.exists()


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
    }
