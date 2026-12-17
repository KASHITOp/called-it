"""Guard: no test reaches into the live ``ledger/`` except through ``live_ledger_dir()``.

A test that names the live directory itself would pin the live head and break on the next lock.
The few files that may name it, and why, are listed here; any other must use a frozen fixture or
``live_ledger_dir()`` (tests/ledger_fixtures.py).
"""

from __future__ import annotations

import re

from tests.conftest import REPO_ROOT

ALLOWED = {
    "tests/ledger_fixtures.py": "defines live_ledger_dir()",
    "tests/ledger/test_future_lock_regression.py": "copies it to a temp dir, never reads records",
    "tests/ledger/test_weekly_rehearsal.py": "hashes it only, to prove the test never writes it",
    "tests/ledger/test_skeleton_e2e.py": "checks the CLI refuses to write into it",
}
LIVE_PATH = re.compile(r"""REPO_ROOT\s*/\s*["']ledger["']""")


def test_only_the_allowed_files_name_the_live_ledger_directory() -> None:
    offenders = []
    for path in sorted((REPO_ROOT / "tests").rglob("*.py")):
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel in ALLOWED or rel == "tests/meta/test_no_live_ledger_reads.py":
            continue
        if LIVE_PATH.search(path.read_text(encoding="utf-8")):
            offenders.append(rel)
    assert offenders == [], (
        f"{offenders} name the live ledger/: use a frozen fixture or live_ledger_dir() with the "
        "live_ledger marker (tests/ledger_fixtures.py)"
    )


def test_the_scan_catches_a_planted_read() -> None:
    assert LIVE_PATH.search('raw = (REPO_ROOT / "ledger" / "ledger.jsonl").read_bytes()')
    assert not LIVE_PATH.search('raw = (FROZEN_SEQ6 / "ledger.jsonl").read_bytes()')
