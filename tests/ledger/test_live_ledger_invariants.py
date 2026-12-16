"""The LIVE ledger: forever-true invariants only. No exact head, record count or proof count.

Reads ``live_ledger_dir()`` (tests/ledger_fixtures.py), so the future-lock regression test can rerun
it against a copy of the live ledger with one more synthetic lock appended.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys

import pytest

from tests.conftest import REPO_ROOT
from tests.ledger_fixtures import FROZEN_SEQ6, FROZEN_SEQ6_HEAD, SEQ0_SHA256, live_ledger_dir

pytestmark = pytest.mark.live_ledger


def _lines() -> list[bytes]:
    return (live_ledger_dir() / "ledger.jsonl").read_bytes().split(b"\n")[:-1]


def test_the_live_chain_verifies() -> None:
    d = live_ledger_dir()
    done = subprocess.run(
        [
            sys.executable,
            "-I",
            str(REPO_ROOT / "scripts" / "verify_ledger.py"),
            str(d / "ledger.jsonl"),
            "--proofs",
            str(d / "proofs"),
            "--snapshots",
            str(d / "snapshots"),
            "--check-rules-files",
            str(REPO_ROOT / "PREREGISTRATION.md"),
            str(REPO_ROOT / "config" / "universe.toml"),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert done.returncode == 0 and "result: PASS" in done.stdout, done.stdout + done.stderr


def test_the_head_is_at_least_seq_6() -> None:
    assert int(json.loads(_lines()[-1])["seq"]) >= FROZEN_SEQ6_HEAD


def test_seq_0_to_6_are_byte_identical_to_the_frozen_copy() -> None:
    frozen = (FROZEN_SEQ6 / "ledger.jsonl").read_bytes().split(b"\n")[:-1]
    assert _lines()[: len(frozen)] == frozen
    for snap in (FROZEN_SEQ6 / "snapshots").iterdir():
        assert (live_ledger_dir() / "snapshots" / snap.name).read_bytes() == snap.read_bytes()


def test_every_proof_names_an_existing_seq() -> None:
    lines = _lines()
    for proof in (live_ledger_dir() / "proofs").iterdir():
        assert re.fullmatch(r"(0|[1-9][0-9]*)\.ots", proof.name), proof.name
        assert int(proof.stem) < len(lines), proof.name


def test_seq_0_and_its_binding_are_unchanged() -> None:
    lines = _lines()
    assert hashlib.sha256(lines[0]).hexdigest() == SEQ0_SHA256
    for line in lines[1:]:
        rec = json.loads(line)
        if rec.get("rules_seq") == "0":
            assert rec["rules_hash"] == SEQ0_SHA256, rec["seq"]
