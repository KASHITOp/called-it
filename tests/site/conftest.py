from __future__ import annotations

from pathlib import Path

import pytest

from tests.site.support import copy_root, load_build


@pytest.fixture(scope="session")
def built_site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One build from the FROZEN seq 0-6 ledger (plus the real rules files and data), shared by
    the read-only tests. The live ledger is built and checked in test_live_site.py."""
    base = tmp_path_factory.mktemp("site")
    root = copy_root(base / "root")
    out = base / "out"
    load_build().build(root, out)
    return out


@pytest.fixture(scope="session")
def built_root(built_site: Path) -> Path:
    """The input root built_site was built from (its ledger/ is the frozen seq 0-6 copy)."""
    return built_site.parent / "root"


@pytest.fixture(scope="session")
def pages(built_site: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(built_site.glob("*.html"))}
