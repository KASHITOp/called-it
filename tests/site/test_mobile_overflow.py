"""No page may be wider than a phone: render every page in a real headless Chrome at 360px and
390px (mobile emulation) and assert the document does not scroll sideways. Code blocks and tables
scroll inside their own box; the page never does.

Needs node and Chrome. Locally the tests skip when either is missing; with
CALLEDIT_REQUIRE_BROWSER=1 (site.yml) a missing browser is an error, never a skip."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.site.support import SITE_DIR

RUNNER = SITE_DIR / "tests" / "run_overflow.mjs"
WIDTHS = "360,390"


def _run(site_dir: Path, widths: str = WIDTHS) -> subprocess.CompletedProcess[str]:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CALLEDIT_REQUIRE_BROWSER") == "1":
            pytest.fail("CALLEDIT_REQUIRE_BROWSER=1 but node is not on PATH", pytrace=False)
        pytest.skip("node not available")
    proc = subprocess.run(
        [node, str(RUNNER), str(site_dir), widths],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if proc.returncode == 2:
        if os.environ.get("CALLEDIT_REQUIRE_BROWSER") == "1":
            pytest.fail("CALLEDIT_REQUIRE_BROWSER=1 but no Chrome found", pytrace=False)
        pytest.skip("no Chrome available (set CHROME_BIN)")
    return proc


def test_no_page_overflows_at_360_and_390px(built_site: Path) -> None:
    proc = _run(built_site)
    assert proc.returncode == 0, "page wider than the viewport:\n" + proc.stdout + proc.stderr
    pages = sorted(p.name for p in built_site.glob("*.html"))
    assert pages
    for width in WIDTHS.split(","):
        for page in pages:
            assert f"ok {page} @{width}px" in proc.stdout, f"{page} was not measured at {width}px"


def test_the_overflow_check_actually_catches_a_wide_page(tmp_path: Path) -> None:
    """Negative control: a page with a wide unbroken element must fail the runner."""
    (tmp_path / "wide.html").write_text(
        '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>x</title><body><div style="width:900px;height:10px;background:#000"></div>',
        encoding="utf-8",
    )
    proc = _run(tmp_path)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "OVERFLOW wide.html @360px" in proc.stdout


def test_a_code_block_scrolls_inside_its_own_box(tmp_path: Path) -> None:
    (tmp_path / "pre.html").write_text(
        '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>x</title><style>pre{overflow-x:auto;max-width:100%}</style>"
        "<body><pre>" + "x" * 400 + "</pre>",
        encoding="utf-8",
    )
    proc = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
