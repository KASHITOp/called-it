"""DATA-07, D-11: three careers decisions, all unavailable, recorded daily with zero requests.

The decisions are made by people and written in ``config/sources.toml`` (2026-11-27): DMART has no
public feed, ETERNAL's terms prohibit automated access, TITAN's terms could not be verified and the
user chose to treat it as unavailable. The collector must record each as an ``unavailable`` run row
and must not touch the network at all, not even for ``robots.txt``. Nothing here reads the wall
clock or the network (an empty respx router would fail any request).
"""

from __future__ import annotations

import pytest
import respx
import sqlalchemy as sa
from calledit_data.collectors.forward import registry
from calledit_data.collectors.sources import CAREERS_REASON_CODES, SourcesError, parse_sources
from calledit_data.db.schema import observations, series

from tests.conftest import REPO_ROOT
from tests.data.collector_helpers import (
    SOURCES_PATH,
    count_observations,
    make_plan,
    run,
    run_rows,
)
from tests.leakage.test_no_ambient_clock import imports_matching

COLLECTORS = REPO_ROOT / "data" / "src" / "calledit_data" / "collectors"
CAREERS_PY = COLLECTORS / "careers.py"

DECISIONS = (
    ("DMART", "no_public_feed"),
    ("ETERNAL", "terms_prohibit"),
    ("TITAN", "terms_unverified"),
)
NETWORK_MODULES = (
    "httpx",
    "urllib",
    "urllib3",
    "socket",
    "requests",
    "http",
    "ssl",
    "aiohttp",
    "google_play_scraper",
)


def sources_text_without_careers() -> str:
    return SOURCES_PATH.read_text(encoding="utf-8").split("\n[[careers]]")[0]


def careers_entry(**overrides: str) -> str:
    fields = {
        "ticker": '"TITAN"',
        "status": '"unavailable"',
        "reason_code": '"terms_unverified"',
        "note": '"a test note"',
        "careers_url": '"https://careers.example.com/jobs"',
        "checked_on": "2026-11-27",
    }
    fields.update(overrides)
    return "\n[[careers]]\n" + "".join(f"{k} = {v}\n" for k, v in fields.items() if v is not None)


# --- Test 1: three unavailable rows, no observations -------------------------------------------


def test_the_careers_source_is_registered() -> None:
    assert "careers" in registry()


def test_a_careers_run_writes_exactly_three_unavailable_rows_and_no_observation(
    migrated_sqlite: sa.Engine,
) -> None:
    with respx.mock(assert_all_called=False):
        results = run(migrated_sqlite, only=["careers"])
    expected = [("careers", ticker, "unavailable", 0, code) for ticker, code in DECISIONS]
    assert [(r.source, r.subject, r.status, r.rows_written, r.error) for r in results] == expected
    stored_runs = [
        (r.source, r.subject, r.status, r.rows_written, r.error) for r in run_rows(migrated_sqlite)
    ]
    assert stored_runs == expected
    assert count_observations(migrated_sqlite) == 0
    with migrated_sqlite.connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(series)).scalar_one() == 0
        assert conn.execute(sa.select(sa.func.count()).select_from(observations)).scalar_one() == 0


def test_the_real_config_records_the_three_decisions() -> None:
    entries = {entry.ticker: entry for entry in make_plan().sources.careers}
    assert {t: e.reason_code for t, e in entries.items()} == dict(DECISIONS)
    for entry in entries.values():
        assert entry.status == "unavailable"
        assert entry.checked_on.isoformat() == "2026-11-27"
        assert entry.careers_url.startswith("https://")
        assert entry.note.isascii()
    assert entries["ETERNAL"].terms_url is not None
    assert entries["DMART"].reason_code in CAREERS_REASON_CODES


# --- Test 2: zero requests, no network import --------------------------------------------------


def test_a_careers_run_makes_no_request_at_all_not_even_for_robots(
    migrated_sqlite: sa.Engine,
) -> None:
    with respx.mock(assert_all_called=False) as router:  # no routes: any request would raise
        run(migrated_sqlite, only=["careers"])
        assert len(router.calls) == 0
    assert len(run_rows(migrated_sqlite)) == 3


def test_careers_py_imports_no_network_library() -> None:
    source = CAREERS_PY.read_text(encoding="utf-8")
    assert imports_matching(source, NETWORK_MODULES) == []


@pytest.mark.parametrize(
    "planted",
    [
        "import httpx\n",
        "import urllib.request\n",
        "from urllib.request import urlopen\n",
        "import socket\n",
        "import requests\n",
        "from http.client import HTTPSConnection\n",
        "import ssl\n",
        "def f():\n    import httpx\n",
    ],
)
def test_the_network_import_scan_detects_planted_violations(planted: str) -> None:
    assert imports_matching(planted, NETWORK_MODULES)


def test_the_network_import_scan_ignores_prose_and_look_alikes() -> None:
    source = (
        '"""Mentions httpx and requests in prose."""\nimport httpx_extras\nNOTE = "import socket"\n'
    )
    assert imports_matching(source, NETWORK_MODULES) == []


# --- Test 3: enabling collection is a deliberate code and config change ------------------------


@pytest.mark.parametrize("status", ["ok", "active", "enabled", "failed", "collect"])
def test_a_careers_entry_with_a_status_other_than_unavailable_is_rejected(status: str) -> None:
    text = sources_text_without_careers() + careers_entry(status=f'"{status}"')
    with pytest.raises(SourcesError):
        parse_sources(text.encode())


def test_a_careers_entry_without_a_reason_is_rejected() -> None:
    text = sources_text_without_careers() + careers_entry(reason_code=None)
    with pytest.raises(SourcesError):
        parse_sources(text.encode())


@pytest.mark.parametrize("reason", ["fine", "allowed", "robots_disallowed", "NO_PUBLIC_FEED", ""])
def test_a_careers_entry_with_an_unknown_reason_is_rejected(reason: str) -> None:
    text = sources_text_without_careers() + careers_entry(reason_code=f'"{reason}"')
    with pytest.raises(SourcesError):
        parse_sources(text.encode())


def test_a_careers_entry_with_a_non_https_page_is_rejected() -> None:
    text = sources_text_without_careers() + careers_entry(careers_url='"http://example.com/jobs"')
    with pytest.raises(SourcesError):
        parse_sources(text.encode())


def test_a_valid_synthetic_entry_parses_so_the_rejections_above_are_about_the_field() -> None:
    config = parse_sources((sources_text_without_careers() + careers_entry()).encode())
    assert [e.ticker for e in config.careers] == ["TITAN"]


# --- Test 4: no Titan parser, no job-board code -------------------------------------------------


def test_there_is_no_open_role_parser_series_or_job_board_code() -> None:
    forbidden = ("open_roles", "totalhits", "eagerloadrefinesearch", "naukri", "linkedin", "jobspy")
    offenders = sorted(
        f"{path.name}: {word}"
        for path in COLLECTORS.glob("*.py")
        for word in forbidden
        if word in path.read_text(encoding="utf-8").lower()
    )
    assert not offenders, offenders
    config = SOURCES_PATH.read_text(encoding="utf-8").lower()
    assert "open_roles" not in config


def test_the_hashed_universe_still_has_no_play_ids() -> None:
    """The Play ids live in config/sources.toml; config/universe.toml (hashed) is untouched."""
    universe = (REPO_ROOT / "config" / "universe.toml").read_text(encoding="utf-8")
    assert universe.count("play_package_ids = []") == 3
    assert "in.dmart" not in universe
