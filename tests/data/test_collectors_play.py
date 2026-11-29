"""DATA-06, D-13, D-14: Play app details through the hardened path, the library used as a parser only.

Every request is mocked with respx (a small stub page); ``parse_dom`` is monkeypatched in the play
module where a test needs chosen numbers, and the real ``parse_dom`` is used for the invalid-page
case. Nothing here touches the network, sleeps, or reads the wall clock.
"""

from __future__ import annotations

import subprocess
import sys
import textwrap
from datetime import date, timedelta
from decimal import Decimal

import pytest
import respx
import sqlalchemy as sa
from calledit_data.collectors import play
from calledit_data.collectors.forward import run_forward
from calledit_data.db.schema import observations, series
from tenacity import wait_none

from tests.data.collector_helpers import (
    NOW,
    PLAY_ROBOTS_URL,
    SteppingClock,
    count_observations,
    fake_parse_dom,
    fixed_clock,
    make_plan,
    mock_play,
    run,
    run_rows,
)
from tests.data.collector_helpers import (
    PLAY_NUMBERS as NUMBERS,
)
from tests.data.collector_helpers import (
    PLAY_PACKAGES as PACKAGES,
)

IST_DATE = date(2026, 12, 2)


@pytest.fixture(autouse=True)
def _fake_parse_dom(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Replace the library parser with one that reads NUMBERS; record what it was asked to parse."""
    seen: list[tuple[str, str]] = []

    def recording(dom: str, app_id: str, url: str) -> dict[str, object]:
        seen.append((app_id, url))
        return fake_parse_dom(dom, app_id, url)

    monkeypatch.setattr(play, "parse_dom", recording)
    return seen


def stored(engine: sa.Engine) -> dict[str, list[sa.Row]]:
    query = (
        sa.select(series.c.series_key, observations)
        .select_from(observations.join(series, series.c.series_id == observations.c.series_id))
        .order_by(observations.c.obs_id)
    )
    out: dict[str, list[sa.Row]] = {}
    with engine.connect() as conn:
        for row in conn.execute(query):
            out.setdefault(row.series_key, []).append(row)
    return out


# --- Test 1: the rows, the series keys, the run rows -------------------------------------------


def test_play_stores_the_rating_count_and_score_of_each_package(
    migrated_sqlite: sa.Engine, _fake_parse_dom: list[tuple[str, str]]
) -> None:
    with respx.mock(assert_all_called=True) as router:
        routes = mock_play(router)
        robots, details = routes.robots, routes.details
        results = run(migrated_sqlite, only=["play"])
    assert (robots.call_count, details.call_count) == (1, 6)  # one request per package

    data = stored(migrated_sqlite)
    assert sorted(data) == sorted(
        [f"play.rating_count.{p}" for p in PACKAGES] + [f"play.score.{p}" for p in PACKAGES]
    )
    for package in PACKAGES:
        ratings, score = NUMBERS[package]
        (count_row,) = data[f"play.rating_count.{package}"]
        (score_row,) = data[f"play.score.{package}"]
        assert count_row.value == Decimal(ratings)
        assert score_row.value == Decimal(str(score))
        for row in (count_row, score_row):
            assert row.source_kind == "forward_collected"
            assert row.availability_basis == "collector_fetch_time"
            assert row.vintage == "first_reported"
            assert row.available_at == NOW
            assert row.ingested_at == NOW
            assert row.period_date == IST_DATE  # the IST date, not the UTC date
            assert row.source_ref.startswith("https://play.google.com/store/apps/details?id=")
            assert f"id={package}" in row.source_ref
            assert "hl=en" in row.source_ref
            assert "gl=in" in row.source_ref

    assert [(r.source, r.subject, r.status, r.rows_written, r.error) for r in results] == [
        ("play_details", package, "ok", 2, None) for package in PACKAGES
    ]
    assert [(r.source, r.subject, r.status) for r in run_rows(migrated_sqlite)] == [
        ("play_details", package, "ok") for package in PACKAGES
    ]
    # The parser is asked about exactly the page that was fetched, and nothing else.
    assert [package for package, _ in _fake_parse_dom] == list(PACKAGES)
    assert all(
        url.startswith("https://play.google.com/store/apps/details?") for _, url in _fake_parse_dom
    )


def test_play_series_are_forward_collected_and_named_per_package(
    migrated_sqlite: sa.Engine,
) -> None:
    with respx.mock() as router:
        mock_play(router)
        run(migrated_sqlite, only=["play"])
    with migrated_sqlite.connect() as conn:
        rows = list(conn.execute(sa.select(series)))
    assert {r.collection_mode for r in rows} == {"forward_collected"}
    assert {r.source for r in rows} == {"play_details"}
    assert {(r.metric, r.unit) for r in rows} == {("rating_count", "count"), ("score", "stars")}
    assert {r.entity for r in rows} == set(PACKAGES)


# --- Test 2: receipt time ---------------------------------------------------------------------


def test_receipt_time_is_read_after_each_body_and_never_after_ingest(
    migrated_sqlite: sa.Engine,
) -> None:
    clock = SteppingClock()
    with respx.mock() as router:
        mock_play(router)
        run(migrated_sqlite, clock=clock, only=["play"])
    rows = stored(migrated_sqlite)
    per_package = [rows[f"play.score.{p}"][0] for p in PACKAGES]
    available = [r.available_at for r in per_package]
    assert available == sorted(available)
    assert len(set(available)) == 6  # a fresh reading after every body, never one shared instant
    for package in PACKAGES:
        for key in (f"play.score.{package}", f"play.rating_count.{package}"):
            (row,) = rows[key]
            assert row.ingested_at >= row.available_at  # no back-dating, no future availability
            assert row.ingested_at - row.available_at < timedelta(minutes=30)
    started = {r.started_at for r in run_rows(migrated_sqlite)}
    assert max(started) <= min(available)  # the run began before any body arrived


# --- Test 3: the gap between requests ---------------------------------------------------------


def test_a_gap_separates_package_requests_and_tests_never_sleep(migrated_sqlite: sa.Engine) -> None:
    sleeps: list[float] = []
    with respx.mock() as router:
        mock_play(router)
        run_forward(
            migrated_sqlite,
            make_plan(),
            fixed_clock(),
            only=["play"],
            wait=wait_none(),
            sleep=sleeps.append,
        )
    assert sleeps == [3.0] * 5  # between six requests, from request_gap_seconds in the config


# --- Test 4: the real parser on an invalid page -----------------------------------------------


def test_the_real_parser_on_a_page_without_data_is_a_failed_parse_error_row(
    migrated_sqlite: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from google_play_scraper.features.app import parse_dom  # test-only: the real parser

    monkeypatch.setattr(play, "parse_dom", parse_dom)
    with respx.mock() as router:
        mock_play(router, body=b"<html><head></head><body>not a play page</body></html>")
        results = run(migrated_sqlite, only=["play"])
    assert {(r.status, r.rows_written, r.error) for r in results} == {("failed", 0, "parse_error")}
    assert count_observations(migrated_sqlite) == 0
    assert {r.status for r in run_rows(migrated_sqlite)} == {"failed"}
    assert len(run_rows(migrated_sqlite)) == 6  # every package still has its run row


# --- Test 5: no chart, search or review URL, one request per package ---------------------------


def test_only_details_urls_are_ever_requested(migrated_sqlite: sa.Engine) -> None:
    with respx.mock() as router:
        routes = mock_play(router)
        robots, details = routes.robots, routes.details
        run(migrated_sqlite, only=["play"])
    urls = [str(call.request.url) for call in [*robots.calls, *details.calls]]
    assert urls[0] == PLAY_ROBOTS_URL
    for url in urls[1:]:
        assert url.startswith("https://play.google.com/store/apps/details?id=")
        for forbidden in (
            "search",
            "collection",
            "topic",
            "charts",
            "reviews",
            "datasafety",
            "xhr",
        ):
            assert forbidden not in url
    assert len(urls) == 1 + len(PACKAGES)


# --- The TLS context -------------------------------------------------------------------------

TLS_PROBE = textwrap.dedent(
    """\
    import ssl

    before = ssl._create_default_https_context
    import calledit_data.collectors.play as play
    after = ssl._create_default_https_context
    unverified = ssl._create_unverified_context
    print("RESTORED" if after is before and after is not unverified else "LEAKED")
    print("PARSER" if callable(play.parse_dom) else "NO_PARSER")
    """
)


def test_importing_the_play_module_leaves_the_tls_context_as_it_was() -> None:
    result = subprocess.run(
        [sys.executable, "-I", "-c", TLS_PROBE],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["RESTORED", "PARSER"]
