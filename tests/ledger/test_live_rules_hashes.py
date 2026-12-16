"""CI guard: the two hashed files must equal the latest live rules record (D-03, T-02-11).

An unattended lock refuses when either file differs from the latest rules record, so an
innocent edit to either one would silently stop every scheduled lock. This test fails first,
on the pull request, instead of at 03:00 on a lock day.

It reads ``ledger/ledger.jsonl`` as plain JSON lines and imports nothing from ``nowcaster``,
so it cannot share a bug with the code that writes the ledger. It reads the LIVE ledger through
``live_ledger_dir()`` and asserts only an invariant (the files match the latest rules record), so a
new lock cannot break it.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from tests.conftest import REPO_ROOT
from tests.ledger_fixtures import live_ledger_dir

pytestmark = pytest.mark.live_ledger
HASHED = {
    "document_sha256": "PREREGISTRATION.md",
    "universe_sha256": "config/universe.toml",
}

EXPLANATION = (
    "Editing PREREGISTRATION.md or config/universe.toml makes every unattended lock refuse "
    "until a new, visible rules record is appended with `nowcast rules`. If you did not mean "
    "to change the rules, revert the edit. New collector configuration belongs in "
    "config/sources.toml and documentation in docs/, which are not hashed."
)


def latest_rules_record() -> dict[str, str]:
    ledger = live_ledger_dir() / "ledger.jsonl"
    records = [json.loads(line) for line in ledger.read_bytes().decode("ascii").splitlines()]
    rules = [r for r in records if r.get("record_kind") == "rules"]
    assert rules, "the live ledger has no rules record"
    return rules[-1]


def test_the_ledger_is_read_without_importing_the_project() -> None:
    # The guard must not share code with the thing it guards.
    source = (REPO_ROOT / "tests" / "ledger" / "test_live_rules_hashes.py").read_text("utf-8")
    forbidden = ("import " + "nowcaster", "from " + "nowcaster", "calledit" + "_data")
    assert not any(word in source for word in forbidden)


def drift_messages(root: Path) -> list[str]:
    """What is wrong with the two hashed files under ``root`` (empty: they match)."""
    record = latest_rules_record()
    problems: list[str] = []
    for field, relative in HASHED.items():
        actual = hashlib.sha256((root / relative).read_bytes()).hexdigest()
        if actual != record[field]:
            problems.append(
                f"{relative} no longer hashes to the {field} of rules seq {record['seq']} "
                f"(file {actual[:12]}..., rules record {record[field][:12]}...). {EXPLANATION}"
            )
    return problems


def test_hashed_files_equal_the_latest_live_rules_record() -> None:
    assert drift_messages(REPO_ROOT) == []


def test_the_guard_fails_on_a_single_appended_byte(tmp_path: Path) -> None:
    # Copy the real files, append one byte to each in turn, and require the guard to complain.
    for edited in HASHED.values():
        for relative in HASHED.values():
            target = tmp_path / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((REPO_ROOT / relative).read_bytes())
        (tmp_path / edited).write_bytes((REPO_ROOT / edited).read_bytes() + b"\n")
        problems = drift_messages(tmp_path)
        assert len(problems) == 1 and problems[0].startswith(edited)
        assert "nowcast rules" in problems[0] and "config/sources.toml" in problems[0]


def test_gitattributes_keeps_both_files_byte_stable() -> None:
    for relative in HASHED.values():
        done = subprocess.run(
            ["git", "check-attr", "text", "--", relative],
            cwd=REPO_ROOT,
            capture_output=True,
            check=True,
            timeout=60,
        )
        assert done.stdout.decode().strip().endswith(": text: unset"), (
            f"{relative} must be marked -text in .gitattributes so its bytes are identical on "
            f"every checkout. {EXPLANATION}"
        )
