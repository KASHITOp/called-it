"""DATA-04/05, D-10, D-13: ``nowcast collect --forward`` and ``nowcast runs`` end to end.

Every request is mocked with respx from the recorded Apple responses under
``tests/fixtures/forward`` (real responses, trimmed); nothing here touches the network and nothing
reads the wall clock (time_machine freezes it).
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
import respx
import sqlalchemy as sa
import time_machine
from calledit_data.db.schema import collector_runs, observations, series
from nowcaster.cli import app
from typer.testing import CliRunner, Result

from tests.conftest import REPO_ROOT

FIXTURES = REPO_ROOT / "tests" / "fixtures" / "forward"
SOURCES = REPO_ROOT / "config" / "sources.toml"
RSS_URL = "https://rss.marketingtools.apple.com/api/v2/in/apps/top-free/100/apps.json"

# 2026-12-02 02:00:00 IST: the UTC date (1 Dec) differs from the IST date (2 Dec).
NOW = datetime(2026, 12, 1, 20, 30, 0, tzinfo=UTC)
IST_DATE = date(2026, 12, 2)

# Real ranks in the recorded chart (first 50 entries of the 2026-11-29 response).
RANKS = {"960335206": 6, "434613896": 15, "6670536058": 49}  # Blinkit, Zomato, District
NOT_CHARTED = ("1121933197", "1494086207", "990574630")  # DMart Ready, Tanishq, CaratLane
ALL_APPS = (*RANKS, *NOT_CHARTED)


@pytest.fixture(autouse=True)
def _universe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(REPO_ROOT / "config" / "universe.toml"))


def rss_bytes() -> bytes:
    return (FIXTURES / "apple_top_free_in_RECORDED.json").read_bytes()


def invoke(args: list[str], at: datetime = NOW) -> Result:
    with time_machine.travel(at, tick=False):
        return CliRunner().invoke(app, args)


def collect(args: list[str] | None = None, at: datetime = NOW) -> Result:
    return invoke(["collect", "--forward", "--sources", str(SOURCES), *(args or [])], at)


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


def run_rows(engine: sa.Engine) -> list[sa.Row]:
    with engine.connect() as conn:
        return list(conn.execute(sa.select(collector_runs).order_by(collector_runs.c.run_id)))


def test_collect_forward_writes_chart_rows_and_a_run(migrated_sqlite: sa.Engine) -> None:
    with respx.mock(assert_all_called=True) as router:
        chart = router.get(RSS_URL).mock(return_value=httpx.Response(200, content=rss_bytes()))
        result = collect(["--source", "apple"])
    assert result.exit_code == 0, result.output
    assert chart.call_count == 1
    assert "apple_rss * ok rows=9 error=none" in result.output

    data = stored(migrated_sqlite)
    for app_id in ALL_APPS:
        (charted,) = data[f"apple.top_free_in.charted.{app_id}"]
        assert charted.value == Decimal(1 if app_id in RANKS else 0)
    for app_id, rank in RANKS.items():
        (ranked,) = data[f"apple.top_free_in.rank.{app_id}"]
        assert ranked.value == Decimal(rank)
    for app_id in NOT_CHARTED:
        assert f"apple.top_free_in.rank.{app_id}" not in data  # never a sentinel rank

    rows = [row for rows in data.values() for row in rows]
    assert len(rows) == 9
    for row in rows:
        assert row.source_kind == "forward_collected"
        assert row.availability_basis == "collector_fetch_time"
        assert row.vintage == "first_reported"
        assert row.available_at == NOW  # the frozen receipt instant
        assert row.ingested_at == NOW
        assert row.period_date == IST_DATE  # the IST date, not the UTC date
        assert row.source_ref == RSS_URL

    (run,) = run_rows(migrated_sqlite)
    assert (run.source, run.subject, run.status, run.rows_written, run.error) == (
        "apple_rss",
        "*",
        "ok",
        9,
        None,
    )
    assert run.period_date == IST_DATE

    listing = invoke(["runs"])
    assert listing.exit_code == 0, listing.output
    assert "apple_rss" in listing.output
    assert "ok" in listing.output
    assert "run_id" in listing.output.splitlines()[0]


def test_series_metadata_is_forward_collected(migrated_sqlite: sa.Engine) -> None:
    with respx.mock() as router:
        router.get(RSS_URL).mock(return_value=httpx.Response(200, content=rss_bytes()))
        assert collect(["--source", "apple"]).exit_code == 0
    with migrated_sqlite.connect() as conn:
        modes = set(conn.execute(sa.select(series.c.collection_mode)).scalars())
    assert modes == {"forward_collected"}


def test_a_missing_feed_item_list_is_a_failed_run_with_zero_rows(
    migrated_sqlite: sa.Engine,
) -> None:
    broken = json.dumps({"feed": {"country": "in", "results": "nope"}}).encode()
    with respx.mock() as router:
        router.get(RSS_URL).mock(return_value=httpx.Response(200, content=broken))
        result = collect(["--source", "apple"])
    assert result.exit_code == 3, result.output
    assert "apple_rss * failed rows=0 error=parse_error" in result.output
    assert stored(migrated_sqlite) == {}
    (run,) = run_rows(migrated_sqlite)
    assert (run.status, run.rows_written, run.error) == ("failed", 0, "parse_error")


def test_collect_requires_forward_and_a_known_source() -> None:
    assert invoke(["collect"]).exit_code == 2
    refused = collect(["--source", "nonesuch"])
    assert refused.exit_code == 2
    assert "known sources: apple" in refused.output


def test_help_lists_the_options() -> None:
    helped = invoke(["collect", "--help"])
    assert helped.exit_code == 0
    assert "--forward" in helped.output
    assert "--source" in helped.output
    assert invoke(["runs", "--help"]).exit_code == 0


def test_runs_without_a_log_says_so(migrated_sqlite: sa.Engine) -> None:
    result = invoke(["runs"])
    assert result.exit_code == 0
    assert "(no runs recorded)" in result.output
