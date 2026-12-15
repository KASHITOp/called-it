from __future__ import annotations

from pathlib import Path

import pytest

from tests.site.support import REPO_ROOT, load_build


@pytest.fixture(scope="session")
def built_site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One build of the real repository, shared by the read-only tests."""
    out = tmp_path_factory.mktemp("site") / "out"
    load_build().build(REPO_ROOT, out)
    return out


@pytest.fixture(scope="session")
def pages(built_site: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(built_site.glob("*.html"))}
