"""D-14, Pitfall 5: the robots gate honours wildcard rules and fails closed.

The robots texts are the REAL Apple files (tests/fixtures/forward/robots_texts.py). A 404 or 410
means no restrictions; anything else that is not a readable 200 means ``robots_unreadable`` and the
source is ``unavailable`` with zero content requests to that host. No test touches the network.
"""

from __future__ import annotations

import httpx
import pytest
import respx
import sqlalchemy as sa
from calledit_data.collectors.http import CollectorError, make_client, make_policy
from calledit_data.collectors.robots import RobotsGate, user_agent_token
from calledit_data.collectors.sources import load_sources
from tenacity import wait_none

from tests.data.collector_helpers import (
    ITUNES_ROBOTS_URL,
    RSS_ROBOTS_URL,
    RSS_URL,
    SOURCES_PATH,
    by_key,
    count_observations,
    mock_apple,
    run,
)
from tests.fixtures.forward.robots_texts import APPLE_RSS_ROBOTS, ITUNES_ROBOTS

CONFIG = load_sources(SOURCES_PATH)
LOOKUP_OK = "https://itunes.apple.com/lookup?id=1121933197&country=in"
LOOKUP_WITH_COUNTRY_PATH = "https://itunes.apple.com/in/lookup?id=1121933197"


def gate() -> tuple[RobotsGate, httpx.Client]:
    client = make_client(CONFIG.http)
    policy = make_policy(CONFIG.http, CONFIG.allowed_hosts, wait=wait_none())
    return RobotsGate(client, policy, CONFIG.http.user_agent), client


def test_the_user_agent_token_is_the_product_name() -> None:
    assert user_agent_token(CONFIG.http.user_agent) == "called-it-nowcaster"


# --- Test 6: protego matching with the real Apple text ----------------------------------------


def test_real_apple_rules_allow_the_documented_lookup_and_refuse_the_wildcard_form() -> None:
    robots, client = gate()
    with client, respx.mock() as router:
        router.get(ITUNES_ROBOTS_URL).mock(return_value=httpx.Response(200, text=ITUNES_ROBOTS))
        robots.check(LOOKUP_OK)  # /lookup?id=... does not match /*/lookup?
        with pytest.raises(CollectorError) as caught:
            robots.check(LOOKUP_WITH_COUNTRY_PATH)  # /in/lookup?id=... does
    assert caught.value.code == "robots_disallowed"
    assert caught.value.status == "unavailable"


def test_the_rss_host_has_no_restrictions() -> None:
    robots, client = gate()
    with client, respx.mock() as router:
        router.get(RSS_ROBOTS_URL).mock(return_value=httpx.Response(200, text=APPLE_RSS_ROBOTS))
        robots.check(RSS_URL)


@pytest.mark.parametrize("status", [404, 410])
def test_a_missing_robots_file_means_no_restrictions(status: int) -> None:
    robots, client = gate()
    with client, respx.mock() as router:
        router.get(ITUNES_ROBOTS_URL).mock(return_value=httpx.Response(status))
        robots.check(LOOKUP_WITH_COUNTRY_PATH)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(503),
        httpx.Response(403),
        httpx.Response(429),
        httpx.Response(302, headers={"Location": "https://itunes.apple.com/elsewhere"}),
        httpx.ConnectError("down"),
        httpx.ReadTimeout("slow"),
    ],
    ids=["500", "503", "403", "429", "redirect", "network", "timeout"],
)
def test_an_unreadable_robots_file_fails_closed(response: httpx.Response | Exception) -> None:
    robots, client = gate()
    with client, respx.mock() as router:
        route = router.get(ITUNES_ROBOTS_URL)
        if isinstance(response, Exception):
            route.mock(side_effect=response)
        else:
            route.mock(return_value=response)
        with pytest.raises(CollectorError) as caught:
            robots.check(LOOKUP_OK)
    assert caught.value.code == "robots_unreadable"
    assert caught.value.status == "unavailable"


def test_robots_is_fetched_once_per_host_per_run_even_when_unreadable() -> None:
    robots, client = gate()
    with client, respx.mock() as router:
        good = router.get(RSS_ROBOTS_URL).mock(
            return_value=httpx.Response(200, text=APPLE_RSS_ROBOTS)
        )
        bad = router.get(ITUNES_ROBOTS_URL).mock(return_value=httpx.Response(403))
        for _ in range(3):
            robots.check(RSS_URL)
            with pytest.raises(CollectorError):
                robots.check(LOOKUP_OK)
    assert good.call_count == 1
    assert bad.call_count == 1  # a refusal is cached too: no repeated requests


def test_the_gate_refuses_an_unlisted_host_before_any_request() -> None:
    robots, client = gate()
    with client, respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200))
        with pytest.raises(CollectorError) as caught:
            robots.check("https://elsewhere.example/lookup?id=1")
    assert caught.value.code == "host_not_allowed"
    assert route.call_count == 0


# --- the gate in front of the sources ----------------------------------------------------------


def test_an_unreadable_robots_file_makes_the_source_unavailable_with_no_content_request(
    migrated_sqlite: sa.Engine,
) -> None:
    with respx.mock(assert_all_called=False) as router:
        routes = mock_apple(router)
        routes.itunes_robots.mock(return_value=httpx.Response(403))
        results = run(migrated_sqlite)
    rows = by_key(results)
    assert routes.lookup.call_count == 0  # zero content requests to the refusing host
    for key, result in rows.items():
        if key[0] == "apple_lookup":
            assert (result.status, result.rows_written, result.error) == (
                "unavailable",
                0,
                "robots_unreadable",
            )
    assert rows[("apple_rss", "*")].status == "ok"
    assert count_observations(migrated_sqlite) == 9


def test_a_robots_disallow_makes_the_source_unavailable_with_no_content_request(
    migrated_sqlite: sa.Engine,
) -> None:
    refusing = "User-agent: *\nDisallow: /api/\n"
    with respx.mock(assert_all_called=False) as router:
        routes = mock_apple(router)
        routes.rss_robots.mock(return_value=httpx.Response(200, text=refusing))
        rows = by_key(run(migrated_sqlite))
    assert routes.chart.call_count == 0
    chart = rows[("apple_rss", "*")]
    assert (chart.status, chart.rows_written, chart.error) == (
        "unavailable",
        0,
        "robots_disallowed",
    )
    assert all(r.status == "ok" for (src, _), r in rows.items() if src == "apple_lookup")
    assert count_observations(migrated_sqlite) == 6


def test_a_robots_refusal_is_not_retried_after_a_403() -> None:
    robots, client = gate()
    with client, respx.mock() as router:
        route = router.get(ITUNES_ROBOTS_URL).mock(return_value=httpx.Response(403))
        with pytest.raises(CollectorError):
            robots.check(LOOKUP_OK)
    assert route.call_count == 1
