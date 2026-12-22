"""scripts/grade_actuals.py: the two commands the owner runs on results day."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.actuals_helpers import actual, write_actuals
from tests.ledger_fixtures import FROZEN_SEQ6, REPO_ROOT

PDF = b"%PDF-1.7 fixture"


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    shutil.copytree(FROZEN_SEQ6, tmp_path / "ledger")
    for rel in ("config/universe.toml", "data/seed/quarterly_revenue.csv"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / rel, tmp_path / rel)
    (tmp_path / "Q3FY27 results.pdf").write_bytes(PDF)
    return write_actuals(tmp_path)


def _run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    script = REPO_ROOT / "scripts" / "grade_actuals.py"
    return subprocess.run(
        [sys.executable, str(script), "--root", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _row(root: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return _run(
        root,
        *("row", "--ticker", "TITAN", "--quarter", "Q3FY27", "--page", "14"),
        *("--pdf", str(root / "Q3FY27 results.pdf"), "--url", "https://t.example.org/r.pdf"),
        *("--unit", "crore", "--filed", "2027-02-04"),
        *("--line", "Sale of products/services=34,500"),
        *("--line", "Other operating revenues=500"),
        *extra,
    )


def test_draft_verify_and_check_from_start_to_finish(root: Path) -> None:
    drafted = _row(root, "--write")
    assert drafted.returncode == 0, drafted.stderr
    assert "Q3FY26): 25416.00 crore" in drafted.stdout
    assert "Q2FY27): 20614.00 crore" in drafted.stdout
    path = root / "data" / "actuals" / "actuals.csv"
    text = path.read_text(encoding="utf-8")
    assert "TITAN,Q3FY27,35000.00," in text
    assert hashlib.sha256(PDF).hexdigest() in text
    assert text.endswith(",N,\n")

    draft = _run(root, "check")
    assert draft.returncode == 0
    assert "unverified, so not graded" in draft.stdout
    assert "CALLED IT" not in draft.stdout

    path.write_text(text.replace(",N,\n", ",Y,fixture\n"), encoding="utf-8", newline="\n")
    done = _run(root, "check")
    assert done.returncode == 0, done.stdout
    assert "TITAN Q3FY27: CALLED IT" in done.stdout
    assert "+0.85% (over)" in done.stdout
    assert "awaiting results: DMART, ETERNAL" in done.stdout


def test_without_write_the_file_is_untouched(root: Path) -> None:
    before = (root / "data" / "actuals" / "actuals.csv").read_bytes()
    assert _row(root).returncode == 0
    assert (root / "data" / "actuals" / "actuals.csv").read_bytes() == before


def test_check_fails_on_a_refused_row_and_warns_on_a_wild_one(root: Path) -> None:
    write_actuals(root, [actual("DMART", "20600.00", available_at="2026-12-10")])
    refused = _run(root, "check")
    assert refused.returncode == 1
    assert "REFUSED" in refused.stdout
    write_actuals(root, [actual("DMART", "210000.00")])
    assert "CHECK THE PAGE" in _run(root, "check").stdout


def test_a_file_that_is_not_a_pdf_is_refused(root: Path) -> None:
    (root / "Q3FY27 results.pdf").write_bytes(b"<html>Access denied</html>")
    assert _row(root, "--write").returncode == 2
