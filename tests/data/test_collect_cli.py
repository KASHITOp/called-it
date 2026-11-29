"""DATA-04/05, D-10, D-13: ``nowcast collect --forward`` and ``nowcast runs`` end to end.

Every request is mocked with respx from the recorded Apple responses under
``tests/fixtures/forward`` (real responses, trimmed); nothing here touches the network and nothing
reads the wall clock (time_machine freezes it).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import respx
import sqlalchemy as sa
import time_machine
from calledit_data.collectors import http, play
from calledit_data.db.schema import collector_runs, observations, series
from nowcaster.cli import app
from tenacity import wait_none
from typer.testing import CliRunner, Result

from tests.conftest import REPO_ROOT
from tests.data.collector_helpers import PLAY_STUB_BODY, fake_parse_dom, mock_apple, mock_play

SOURCES = REPO_ROOT / "config" / "sources.toml"

# 2026-12-02 02:00:00 IST: the UTC date (1 Dec) differs from the IST date (2 Dec).
NOW = datetime(2026, 12, 1, 20, 30, 0, tzinfo=UTC)
IST_DATE = date(2026, 12, 2)

# Real ranks in the recorded chart (first 50 entries of the 2026-11-29 response).
RANKS = {"960335206": 6, "434613896": 15, "6670536058": 49}  # Blinkit, Zomato, District
NOT_CHARTED = ("1121933197", "1494086207", "990574630")  # DMart Ready, Tanishq, CaratLane
ALL_APPS = (*RANKS, *NOT_CHARTED)


@pytest.fixture(autouse=True)
def _universe_and_no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CALLEDIT_UNIVERSE_PATH", str(REPO_ROOT / "config" / "universe.toml"))
    # The CLI has no option to change the backoff (by design); tests swap the module default.
    monkeypatch.setattr(http, "DEFAULT_WAIT", wait_none())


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
        routes = mock_apple(router)
        result = collect(["--source", "apple"])
    assert result.exit_code == 0, result.output
    assert (routes.chart.call_count, routes.lookup.call_count) == (1, 1)
    assert "apple_rss * ok rows=9 error=none" in result.output
    assert "apple_lookup 434613896 ok rows=1 error=none" in result.output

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
    assert len(rows) == 9 + 6  # chart flags and ranks, plus six rating counts
    for row in rows:
        assert row.source_kind == "forward_collected"
        assert row.availability_basis == "collector_fetch_time"
        assert row.vintage == "first_reported"
        assert row.available_at == NOW  # the frozen receipt instant
        assert row.ingested_at == NOW
        assert row.period_date == IST_DATE  # the IST date, not the UTC date
        assert row.source_ref.startswith("https://")

    chart_run, *lookup_runs = run_rows(migrated_sqlite)
    assert (chart_run.source, chart_run.subject, chart_run.status, chart_run.rows_written) == (
        "apple_rss",
        "*",
        "ok",
        9,
    )
    assert chart_run.error is None
    assert chart_run.period_date == IST_DATE
    assert sorted(r.subject for r in lookup_runs) == sorted(ALL_APPS)
    assert all(r.source == "apple_lookup" and r.rows_written == 1 for r in lookup_runs)

    listing = invoke(["runs"])
    assert listing.exit_code == 0, listing.output
    assert "apple_rss" in listing.output
    assert "ok" in listing.output
    assert "run_id" in listing.output.splitlines()[0]


def test_series_metadata_is_forward_collected(migrated_sqlite: sa.Engine) -> None:
    with respx.mock() as router:
        mock_apple(router)
        assert collect(["--source", "apple"]).exit_code == 0
    with migrated_sqlite.connect() as conn:
        modes = set(conn.execute(sa.select(series.c.collection_mode)).scalars())
    assert modes == {"forward_collected"}


def test_collect_forward_play_writes_two_series_per_package(
    migrated_sqlite: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(play, "parse_dom", fake_parse_dom)
    with respx.mock(assert_all_called=True) as router:
        routes = mock_play(router)
        result = collect(["--source", "play"])
    assert result.exit_code == 0, result.output
    assert (routes.robots.call_count, routes.details.call_count) == (1, 6)
    assert "play_details in.dmart ok rows=2 error=none" in result.output
    assert "play_details com.caratlane.android ok rows=2 error=none" in result.output

    data = stored(migrated_sqlite)
    assert len(data) == 12  # a rating count and a score for each of six packages
    assert all(key.startswith("play.") for key in data)
    for rows in data.values():
        (row,) = rows
        assert row.source_kind == "forward_collected"
        assert row.availability_basis == "collector_fetch_time"
        assert row.available_at == NOW
        assert row.period_date == IST_DATE
    assert len(run_rows(migrated_sqlite)) == 6
    assert {r.source for r in run_rows(migrated_sqlite)} == {"play_details"}


def test_a_play_page_that_fails_writes_a_failed_row_for_that_package_only(
    migrated_sqlite: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(play, "parse_dom", fake_parse_dom)
    with respx.mock() as router:
        routes = mock_play(router)
        routes.details.mock(
            side_effect=[
                httpx.Response(403),
                *[httpx.Response(200, content=PLAY_STUB_BODY) for _ in range(5)],
            ]
        )
        result = collect(["--source", "play"])
    assert result.exit_code == 3, result.output
    assert "play_details in.dmart failed rows=0 error=http_403" in result.output
    assert "play.score.in.dmart" not in stored(migrated_sqlite)
    assert len(stored(migrated_sqlite)) == 10
    first = run_rows(migrated_sqlite)[0]
    assert (first.subject, first.status, first.rows_written, first.error) == (
        "in.dmart",
        "failed",
        0,
        "http_403",
    )


def test_all_sources_together_with_one_failing_still_write_the_others_and_exit_3(
    migrated_sqlite: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(play, "parse_dom", fake_parse_dom)
    with respx.mock() as router:
        mock_apple(router)
        mock_play(router).details.mock(return_value=httpx.Response(403))
        result = collect()
    assert result.exit_code == 3, result.output
    assert "Traceback" not in result.output
    data = stored(migrated_sqlite)
    assert len([k for k in data if k.startswith("apple.")]) == 15  # Apple is fully written
    assert not [k for k in data if k.startswith("play.")]  # Play wrote nothing
    by_source: dict[str, set[str]] = {}
    for row in run_rows(migrated_sqlite):
        by_source.setdefault(row.source, set()).add(row.status)
    assert by_source == {
        "apple_rss": {"ok"},
        "apple_lookup": {"ok"},
        "play_details": {"failed"},
        "careers": {"unavailable"},  # a decision, not a failure: it does not turn the run red
    }
    assert "careers DMART unavailable rows=0 error=no_public_feed" in result.output
    assert "careers ETERNAL unavailable rows=0 error=terms_prohibit" in result.output
    assert "careers TITAN unavailable rows=0 error=terms_unverified" in result.output


def test_a_run_of_every_source_with_a_healthy_network_exits_0(
    migrated_sqlite: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(play, "parse_dom", fake_parse_dom)
    with respx.mock(assert_all_called=True) as router:
        mock_apple(router)
        mock_play(router)
        result = collect()
    assert result.exit_code == 0, result.output
    assert len(run_rows(migrated_sqlite)) == 7 + 6 + 3
    assert len(stored(migrated_sqlite)) == 15 + 12  # no careers series exists


def test_a_malformed_chart_is_a_failed_run_with_zero_chart_rows(
    migrated_sqlite: sa.Engine,
) -> None:
    broken = json.dumps({"feed": {"country": "in", "results": "nope"}}).encode()
    with respx.mock() as router:
        mock_apple(router).chart.mock(return_value=httpx.Response(200, content=broken))
        result = collect(["--source", "apple"])
    assert result.exit_code == 3, result.output
    assert "apple_rss * failed rows=0 error=parse_error" in result.output
    assert not [k for k in stored(migrated_sqlite) if k.startswith("apple.top_free")]
    chart_run = run_rows(migrated_sqlite)[0]
    assert (chart_run.status, chart_run.rows_written, chart_run.error) == (
        "failed",
        0,
        "parse_error",
    )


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


def test_runs_on_an_empty_log_says_so(migrated_sqlite: sa.Engine) -> None:
    result = invoke(["runs"])
    assert result.exit_code == 0
    assert "(no runs recorded)" in result.output


# --- hardening: no secret in any message, live guard, a dead network ----------------------------

SECRET_URL = "postgresql+psycopg://svc_user:s3cr3t-pw@example.invalid:5432/postgres"


def _assert_no_secret(output: str, *fragments: str) -> None:
    for fragment in ("s3cr3t-pw", "svc_user", "example.invalid", "https://", "http://", *fragments):
        assert fragment not in output, fragment


def test_a_live_environment_outside_actions_is_refused_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", SECRET_URL)
    monkeypatch.setenv("CALLEDIT_ENV", "live")
    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200))
        result = collect()
    assert result.exit_code == 1
    assert "collect: refused: live writes run only inside" in result.output
    assert route.call_count == 0  # not a single request, so nothing could have been written
    _assert_no_secret(result.output)


def test_a_live_environment_on_a_branch_other_than_main_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", SECRET_URL)
    monkeypatch.setenv("CALLEDIT_ENV", "live")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/feature")
    result = collect()
    assert result.exit_code == 1
    assert "refs/heads/main" in result.output
    _assert_no_secret(result.output)


def test_an_unmigrated_database_prints_only_the_exception_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "unmigrated-secret-name.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database.as_posix()}")
    monkeypatch.setenv("CALLEDIT_ENV", "test")
    with respx.mock() as router:
        mock_apple(router)
        result = collect(["--source", "apple"])
    assert result.exit_code == 5
    assert "collect: database failure (OperationalError)" in result.output
    _assert_no_secret(result.output, "unmigrated-secret-name", str(tmp_path))


def test_an_unreachable_database_prints_only_the_exception_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "a-directory-not-a-database"
    directory.mkdir()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{directory.as_posix()}")
    monkeypatch.setenv("CALLEDIT_ENV", "test")
    with respx.mock() as router:
        mock_apple(router)
        result = collect(["--source", "apple"])
    assert result.exit_code == 5
    assert "collect: database failure (OperationalError)" in result.output
    _assert_no_secret(result.output, "a-directory-not-a-database", str(tmp_path))


def test_runs_on_an_unmigrated_database_prints_only_fixed_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "bare-secret-name.db"
    sqlite3.connect(database).close()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database.as_posix()}")
    monkeypatch.setenv("CALLEDIT_ENV", "test")
    result = invoke(["runs"])
    assert result.exit_code == 1
    assert "runs: no run log (run: uv run alembic upgrade head)" in result.output
    _assert_no_secret(result.output, "bare-secret-name", str(tmp_path))


def test_a_dead_network_exits_3_with_unavailable_rows_and_no_traceback(
    migrated_sqlite: sa.Engine,
) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(side_effect=httpx.ConnectError("no route to host"))
        result = collect()
    assert result.exit_code == 0, result.output  # unavailable is healthy, not failed
    assert "Traceback" not in result.output
    rows = run_rows(migrated_sqlite)
    assert len(rows) == 7 + 6 + 3
    # robots.txt is unreadable on every host: every subject is unavailable, no content request.
    assert {(r.status, r.error, r.rows_written) for r in rows if r.source != "careers"} == {
        ("unavailable", "robots_unreadable", 0)
    }
    # The careers decisions never ask for robots.txt: their own codes, and no request at all.
    assert {(r.subject, r.error) for r in rows if r.source == "careers"} == {
        ("DMART", "no_public_feed"),
        ("ETERNAL", "terms_prohibit"),
        ("TITAN", "terms_unverified"),
    }
    assert stored(migrated_sqlite) == {}


def test_a_dead_network_after_robots_exits_3_with_failed_rows(migrated_sqlite: sa.Engine) -> None:
    with respx.mock() as router:
        routes = mock_apple(router)
        routes.chart.mock(side_effect=httpx.ConnectError("down"))
        routes.lookup.mock(side_effect=httpx.ConnectError("down"))
        mock_play(router).details.mock(side_effect=httpx.ConnectError("down"))
        result = collect()
    assert result.exit_code == 3, result.output
    assert "Traceback" not in result.output
    assert "apple_rss * failed rows=0 error=network_error" in result.output
    rows = run_rows(migrated_sqlite)
    assert {r.status for r in rows if r.source != "careers"} == {"failed"}
    assert {r.status for r in rows if r.source == "careers"} == {"unavailable"}  # decisions
    assert stored(migrated_sqlite) == {}


def test_a_config_naming_a_company_that_is_not_enabled_is_refused(
    migrated_sqlite: sa.Engine, tmp_path: Path
) -> None:
    text = SOURCES.read_text(encoding="utf-8") + (
        '\n[[play_apps]]\nticker = "NOSUCH"\npackage_id = "com.example.app"\nname = "Example"\n'
    )
    path = tmp_path / "sources.toml"
    path.write_text(text, encoding="utf-8")
    result = invoke(["collect", "--forward", "--sources", str(path)])
    assert result.exit_code == 2
    assert "not enabled" in result.output


def test_there_is_no_option_to_override_the_clock_the_hosts_or_the_user_agent() -> None:
    helped = invoke(["collect", "--help"]).output
    for word in ("--clock", "--now", "--host", "--allow", "--user-agent", "--wait", "--retries"):
        assert word not in helped
