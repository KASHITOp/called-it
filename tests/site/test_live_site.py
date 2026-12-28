"""The paper built from the LIVE ledger: forever-true invariants only (tests/ledger_fixtures.py).

Every other site test builds from a frozen fixture ledger. These build from ``live_ledger_dir()``
with the real data/actuals/ files, and
assert only what a future lock or result cannot change: the build succeeds, every number carries its
source, the front page names the real head, and both verifiers pass the live chain.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests.ledger_fixtures import FROZEN_SEQ6_HEAD, live_ledger_dir
from tests.site.support import REPO_ROOT, check_provenance, copy_root, load_build
from tests.site.test_verifier_parity import _copy, _run_both

pytestmark = pytest.mark.live_ledger


def _head_seq() -> int:
    lines = (live_ledger_dir() / "ledger.jsonl").read_bytes().split(b"\n")[:-1]
    return int(json.loads(lines[-1])["seq"])


@pytest.fixture(scope="module")
def live_pages(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    base = tmp_path_factory.mktemp("live-site")
    root = copy_root(base / "root", ledger=live_ledger_dir())
    shutil.copytree(REPO_ROOT / "data" / "actuals", root / "data" / "actuals", dirs_exist_ok=True)
    load_build().build(root, base / "out")
    return {p.name: p.read_text(encoding="utf-8") for p in (base / "out").glob("*.html")}


def test_the_live_paper_builds_and_obeys_the_provenance_rule(live_pages: dict[str, str]) -> None:
    assert "index.html" in live_pages and "ledger.html" in live_pages
    for name, html in live_pages.items():
        checker = check_provenance(html)
        assert checker.violations == [], (name, checker.violations[:3])
        assert checker.bad_attrs == [], (name, checker.bad_attrs[:3])


def test_the_live_front_page_names_the_live_head(live_pages: dict[str, str]) -> None:
    head = _head_seq()
    assert head >= FROZEN_SEQ6_HEAD
    after = live_pages["index.html"].split("Ledger head:", 1)[1][:600]
    assert f">seq {head}<" in after


def test_the_live_ledger_passes_in_both_verifiers(tmp_path: Path) -> None:
    js, py, code = _run_both(_copy(tmp_path, ledger=live_ledger_dir()))
    assert py[-1].startswith("result: PASS"), py
    assert js == py
    assert code == 0
