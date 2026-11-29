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

import httpx
import pytest
import respx
import sqlalchemy as sa
from calledit_data.collectors import play
from calledit_data.collectors.forward import ForwardPlan, run_forward
from calledit_data.db.schema import observations, series
from tenacity import wait_none

from tests.data.collector_helpers import (
    APPS,
    NOW,
    PLAY_ROBOTS_URL,
    PLAY_STUB_BODY,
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


# --- Failure paths (D-13): each writes a failed or unavailable run row and zero observations ---


def _statuses(engine: sa.Engine) -> set[tuple[str, int, str | None]]:
    return {(r.status, r.rows_written, r.error) for r in run_rows(engine)}


def test_a_503_is_retried_then_recorded_as_failed(migrated_sqlite: sa.Engine) -> None:
    with respx.mock() as router:
        routes = mock_play(router, status=503)
        run(migrated_sqlite, only=["play"])
    assert routes.details.call_count == 6 * 4  # the first try and three retries, per package
    assert _statuses(migrated_sqlite) == {("failed", 0, "http_503")}
    assert count_observations(migrated_sqlite) == 0


def test_a_403_is_requested_once_per_package_and_never_retried(migrated_sqlite: sa.Engine) -> None:
    with respx.mock() as router:
        routes = mock_play(router, status=403)
        run(migrated_sqlite, only=["play"])
    assert routes.details.call_count == 6
    assert _statuses(migrated_sqlite) == {("failed", 0, "http_403")}
    assert count_observations(migrated_sqlite) == 0


def test_a_robots_disallow_makes_every_package_unavailable_with_no_page_request(
    migrated_sqlite: sa.Engine,
) -> None:
    with respx.mock(assert_all_called=False) as router:
        routes = mock_play(router)
        routes.robots.mock(
            return_value=httpx.Response(200, text="User-agent: *\nDisallow: /store/apps/details\n")
        )
        run(migrated_sqlite, only=["play"])
    assert routes.details.call_count == 0
    assert routes.robots.call_count == 1
    assert _statuses(migrated_sqlite) == {("unavailable", 0, "robots_disallowed")}
    assert count_observations(migrated_sqlite) == 0


def test_an_unreadable_robots_file_fails_closed(migrated_sqlite: sa.Engine) -> None:
    with respx.mock(assert_all_called=False) as router:
        routes = mock_play(router)
        routes.robots.mock(return_value=httpx.Response(403))
        run(migrated_sqlite, only=["play"])
    assert routes.details.call_count == 0
    assert _statuses(migrated_sqlite) == {("unavailable", 0, "robots_unreadable")}


def test_an_oversized_page_is_response_too_large(migrated_sqlite: sa.Engine) -> None:
    sources = make_plan().sources
    assert sources.play is not None
    assert sources.play.max_response_bytes == 8_000_000
    small_play = sources.play.model_copy(update={"max_response_bytes": 50})
    plan = ForwardPlan(sources=sources.model_copy(update={"play": small_play}), apple_apps=APPS)
    with respx.mock() as router:
        mock_play(router, body=b"x" * 51)
        run(migrated_sqlite, only=["play"], plan=plan)
    assert _statuses(migrated_sqlite) == {("failed", 0, "response_too_large")}
    assert count_observations(migrated_sqlite) == 0


def test_a_parser_exception_is_parse_error(
    migrated_sqlite: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(dom: str, app_id: str, url: str) -> dict[str, object]:
        raise ValueError("secret detail that must not reach the run log")

    monkeypatch.setattr(play, "parse_dom", explode)
    with respx.mock() as router:
        mock_play(router)
        run(migrated_sqlite, only=["play"])
    assert _statuses(migrated_sqlite) == {("failed", 0, "parse_error")}
    assert count_observations(migrated_sqlite) == 0


@pytest.mark.parametrize(
    "details",
    [
        {"score": 4.5},
        {"ratings": 10},
        {},
        {"score": None, "ratings": 10},
        {"score": 4.5, "ratings": None},
        {"score": 5.01, "ratings": 10},
        {"score": -0.5, "ratings": 10},
        {"score": float("nan"), "ratings": 10},
        {"score": float("inf"), "ratings": 10},
        {"score": True, "ratings": 10},
        {"score": "4.5", "ratings": 10},
        {"score": 4.5, "ratings": -1},
        {"score": 4.5, "ratings": 10.0},
        {"score": 4.5, "ratings": True},
        {"score": 4.5, "ratings": "10"},
    ],
    ids=lambda d: ",".join(f"{k}={v!r}" for k, v in d.items()) or "empty",
)
def test_implausible_numbers_are_parse_error_and_write_nothing(
    migrated_sqlite: sa.Engine, monkeypatch: pytest.MonkeyPatch, details: dict[str, object]
) -> None:
    monkeypatch.setattr(play, "parse_dom", lambda dom, app_id, url: dict(details))
    with respx.mock() as router:
        mock_play(router)
        run(migrated_sqlite, only=["play"])
    assert _statuses(migrated_sqlite) == {("failed", 0, "parse_error")}
    assert count_observations(migrated_sqlite) == 0


@pytest.mark.parametrize("score", [0, 0.0, 5, 5.0, 4.4251237])
def test_the_edges_of_the_score_range_are_accepted_exactly(
    migrated_sqlite: sa.Engine, monkeypatch: pytest.MonkeyPatch, score: float
) -> None:
    monkeypatch.setattr(play, "parse_dom", lambda dom, app_id, url: {"score": score, "ratings": 0})
    with respx.mock() as router:
        mock_play(router)
        run(migrated_sqlite, only=["play"])
    assert _statuses(migrated_sqlite) == {("ok", 2, None)}
    (row, *_) = stored(migrated_sqlite)["play.score.in.dmart"]
    # Built from the number's text, no arithmetic; the store keeps six decimal places.
    assert row.value == Decimal(str(score)).quantize(Decimal("0.000001"))


def test_a_page_that_fails_leaves_the_other_packages_untouched(
    migrated_sqlite: sa.Engine,
) -> None:
    with respx.mock() as router:
        routes = mock_play(router)
        routes.details.mock(
            side_effect=[
                httpx.Response(200, content=PLAY_STUB_BODY),
                httpx.Response(404),
                *[httpx.Response(200, content=PLAY_STUB_BODY) for _ in range(4)],
            ]
        )
        results = run(migrated_sqlite, only=["play"])
    assert [r.status for r in results] == ["ok", "failed", "ok", "ok", "ok", "ok"]
    assert results[1].error == "http_404"
    data = stored(migrated_sqlite)
    assert len(data) == 10
    assert "play.score.com.application.zomato" not in data
