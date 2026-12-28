"""T-02-16, T-02-17, Pitfall 3: the collectors cannot be pointed at an unlisted host, cannot follow a
redirect, cannot be flooded by a response, and never date a value before it existed.

No test touches the network (respx) and no test reads the wall clock.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from urllib.parse import urlsplit

import httpx
import pytest
import respx
import sqlalchemy as sa
from calledit_data.collectors.http import CollectorError, fetch, make_client, make_policy
from calledit_data.collectors.sources import SourcesError, load_sources, parse_sources
from calledit_data.db.schema import observations
from tenacity import wait_none

from tests.conftest import REPO_ROOT
from tests.data.collector_helpers import (
    RSS_URL,
    SOURCES_PATH,
    SteppingClock,
    by_key,
    count_observations,
    lookup_bytes,
    mock_apple,
    rss_bytes,
    run,
    run_rows,
)
from tests.leakage.test_no_ambient_clock import ambient_clock_uses, imports_matching

CONFIG = load_sources(SOURCES_PATH)
COLLECTORS_SRC = REPO_ROOT / "data" / "src" / "calledit_data" / "collectors"


def policy():
    return make_policy(CONFIG.http, CONFIG.allowed_hosts, wait=wait_none())


# --- Test 1: allow-list ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://elsewhere.example/api",
        "http://rss.marketingtools.apple.com/api/v2/in/apps/top-free/100/apps.json",
        "https://user:pw@rss.marketingtools.apple.com/x",
        "https://rss.marketingtools.apple.com:8443/x",
        "https://rss.marketingtools.apple.com.evil.example/x",
        "ftp://rss.marketingtools.apple.com/x",
        "//rss.marketingtools.apple.com/x",
        "https://127.0.0.1/x",
    ],
)
def test_an_unlisted_host_or_a_non_https_url_is_refused_before_any_request(url: str) -> None:
    with respx.mock(assert_all_called=False) as router, make_client(CONFIG.http) as client:
        route = router.route().mock(return_value=httpx.Response(200, content=b"{}"))
        with pytest.raises(CollectorError) as caught:
            fetch(client, policy(), url)
    assert caught.value.code == "host_not_allowed"
    assert route.call_count == 0


def test_the_allow_list_is_exactly_the_fetched_endpoints() -> None:
    assert CONFIG.allowed_hosts == {
        "rss.marketingtools.apple.com",
        "itunes.apple.com",
        "play.google.com",
        "tutorial.gst.gov.in",  # the GST workbook base URL (Phase 3)
    }


def test_a_careers_or_terms_url_never_widens_the_allow_list() -> None:
    # The real careers entries are cut off first, then a synthetic one is appended.
    base = SOURCES_PATH.read_text(encoding="utf-8").split("\n[[careers]]")[0]
    text = base + (
        '\n[[careers]]\nticker = "TITAN"\nstatus = "unavailable"\n'
        'reason_code = "terms_unverified"\nnote = "test"\n'
        'careers_url = "https://careers.example.com/jobs"\n'
        'terms_url = "https://terms.example.com/t"\nchecked_on = 2026-11-27\n'
    )
    widened = parse_sources(text.encode())
    assert widened.allowed_hosts == CONFIG.allowed_hosts
    for entry in CONFIG.careers:  # and none of the real documentation hosts is on the list either
        for url in (entry.careers_url, entry.terms_url):
            assert url is None or urlsplit(url).hostname not in CONFIG.allowed_hosts


@pytest.mark.parametrize(
    "old, new",
    [
        ("https://itunes.apple.com/lookup", "http://itunes.apple.com/lookup"),
        ("https://itunes.apple.com/lookup", "https://127.0.0.1/lookup"),
        ("https://itunes.apple.com/lookup", "https://localhost/lookup"),
        ("https://itunes.apple.com/lookup", "https://u:p@itunes.apple.com/lookup"),
        ("https://itunes.apple.com/lookup", "https://itunes.apple.com:8443/lookup"),
        ("https://itunes.apple.com/lookup", "https://itunes.apple.com/lookup?id=1"),
        ("max_retries = 3", "max_retries = 50"),
        ("timeout_seconds = 20", "timeout_seconds = 60"),
        ('country = "in"', 'country = "in"\nextra = 1'),
        ('schema_version = "sources-1"', 'schema_version = "sources-2"'),
    ],
    ids=[
        "http",
        "ip",
        "localhost",
        "credentials",
        "port",
        "query",
        "retries",
        "timeout",
        "key",
        "ver",
    ],
)
def test_a_config_that_could_widen_the_reach_is_rejected(old: str, new: str) -> None:
    text = SOURCES_PATH.read_text(encoding="utf-8")
    assert old in text
    with pytest.raises(SourcesError) as caught:
        parse_sources(text.replace(old, new).encode())
    assert "https://" not in str(caught.value)  # fixed text, never an echoed value


def test_the_user_agent_is_descriptive() -> None:
    agent = CONFIG.http.user_agent
    assert agent.startswith("called-it-nowcaster/")
    assert "research" in agent
    assert "https://github.com/" in agent


def test_every_request_carries_the_user_agent() -> None:
    with respx.mock() as router, make_client(CONFIG.http) as client:
        route = router.get(RSS_URL).mock(return_value=httpx.Response(200, content=b"{}"))
        fetch(client, policy(), RSS_URL)
    assert route.calls.last.request.headers["user-agent"] == CONFIG.http.user_agent


# --- Test 2: redirects -------------------------------------------------------------------------


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_never_followed(migrated_db: sa.Engine, status: int) -> None:
    with respx.mock(assert_all_called=False) as router:
        routes = mock_apple(router)
        routes.chart.mock(
            return_value=httpx.Response(status, headers={"Location": "https://elsewhere.example/"})
        )
        elsewhere = router.get("https://elsewhere.example/").mock(return_value=httpx.Response(200))
        rows = by_key(run(migrated_db))
    chart = rows[("apple_rss", "*")]
    assert (chart.status, chart.rows_written, chart.error) == ("failed", 0, "redirect_refused")
    assert routes.chart.call_count == 1  # not retried
    assert elsewhere.call_count == 0
    assert not [r for r in run_rows(migrated_db) if r.source == "apple_rss" and r.rows_written]


# --- Test 3: size cap --------------------------------------------------------------------------


def test_an_oversized_body_is_cut_off_without_reading_it_all() -> None:
    chunk = b"x" * 65_536
    pulled = 0

    def endless() -> Iterator[bytes]:
        nonlocal pulled
        while True:
            pulled += 1
            yield chunk

    cap = 200_000
    with respx.mock() as router, make_client(CONFIG.http) as client:
        route = router.get(RSS_URL).mock(return_value=httpx.Response(200, content=endless()))
        with pytest.raises(CollectorError) as caught:
            fetch(client, policy(), RSS_URL, max_bytes=cap)
    assert caught.value.code == "response_too_large"
    assert route.call_count == 1  # never retried
    assert pulled <= cap // len(chunk) + 2  # stopped right after crossing the cap


def test_an_oversized_chart_is_a_failed_run_with_zero_rows(migrated_db: sa.Engine) -> None:
    big = b" " * (CONFIG.http.max_response_bytes + 1)
    with respx.mock() as router:
        mock_apple(router).chart.mock(return_value=httpx.Response(200, content=big))
        rows = by_key(run(migrated_db))
    assert rows[("apple_rss", "*")].error == "response_too_large"
    assert count_observations(migrated_db) == 6  # only the lookup rows


def test_a_body_exactly_at_the_cap_is_accepted() -> None:
    with respx.mock() as router, make_client(CONFIG.http) as client:
        router.get(RSS_URL).mock(return_value=httpx.Response(200, content=b"y" * 100))
        assert fetch(client, policy(), RSS_URL, max_bytes=100) == b"y" * 100


# --- Test 4: receipt time ----------------------------------------------------------------------


def test_available_at_is_never_before_the_response_finished(migrated_db: sa.Engine) -> None:
    clock = SteppingClock()
    finished: list = []

    def respond(content: bytes):
        def handler(_request: httpx.Request) -> httpx.Response:
            finished.append(clock())  # the instant the response "arrived", on the same clock
            return httpx.Response(200, content=content)

        return handler

    with respx.mock() as router:
        routes = mock_apple(router)
        routes.chart.mock(side_effect=respond(rss_bytes()))
        routes.lookup.mock(side_effect=respond(lookup_bytes()))
        run(migrated_db, clock=clock)
    chart_arrival, lookup_arrival = finished
    with migrated_db.connect() as conn:
        rows = list(conn.execute(sa.select(observations).order_by(observations.c.obs_id)))
    runs = run_rows(migrated_db)
    for row in rows:
        arrival = lookup_arrival if row.source_ref.startswith("https://itunes") else chart_arrival
        assert row.available_at > arrival
        assert row.ingested_at >= row.available_at
    assert all(r.finished_at >= max(o.ingested_at for o in rows) for r in runs)
    assert all(r.started_at <= chart_arrival for r in runs)
    assert max(o.available_at for o in rows) - min(o.available_at for o in rows) < timedelta(
        minutes=30
    )


def test_a_store_that_refuses_a_row_records_a_failed_run_and_nothing_else(
    migrated_db: sa.Engine,
) -> None:
    # The ingest instant lands more than 30 minutes after receipt: the store refuses (back-dating).
    clock = SteppingClock(step=timedelta(minutes=20))
    with respx.mock() as router:
        mock_apple(router)
        results = run(migrated_db, clock=clock)
    assert {r.error for r in results} == {"store_rejected"}
    assert count_observations(migrated_db) == 0
    assert len(run_rows(migrated_db)) == len(results)


# --- Test 7: static scan of the new package ----------------------------------------------------


def collector_files():
    files = sorted(COLLECTORS_SRC.glob("*.py"))
    assert {f.name for f in files} >= {
        "http.py",
        "robots.py",
        "sources.py",
        "apple.py",
        "forward.py",
    }
    return files


def test_the_collectors_read_no_clock_and_import_no_nowcaster() -> None:
    for path in collector_files():
        source = path.read_text(encoding="utf-8")
        assert ambient_clock_uses(source) == [], path.name
        assert imports_matching(source, ("nowcaster",)) == [], path.name


def test_only_the_play_wrapper_may_import_the_play_library() -> None:
    importers = [
        path.name
        for path in collector_files()
        if imports_matching(path.read_text(encoding="utf-8"), ("google_play_scraper",))
    ]
    assert importers == ["play.py"]


def test_the_forward_sources_are_one_chart_request_and_one_batched_lookup(
    migrated_db: sa.Engine,
) -> None:
    """D-14: fewer than one content request per app per day (robots files aside)."""
    with respx.mock() as router:
        routes = mock_apple(router)
        run(migrated_db)
    assert routes.chart.call_count == 1
    assert routes.lookup.call_count == 1
    assert routes.rss_robots.call_count == 1
    assert routes.itunes_robots.call_count == 1
