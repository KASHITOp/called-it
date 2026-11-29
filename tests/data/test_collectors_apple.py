"""DATA-05, D-13, D-14: Apple rating counts, the retry policy and the failure paths that write nothing.

Responses are the recorded Apple fixtures (real, trimmed); every failure is injected with respx.
Every failure-path test asserts that the observations table gained no row for the failing source.
"""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
import respx
import sqlalchemy as sa
from calledit_data.db.schema import observations, series
from nowcaster.cli import app
from typer.testing import CliRunner

from tests.data.collector_helpers import (
    APP_IDS,
    LOOKUP_URL,
    NOW,
    RANKS,
    RATING_COUNTS,
    SteppingClock,
    by_key,
    count_observations,
    fixed_clock,
    lookup_json,
    mock_apple,
    rss_bytes,
    run,
    run_rows,
)

LOOKUP_ROUTE = r"^https://itunes\.apple\.com/lookup\?"


def keys_stored(engine: sa.Engine) -> dict[str, list[sa.Row]]:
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


def chart_rows(engine: sa.Engine) -> int:
    return sum(len(v) for k, v in keys_stored(engine).items() if k.startswith("apple.top_free"))


def lookup_rows(engine: sa.Engine) -> int:
    return sum(len(v) for k, v in keys_stored(engine).items() if k.startswith("apple.rating"))


# --- Test 1: the batched lookup ----------------------------------------------------------


def test_lookup_records_one_rating_count_per_app(migrated_sqlite: sa.Engine) -> None:
    with respx.mock(assert_all_called=True) as router:
        routes = mock_apple(router)
        results = run(migrated_sqlite)
    assert routes.lookup.call_count == 1  # one batched request, fewer than one per app (D-14)
    request = routes.lookup.calls.last.request
    assert request.url.params["country"] == "in"
    assert set(request.url.params["id"].split(",")) == set(APP_IDS)

    rows = by_key(results)
    for app_id in APP_IDS:
        assert rows[("apple_lookup", app_id)].status == "ok"
        assert rows[("apple_lookup", app_id)].rows_written == 1
    data = keys_stored(migrated_sqlite)
    for app_id, count in RATING_COUNTS.items():
        (row,) = data[f"apple.rating_count.in.{app_id}"]
        assert row.value == Decimal(count)
        assert row.source_kind == "forward_collected"
        assert row.availability_basis == "collector_fetch_time"
        assert row.available_at == NOW
        assert row.source_ref.startswith(f"{LOOKUP_URL}?id=")


def test_an_app_missing_from_the_lookup_is_a_not_found_row_and_no_observation(
    migrated_sqlite: sa.Engine,
) -> None:
    body = lookup_json()
    body["results"] = [r for r in body["results"] if r["trackId"] != 990574630]
    body["resultCount"] = len(body["results"])
    with respx.mock() as router:
        mock_apple(router).lookup.mock(return_value=httpx.Response(200, json=body))
        rows = by_key(run(migrated_sqlite))
    missing = rows[("apple_lookup", "990574630")]
    assert (missing.status, missing.rows_written, missing.error) == ("failed", 0, "not_found")
    assert "apple.rating_count.in.990574630" not in keys_stored(migrated_sqlite)
    assert rows[("apple_lookup", "1121933197")].status == "ok"


def test_a_result_without_a_rating_count_is_a_parse_error_row(migrated_sqlite: sa.Engine) -> None:
    body = lookup_json()
    del body["results"][0]["userRatingCount"]
    broken_id = str(body["results"][0]["trackId"])
    with respx.mock() as router:
        mock_apple(router).lookup.mock(return_value=httpx.Response(200, json=body))
        rows = by_key(run(migrated_sqlite))
    broken = rows[("apple_lookup", broken_id)]
    assert (broken.status, broken.rows_written, broken.error) == ("failed", 0, "parse_error")
    assert f"apple.rating_count.in.{broken_id}" not in keys_stored(migrated_sqlite)
    assert sum(1 for (src, _), r in rows.items() if src == "apple_lookup" and r.status == "ok") == 5


@pytest.mark.parametrize("bad_count", [None, -1, True, 1.5, "12"], ids=repr)
def test_only_a_non_negative_integer_rating_count_is_accepted(
    migrated_sqlite: sa.Engine, bad_count: object
) -> None:
    body = lookup_json()
    body["results"][0]["userRatingCount"] = bad_count
    broken_id = str(body["results"][0]["trackId"])
    with respx.mock() as router:
        mock_apple(router).lookup.mock(return_value=httpx.Response(200, json=body))
        rows = by_key(run(migrated_sqlite))
    assert rows[("apple_lookup", broken_id)].error == "parse_error"
    assert lookup_rows(migrated_sqlite) == 5


# --- Test 2: retry policy -----------------------------------------------------------------


def test_a_503_503_200_sequence_succeeds_on_the_third_attempt(migrated_sqlite: sa.Engine) -> None:
    with respx.mock() as router:
        routes = mock_apple(router)
        routes.chart.mock(
            side_effect=[
                httpx.Response(503),
                httpx.Response(503),
                httpx.Response(200, content=rss_bytes()),
            ]
        )
        rows = by_key(run(migrated_sqlite))
    assert routes.chart.call_count == 3
    assert rows[("apple_rss", "*")].status == "ok"
    assert chart_rows(migrated_sqlite) == 9


def test_four_consecutive_503s_end_as_failed_with_zero_chart_rows(
    migrated_sqlite: sa.Engine,
) -> None:
    with respx.mock() as router:
        routes = mock_apple(router)
        routes.chart.mock(return_value=httpx.Response(503))
        rows = by_key(run(migrated_sqlite))
    assert routes.chart.call_count == 4  # the first attempt plus max_retries (3)
    chart = rows[("apple_rss", "*")]
    assert (chart.status, chart.rows_written, chart.error) == ("failed", 0, "http_503")
    assert chart_rows(migrated_sqlite) == 0
    assert lookup_rows(migrated_sqlite) == 6  # one source never blocks another


def test_a_timeout_retries_then_ends_as_failed(migrated_sqlite: sa.Engine) -> None:
    with respx.mock() as router:
        routes = mock_apple(router)
        routes.chart.mock(side_effect=httpx.ReadTimeout("slow"))
        rows = by_key(run(migrated_sqlite))
    assert routes.chart.call_count == 4
    assert (rows[("apple_rss", "*")].status, rows[("apple_rss", "*")].error) == (
        "failed",
        "timeout",
    )
    assert chart_rows(migrated_sqlite) == 0


def test_a_connection_error_retries_then_ends_as_failed(migrated_sqlite: sa.Engine) -> None:
    with respx.mock() as router:
        routes = mock_apple(router)
        routes.chart.mock(side_effect=httpx.ConnectError("down"))
        rows = by_key(run(migrated_sqlite))
    assert routes.chart.call_count == 4
    assert rows[("apple_rss", "*")].error == "network_error"
    assert chart_rows(migrated_sqlite) == 0


# --- Test 3: 4xx is never retried ----------------------------------------------------------


@pytest.mark.parametrize("status", [403, 429, 404, 400])
def test_a_4xx_is_requested_exactly_once(migrated_sqlite: sa.Engine, status: int) -> None:
    with respx.mock() as router:
        routes = mock_apple(router)
        routes.chart.mock(return_value=httpx.Response(status))
        rows = by_key(run(migrated_sqlite))
    assert routes.chart.call_count == 1
    chart = rows[("apple_rss", "*")]
    assert (chart.status, chart.rows_written, chart.error) == ("failed", 0, f"http_{status}")
    assert chart_rows(migrated_sqlite) == 0


# --- Test 4: one source never blocks another ------------------------------------------------


def test_a_failing_chart_does_not_stop_the_lookup(migrated_sqlite: sa.Engine) -> None:
    with respx.mock() as router:
        routes = mock_apple(router)
        routes.chart.mock(return_value=httpx.Response(403))
        results = run(migrated_sqlite)
    rows = by_key(results)
    assert rows[("apple_rss", "*")].status == "failed"
    assert all(rows[("apple_lookup", a)].status == "ok" for a in APP_IDS)
    assert (chart_rows(migrated_sqlite), lookup_rows(migrated_sqlite)) == (0, 6)


def test_a_failing_lookup_writes_one_failed_row_per_configured_app(
    migrated_sqlite: sa.Engine,
) -> None:
    with respx.mock() as router:
        routes = mock_apple(router)
        routes.lookup.mock(return_value=httpx.Response(503))
        results = run(migrated_sqlite)
    rows = by_key(results)
    assert routes.lookup.call_count == 4
    for app_id in APP_IDS:
        failed = rows[("apple_lookup", app_id)]
        assert (failed.status, failed.rows_written, failed.error) == ("failed", 0, "http_503")
    assert rows[("apple_rss", "*")].status == "ok"
    assert (chart_rows(migrated_sqlite), lookup_rows(migrated_sqlite)) == (9, 0)


# --- Test 5: strict parsing of the chart -----------------------------------------------------


def _results(n: int) -> list[dict[str, str]]:
    return [{"id": str(1000 + i)} for i in range(n)]


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b"[]",
        json.dumps({"feed": []}).encode(),
        json.dumps({"feed": {"country": "in"}}).encode(),
        json.dumps({"feed": {"country": "in", "results": {}}}).encode(),
        json.dumps({"feed": {"country": "in", "results": []}}).encode(),
        json.dumps({"feed": {"country": "in", "results": _results(101)}}).encode(),
        json.dumps({"feed": {"country": "in", "results": [{"id": "12ab"}]}}).encode(),
        json.dumps({"feed": {"country": "in", "results": [{"id": 5}]}}).encode(),
        json.dumps({"feed": {"country": "in", "results": [{"id": "5"}, {"id": "5"}]}}).encode(),
        json.dumps({"feed": {"country": "in", "results": ["x"]}}).encode(),
        json.dumps({"feed": {"country": "us", "results": _results(3)}}).encode(),
    ],
    ids=[
        "not-json",
        "not-an-object",
        "feed-not-an-object",
        "no-results",
        "results-not-a-list",
        "results-empty",
        "more-than-100",
        "non-digit-id",
        "non-string-id",
        "duplicate-id",
        "item-not-an-object",
        "wrong-country",
    ],
)
def test_a_malformed_chart_is_a_parse_error_with_zero_rows(
    migrated_sqlite: sa.Engine, payload: bytes
) -> None:
    with respx.mock() as router:
        mock_apple(router).chart.mock(return_value=httpx.Response(200, content=payload))
        rows = by_key(run(migrated_sqlite))
    chart = rows[("apple_rss", "*")]
    assert (chart.status, chart.rows_written, chart.error) == ("failed", 0, "parse_error")
    assert chart_rows(migrated_sqlite) == 0


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b"[]",
        json.dumps({"results": {}}).encode(),
        json.dumps({"results": ["x"]}).encode(),
        json.dumps({"resultCount": 9, "results": []}).encode(),
    ],
    ids=["not-json", "not-an-object", "results-not-a-list", "item-not-an-object", "count-mismatch"],
)
def test_a_malformed_lookup_fails_every_app_with_parse_error(
    migrated_sqlite: sa.Engine, payload: bytes
) -> None:
    with respx.mock() as router:
        mock_apple(router).lookup.mock(return_value=httpx.Response(200, content=payload))
        rows = by_key(run(migrated_sqlite))
    for app_id in APP_IDS:
        assert rows[("apple_lookup", app_id)].error == "parse_error"
    assert lookup_rows(migrated_sqlite) == 0


# --- Test 7: a second run on the same IST day -------------------------------------------------


def test_a_second_run_on_the_same_day_adds_later_vintage_rows(migrated_sqlite: sa.Engine) -> None:
    later = NOW + timedelta(hours=1)
    with respx.mock() as router:
        mock_apple(router)
        run(migrated_sqlite, clock=fixed_clock(NOW))
        run(migrated_sqlite, clock=fixed_clock(later))
    assert count_observations(migrated_sqlite) == 2 * (9 + 6)  # no suppression, no overwrite
    data = keys_stored(migrated_sqlite)
    first, second = data[f"apple.top_free_in.rank.{next(iter(RANKS))}"]
    assert (first.available_at, second.available_at) == (NOW, later)
    assert first.period_date == second.period_date
    assert len(run_rows(migrated_sqlite)) == 2 * 7


def test_runs_lists_both_runs(migrated_sqlite: sa.Engine) -> None:
    with respx.mock() as router:
        mock_apple(router)
        run(migrated_sqlite, clock=fixed_clock(NOW))
        run(migrated_sqlite, clock=fixed_clock(NOW + timedelta(hours=1)))
    result = CliRunner().invoke(app, ["runs", "--source", "apple_rss"])
    assert result.exit_code == 0, result.output
    assert len([line for line in result.output.splitlines() if "apple_rss" in line]) == 2
    everything = CliRunner().invoke(app, ["runs", "--limit", "100"])
    assert len([line for line in everything.output.splitlines() if "apple_lookup" in line]) == 12


# --- ordering of instants (Pitfall 3) ---------------------------------------------------------


def test_instants_are_ordered_receipt_then_ingest_then_finish(migrated_sqlite: sa.Engine) -> None:
    clock = SteppingClock()
    with respx.mock() as router:
        mock_apple(router)
        run(migrated_sqlite, clock=clock)
    with migrated_sqlite.connect() as conn:
        obs = list(conn.execute(sa.select(observations)))
    runs = run_rows(migrated_sqlite)
    assert obs
    for row in obs:
        assert row.available_at <= row.ingested_at
    assert min(r.started_at for r in runs) <= min(o.available_at for o in obs)
    assert min(r.finished_at for r in runs) >= max(o.ingested_at for o in obs)
    assert len(set(clock.calls)) == len(clock.calls)  # every reading was a distinct step
