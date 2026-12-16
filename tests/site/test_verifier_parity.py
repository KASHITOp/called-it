"""The in-browser verifier (site/static/verify.js) prints exactly what scripts/verify_ledger.py prints.

Both are run on the real ledger and on tampered copies; the real one must PASS, every tampered one
must FAIL, and the two transcripts must be identical line for line. Node is required: without it
the test skips locally, and with CALLEDIT_REQUIRE_NODE=1 (site.yml) a missing node is an error.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.ledger_fixtures import FROZEN_SEQ6
from tests.site.support import REPO_ROOT

RUNNER = REPO_ROOT / "site" / "tests" / "run_verify.mjs"


def _node() -> str:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CALLEDIT_REQUIRE_NODE") == "1":
            pytest.fail(
                "CALLEDIT_REQUIRE_NODE=1 but node is not on PATH: refusing to skip", pytrace=False
            )
        pytest.skip("node is not installed")
    return node


def _python_verifier():
    spec = importlib.util.spec_from_file_location(
        "verify_ledger_for_parity", REPO_ROOT / "scripts" / "verify_ledger.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _copy(dest: Path, ledger: Path = FROZEN_SEQ6) -> Path:
    shutil.copytree(ledger, dest / "ledger")
    shutil.copyfile(REPO_ROOT / "PREREGISTRATION.md", dest / "PREREGISTRATION.md")
    (dest / "config").mkdir()
    shutil.copyfile(REPO_ROOT / "config" / "universe.toml", dest / "config" / "universe.toml")
    return dest


def _lines(root: Path) -> list[bytes]:
    return (root / "ledger" / "ledger.jsonl").read_bytes().split(b"\n")[:-1]


def _write(root: Path, lines: list[bytes], end: bytes = b"\n") -> None:
    (root / "ledger" / "ledger.jsonl").write_bytes(b"\n".join(lines) + end)


def bump_digit(root: Path) -> None:
    lines = _lines(root)
    lines[1] = lines[1].replace(b'"point_inr_cr":"2', b'"point_inr_cr":"3', 1)
    _write(root, lines)


def zero_prev_hash(root: Path) -> None:
    lines = _lines(root)
    i = lines[2].index(b'"prev_hash":"') + len(b'"prev_hash":"')
    lines[2] = lines[2][:i] + b"0" * 64 + lines[2][i + 64 :]
    _write(root, lines)


def delete_middle_line(root: Path) -> None:
    lines = _lines(root)
    del lines[1]
    _write(root, lines)


def swap_lines(root: Path) -> None:
    lines = _lines(root)
    lines[1], lines[2] = lines[2], lines[1]
    _write(root, lines)


def crlf(root: Path) -> None:
    _write(root, _lines(root), b"\r\n")


def no_final_newline(root: Path) -> None:
    _write(root, _lines(root), b"")


def spaced_json(root: Path) -> None:
    lines = _lines(root)
    lines[0] = lines[0].replace(b'","', b'", "', 1)
    _write(root, lines)


def number_value(root: Path) -> None:
    lines = _lines(root)
    lines[3] = lines[3].replace(b'"growth":"0.388814"', b'"growth":0.388814', 1)
    _write(root, lines)


def non_ascii(root: Path) -> None:
    lines = _lines(root)
    lines[2] = (
        lines[2]
        .replace(b"Eternal", b"\xc3\x89ternal", 1)
        .replace(b"low confidence", b"l\xc3\xb6w confidence", 1)
    )
    _write(root, lines)


def truncate_head(root: Path) -> None:
    _write(root, _lines(root)[:-1])


def empty_file(root: Path) -> None:
    (root / "ledger" / "ledger.jsonl").write_bytes(b"")


def edit_snapshot(root: Path) -> None:
    p = root / "ledger" / "snapshots" / "1.json"
    p.write_bytes(p.read_bytes().replace(b"15972.55", b"15972.56", 1))


def stray_files(root: Path) -> None:
    (root / "ledger" / "snapshots" / "0.json").write_bytes(b"{}")
    (root / "ledger" / "proofs" / "notes.txt").write_bytes(b"hello")


def corrupt_proof(root: Path) -> None:
    p = root / "ledger" / "proofs" / "3.ots"
    data = bytearray(p.read_bytes())
    data[40] ^= 0xFF
    p.write_bytes(bytes(data))


def edit_preregistration(root: Path) -> None:
    p = root / "PREREGISTRATION.md"
    p.write_bytes(p.read_bytes().replace(b"3%", b"5%", 1))


TAMPERS: dict[str, Callable[[Path], None]] = {
    f.__name__: f
    for f in (
        bump_digit,
        zero_prev_hash,
        delete_middle_line,
        swap_lines,
        crlf,
        no_final_newline,
        spaced_json,
        number_value,
        non_ascii,
        truncate_head,
        empty_file,
        edit_snapshot,
        stray_files,
        corrupt_proof,
        edit_preregistration,
    )
}


def _run_both(root: Path) -> tuple[list[str], list[str], int]:
    node = _node()
    ledger = root / "ledger"
    args = [
        str(ledger / "ledger.jsonl"),
        str(ledger / "snapshots"),
        str(ledger / "proofs"),
        str(root / "PREREGISTRATION.md"),
        str(root / "config" / "universe.toml"),
    ]
    js = subprocess.run(
        [node, str(RUNNER), *args], capture_output=True, text=True, timeout=60, check=False
    )
    assert js.stderr == "", js.stderr
    report = _python_verifier().check_paths(*args[:3], (args[3], args[4]))
    return js.stdout.splitlines(), report.lines(), js.returncode


def test_the_frozen_seq6_ledger_passes_in_both_verifiers(tmp_path: Path) -> None:
    js, py, code = _run_both(_copy(tmp_path))
    assert py[-1].startswith("result: PASS")
    assert js == py
    assert code == 0


@pytest.mark.parametrize("tamper", sorted(TAMPERS))
def test_a_tampered_copy_fails_identically_in_both_verifiers(tmp_path: Path, tamper: str) -> None:
    root = _copy(tmp_path)
    TAMPERS[tamper](root)
    js, py, code = _run_both(root)
    assert py[-1].startswith("result: FAIL"), (tamper, py)
    assert js == py, tamper
    assert code == 1
