"""Shared setup for the collector tests: mocked Apple routes, a plan and fake clocks.

Every response comes from the recorded fixtures under ``tests/fixtures/forward`` (real responses,
trimmed) and every instant is a literal: no test touches the network or reads the wall clock.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import respx
import sqlalchemy as sa
from calledit_data.collectors.forward import ForwardPlan, RunResult, run_forward
from calledit_data.collectors.sources import load_sources
from calledit_data.db.schema import collector_runs, observations
from tenacity import wait_none

from tests.conftest import REPO_ROOT
from tests.fixtures.forward.robots_texts import APPLE_RSS_ROBOTS, ITUNES_ROBOTS

FIXTURES = REPO_ROOT / "tests" / "fixtures" / "forward"
SOURCES_PATH = REPO_ROOT / "config" / "sources.toml"

RSS_URL = "https://rss.marketingtools.apple.com/api/v2/in/apps/top-free/100/apps.json"
LOOKUP_URL = "https://itunes.apple.com/lookup"
RSS_ROBOTS_URL = "https://rss.marketingtools.apple.com/robots.txt"
ITUNES_ROBOTS_URL = "https://itunes.apple.com/robots.txt"

NOW = datetime(2026, 12, 1, 20, 30, 0, tzinfo=UTC)  # 2026-12-02 02:00 IST

APPS = (
    ("DMART", "1121933197"),
    ("ETERNAL", "434613896"),
    ("ETERNAL", "960335206"),
    ("ETERNAL", "6670536058"),
    ("TITAN", "1494086207"),
    ("TITAN", "990574630"),
)
APP_IDS = tuple(app_id for _, app_id in APPS)
# Real values in the recorded responses (2026-11-29).
RANKS = {"960335206": 6, "434613896": 15, "6670536058": 49}
RATING_COUNTS = {
    "1121933197": 58121,
    "434613896": 6246647,
    "960335206": 3965232,
    "6670536058": 289720,
    "1494086207": 49127,
    "990574630": 14175,
}


def rss_bytes() -> bytes:
    return (FIXTURES / "apple_top_free_in_RECORDED.json").read_bytes()


def lookup_bytes() -> bytes:
    return (FIXTURES / "itunes_lookup_RECORDED.json").read_bytes()


def lookup_json() -> dict[str, object]:
    return json.loads(lookup_bytes())


def make_plan() -> ForwardPlan:
    return ForwardPlan(sources=load_sources(SOURCES_PATH), apple_apps=APPS)


@dataclass
class AppleRoutes:
    rss_robots: respx.Route
    itunes_robots: respx.Route
    chart: respx.Route
    lookup: respx.Route


def mock_apple(router: respx.MockRouter) -> AppleRoutes:
    """Healthy routes for both Apple hosts: robots, the chart and the batched lookup."""
    return AppleRoutes(
        rss_robots=router.get(RSS_ROBOTS_URL).mock(
            return_value=httpx.Response(200, text=APPLE_RSS_ROBOTS)
        ),
        itunes_robots=router.get(ITUNES_ROBOTS_URL).mock(
            return_value=httpx.Response(200, text=ITUNES_ROBOTS)
        ),
        chart=router.get(RSS_URL).mock(return_value=httpx.Response(200, content=rss_bytes())),
        lookup=router.get(url__regex=r"^https://itunes\.apple\.com/lookup\?").mock(
            return_value=httpx.Response(200, content=lookup_bytes())
        ),
    )


def fixed_clock(instant: datetime = NOW):
    return lambda: instant


class SteppingClock:
    """Each call returns the previous instant plus one second; ``calls`` records every reading."""

    def __init__(self, start: datetime = NOW, step: timedelta = timedelta(seconds=1)) -> None:
        self._next = start
        self._step = step
        self.calls: list[datetime] = []

    def __call__(self) -> datetime:
        value = self._next
        self._next = value + self._step
        self.calls.append(value)
        return value


def run(
    engine: sa.Engine,
    clock=None,
    only: list[str] | None = None,
    plan: ForwardPlan | None = None,
) -> list[RunResult]:
    """run_forward with no backoff sleeping and no real network (respx must be active)."""
    return run_forward(
        engine,
        plan or make_plan(),
        clock or fixed_clock(),
        only=only,
        wait=wait_none(),
        sleep=lambda _seconds: None,
    )


def count_observations(engine: sa.Engine) -> int:
    with engine.connect() as conn:
        return conn.execute(sa.select(sa.func.count()).select_from(observations)).scalar_one()


def run_rows(engine: sa.Engine) -> list[sa.Row]:
    with engine.connect() as conn:
        return list(conn.execute(sa.select(collector_runs).order_by(collector_runs.c.run_id)))


def by_key(results: list[RunResult]) -> dict[tuple[str, str], RunResult]:
    return {(r.source, r.subject): r for r in results}
