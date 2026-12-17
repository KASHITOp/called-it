"""A future lock cannot break CI: rerun every live-ledger test against the live ledger plus one more.

The live ``ledger/`` is copied to a temp directory and a SYNTHETIC seq N+1 is appended (a copy of
the last prediction, chained, with its snapshot, and with no proof yet, exactly as a fresh lock
leaves it). Every test marked ``live_ledger`` is then run in a subprocess with
``CALLEDIT_LIVE_LEDGER_DIR`` pointing at the copy, and must pass. A control run on a copy with one
flipped byte must FAIL, which proves those tests really read the override.

Nothing here writes the repository's ``ledger/``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.conftest import REPO_ROOT
from tests.ledger_fixtures import LIVE_LEDGER_ENV

pytestmark = pytest.mark.slow
LIVE = REPO_ROOT / "ledger"
MIN_LIVE_TESTS = 15  # the live_ledger tests as of the seq 0-6 freeze; more is fine, fewer is not


def _canonical(record: dict[str, str]) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":")).encode("ascii")


def _append_synthetic_lock(ledger_dir: Path) -> int:
    path = ledger_dir / "ledger.jsonl"
    lines = path.read_bytes().split(b"\n")[:-1]
    template_line = next(ln for ln in reversed(lines) if b'"record_kind":"prediction"' in ln)
    template = json.loads(template_line)
    head = json.loads(lines[-1])
    seq = int(head["seq"]) + 1
    stamp = max(
        datetime.strptime(json.loads(ln)[k], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        for ln in lines
        for k in ("locked_at", "recorded_at", "attempted_at")
        if k in json.loads(ln)
    ) + timedelta(minutes=1)
    at = stamp.strftime("%Y-%m-%dT%H:%M:%SZ")
    snapshot = (ledger_dir / "snapshots" / f"{template['seq']}.json").read_bytes()
    (ledger_dir / "snapshots" / f"{seq}.json").write_bytes(snapshot)
    record = {
        **template,
        "seq": str(seq),
        "prev_hash": hashlib.sha256(lines[-1]).hexdigest(),
        "locked_at": at,
        "data_cutoff": at,
        "run_id": "99999999999",
        "feature_snapshot_sha256": hashlib.sha256(snapshot).hexdigest(),
    }
    assert record["locked_at"] < record["earliest_plausible_reveal"], "synthetic lock is too late"
    path.write_bytes(b"\n".join([*lines, _canonical(record)]) + b"\n")
    return seq


def _run_live_tests(ledger_dir: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, LIVE_LEDGER_ENV: str(ledger_dir)}
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-m", "live_ledger", "-p", "no:randomly", "tests"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=1200,
    )


def _passed(out: str) -> int:
    found = re.search(r"(\d+) passed", out)
    return int(found.group(1)) if found else 0


def test_every_live_ledger_test_passes_after_one_more_lock(tmp_path: Path) -> None:
    copy = tmp_path / "ledger"
    shutil.copytree(LIVE, copy)
    before = (LIVE / "ledger.jsonl").read_bytes()
    seq = _append_synthetic_lock(copy)

    verify = subprocess.run(
        [
            sys.executable,
            "-I",
            str(REPO_ROOT / "scripts" / "verify_ledger.py"),
            str(copy / "ledger.jsonl"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert f"head seq={seq} " in verify.stdout and verify.returncode == 0, verify.stdout

    done = _run_live_tests(copy)
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]
    assert " failed" not in done.stdout and " error" not in done.stdout
    assert _passed(done.stdout) >= MIN_LIVE_TESTS, done.stdout[-2000:]
    assert (LIVE / "ledger.jsonl").read_bytes() == before, "the live ledger/ changed"


def test_the_live_ledger_tests_really_read_the_override(tmp_path: Path) -> None:
    copy = tmp_path / "ledger"
    shutil.copytree(LIVE, copy)
    _append_synthetic_lock(copy)
    data = bytearray((copy / "ledger.jsonl").read_bytes())
    index = data.index(b"DMART", data.index(b"\n"))  # inside seq 1, which is frozen forever
    data[index + 4] ^= 0x01
    (copy / "ledger.jsonl").write_bytes(bytes(data))
    done = _run_live_tests(copy)
    assert done.returncode != 0 and " failed" in done.stdout, done.stdout[-2000:]
