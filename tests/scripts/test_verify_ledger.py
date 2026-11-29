"""The standalone ledger verifier (LEDG-11): the real ledger passes, any tampering fails.

The script under test imports nothing but the standard library. These tests may import
``nowcaster`` to BUILD chains, so the verifier is checked against an independent builder.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
from nowcaster.ledger.canonical import canonicalize, sha256_hex

from tests.conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "verify_ledger.py"
REAL_LEDGER = REPO_ROOT / "ledger" / "ledger.jsonl"

spec = importlib.util.spec_from_file_location("verify_ledger", SCRIPT)
assert spec is not None and spec.loader is not None
verifier = importlib.util.module_from_spec(spec)
sys.modules["verify_ledger"] = verifier
spec.loader.exec_module(verifier)

GENESIS = "0" * 64


def run_script(*args: str | Path) -> subprocess.CompletedProcess[str]:
    """Run the verifier as a stranger would: a fresh isolated interpreter."""
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        cwd=REPO_ROOT,
    )


def real_lines() -> list[bytes]:
    return REAL_LEDGER.read_bytes().split(b"\n")[:-1]


def line_hash(line: bytes) -> str:
    return hashlib.sha256(line).hexdigest()


def build_chain(records: list[dict[str, str]]) -> bytes:
    """Chain ``records`` (seq and prev_hash are filled in), canonical and LF-terminated."""
    lines: list[str] = []
    prev = GENESIS
    for index, record in enumerate(records):
        full = {**record, "seq": str(index), "prev_hash": prev, "scheme": "calledit-ledger-v1"}
        text = canonicalize(full)
        lines.append(text)
        prev = sha256_hex(text)
    return ("\n".join(lines) + "\n").encode("ascii")


def rules_record() -> dict[str, str]:
    return {
        "record_kind": "rules",
        "rules_id": "prereg-v1",
        "document_path": "PREREGISTRATION.md",
        "document_sha256": "1" * 64,
        "document_git_commit": "a" * 40,
        "universe_path": "config/universe.toml",
        "universe_sha256": "2" * 64,
        "recorded_at": "2026-11-28T06:00:00Z",
        "run_id": "local",
    }


def write(tmp_path: Path, data: bytes, name: str = "ledger.jsonl") -> Path:
    folder = tmp_path / "copy"
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_bytes(data)
    return path


# --- tracer: the real ledger passes, one flipped byte fails -------------------------------


def test_real_ledger_passes_as_a_subprocess() -> None:
    done = run_script(REAL_LEDGER)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = real_lines()
    head_hash = line_hash(lines[-1])
    result = [ln for ln in done.stdout.splitlines() if ln.startswith("result: PASS")]
    assert len(result) == 1, done.stdout
    assert f"head seq={len(lines) - 1}" in result[0] and head_hash in result[0]
    assert "FAIL" not in done.stdout


def test_one_flipped_byte_fails_and_names_a_seq(tmp_path: Path) -> None:
    data = bytearray(REAL_LEDGER.read_bytes())
    first_line_end = data.index(b"\n")
    index = data.index(b"DMART", first_line_end)  # inside seq 1's line
    data[index + 4] ^= 0x01  # DMART -> DMARU: still canonical, so the chain must catch it
    done = run_script(write(tmp_path, bytes(data)))
    assert done.returncode == 1, done.stdout
    fail_lines = [ln for ln in done.stdout.splitlines() if ln.startswith("FAIL")]
    assert fail_lines and any("seq " in ln for ln in fail_lines), done.stdout
    assert "result: FAIL" in done.stdout


def _respace(line: bytes) -> bytes:
    return json.dumps(json.loads(line), sort_keys=True, separators=(", ", ": ")).encode()


def _reorder(line: bytes) -> bytes:
    payload = json.loads(line)
    return json.dumps(dict(reversed(list(payload.items()))), separators=(",", ":")).encode()


def _edit(line: bytes, **changes: str) -> bytes:
    payload = json.loads(line)
    payload.update(changes)
    return canonicalize(payload).encode("ascii")


def _swap(lines: list[bytes], a: int, b: int) -> list[bytes]:
    out = list(lines)
    out[a], out[b] = out[b], out[a]
    return out


def _join(lines: list[bytes]) -> bytes:
    return b"\n".join(lines) + b"\n"


def _mutations() -> dict[str, bytes]:
    lines = real_lines()
    whole = _join(lines)
    return {
        "no-trailing-newline": whole[:-1],
        "crlf-line-endings": whole.replace(b"\n", b"\r\n"),
        "blank-line-appended": whole + b"\n",
        "respaced-line": _join([lines[0], _respace(lines[1]), *lines[2:]]),
        "reordered-keys": _join([lines[0], _reorder(lines[1]), *lines[2:]]),
        "wrong-seq-field": _join([lines[0], _edit(lines[1], seq="7"), *lines[2:]]),
        "wrong-prev-hash": _join([lines[0], _edit(lines[1], prev_hash="f" * 64), *lines[2:]]),
        "missing-middle-line": _join([lines[0], lines[1], lines[3]]),
        "swapped-lines": _join(_swap(lines, 1, 2)),
        "non-ascii-byte": whole.replace(b"DMART", "DMÄRT".encode()),
        "empty-file": b"",
    }


@pytest.mark.parametrize("name", sorted(_mutations()))
def test_each_structural_break_exits_one(tmp_path: Path, name: str) -> None:
    done = run_script(write(tmp_path, _mutations()[name]))
    assert done.returncode == 1, f"{name}: {done.stdout}"
    assert any(ln.startswith("FAIL") for ln in done.stdout.splitlines()), name


def test_genesis_must_be_a_rules_record(tmp_path: Path) -> None:
    chain = build_chain([{"record_kind": "prediction"}, rules_record()])
    done = run_script(write(tmp_path, chain))
    assert done.returncode == 1
    assert "genesis" in done.stdout


def test_a_missing_file_is_exit_two_and_names_only_the_given_name(tmp_path: Path) -> None:
    missing = tmp_path / "deep" / "private-folder" / "nope.jsonl"
    done = run_script(missing)
    assert done.returncode == 2
    combined = done.stdout + done.stderr
    assert "nope.jsonl" in combined
    assert "private-folder" not in combined and str(tmp_path) not in combined


def test_a_directory_and_missing_arguments_are_exit_two(tmp_path: Path) -> None:
    assert run_script(tmp_path).returncode == 2
    assert run_script().returncode == 2


def test_verify_returns_a_list_of_failures() -> None:
    assert verifier.verify(REAL_LEDGER) == []
    problems = verifier.verify_bytes(_mutations()["wrong-prev-hash"])
    assert isinstance(problems, list) and problems and all(isinstance(p, str) for p in problems)


def test_an_oversized_ledger_is_a_failure_not_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(verifier, "MAX_LEDGER_BYTES", 100)
    problems = verifier.verify_bytes(REAL_LEDGER.read_bytes())
    assert problems and "cap" in problems[0]


def test_failure_messages_never_echo_record_contents() -> None:
    problems = verifier.verify_bytes(_mutations()["respaced-line"])
    joined = " ".join(problems)
    assert "DMART" not in joined and "INE192R01011" not in joined
