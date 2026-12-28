"""The history leakage tests can fail: every leaky reader turns them red (exit code exactly 1).

Runs only ``tests/leakage/test_history_pit.py`` once per deliberately leaky reader and once with
the correct reader (control, exit 0). Exit codes 2-5 (interrupted, internal error, usage error,
nothing collected) would look "non-zero" without proving anything, so they do not count.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import REPO_ROOT
from tests.leakage.leaky_readers import LEAKY_READERS

pytestmark = pytest.mark.slow

TARGET = REPO_ROOT / "tests" / "leakage" / "test_history_pit.py"
TAIL = 1800


def _run(reader: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in {"DATABASE_URL", "CALLEDIT_ENV"}}
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(TARGET),
            f"--reader={reader}",
            "-q",
            "-p",
            "no:cacheprovider",
            "--hypothesis-profile=ci",
            "-m",
            "not postgres",
        ],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=170,
        check=False,
    )


@pytest.mark.parametrize("variant", sorted(LEAKY_READERS))
def test_history_leakage_tests_fail_on_leaky_reader(variant: str, tmp_path: Path) -> None:
    result = _run(variant, tmp_path)
    assert result.returncode == 1, (
        f"--reader={variant}: expected exit 1, got {result.returncode}\n"
        f"{result.stdout[-TAIL:]}\n{result.stderr[-TAIL:]}"
    )
    assert " failed" in result.stdout.splitlines()[-1], result.stdout[-TAIL:]


def test_history_leakage_tests_pass_on_the_correct_reader(tmp_path: Path) -> None:
    result = _run("correct", tmp_path)
    assert result.returncode == 0, f"{result.stdout[-TAIL:]}\n{result.stderr[-TAIL:]}"
