"""DATA-02, P-01, P-03: ``nowcast collect gst`` end to end on SYNTHETIC workbook bytes.

Every request is mocked with respx and the workbooks are built in code
(``tests/fixtures/gst_workbook_SYNTHETIC.py``); nothing touches the network and nothing reads the
wall clock (time_machine freezes it). Store checks use SQLAlchemy Core selects only.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import respx
import sqlalchemy as sa
import time_machine
from calledit_data.collectors import http
from calledit_data.db.schema import collector_runs, observations, series
from nowcaster.cli import app
from tenacity import wait_none
from typer.testing import CliRunner, Result

from tests.conftest import REPO_ROOT
from tests.fixtures.gst_workbook_SYNTHETIC import (
    FILE_2025,
    FILE_2026,
    MONTHS_2025,
    body_row,
    build_rows,
    column,
    total,
    workbook_bytes,
)

SOURCES = REPO_ROOT / "config" / "sources.toml"
BASE = "https://tutorial.gst.gov.in/offlineutilities/gst_statistics/"
ROBOTS_URL = "https://tutorial.gst.gov.in/robots.txt"
ROBOTS_ALLOW = "User-agent: *\nAllow: /\n"

# 2026-12-11 10:00 IST and the next day.
NOW = datetime(2026, 12, 11, 4, 30, tzinfo=UTC)
NEXT_DAY = datetime(2026, 12, 12, 4, 30, tzinfo=UTC)
EOD_DEC_11 = datetime(2026, 12, 11, 18, 29, 59, tzinfo=UTC)
EOD_DEC_12 = datetime(2026, 12, 12, 18, 29, 59, tzinfo=UTC)
EOD_NOV_01 = datetime(2026, 11, 1, 18, 29, 59, tzinfo=UTC)
OCT_2026 = date(2026, 10, 31)

ROWS_PER_2026_FILE = 5 * 7  # four states and the national row, April to October
ROWS_PER_2025_FILE = 5 * 2


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http, "DEFAULT_WAIT", wait_none())


def file_2026() -> bytes:
    return workbook_bytes(build_rows())


def file_2025() -> bytes:
    return workbook_bytes(build_rows(MONTHS_2025))


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def invoke(args: list[str], at: datetime = NOW) -> Result:
    with time_machine.travel(at, tick=False):
        return CliRunner().invoke(app, args)


def collect_gst(*extra: str, at: datetime = NOW) -> Result:
    return invoke(["collect", "gst", "--sources", str(SOURCES), *extra], at)


def mock_gst(
    router: respx.MockRouter,
    body_2026: bytes | None = None,
    body_2025: bytes | None = None,
    robots: str = ROBOTS_ALLOW,
) -> dict[str, respx.Route]:
    return {
        "robots": router.get(ROBOTS_URL).mock(return_value=httpx.Response(200, text=robots)),
        FILE_2026: router.get(BASE + FILE_2026).mock(
            return_value=httpx.Response(200, content=body_2026 or file_2026())
        ),
        FILE_2025: router.get(BASE + FILE_2025).mock(
            return_value=httpx.Response(200, content=body_2025 or file_2025())
        ),
    }


def stored(engine: sa.Engine) -> list[sa.Row]:
    query = (
        sa.select(series.c.series_key, series.c.collection_mode, observations)
        .select_from(observations.join(series, series.c.series_id == observations.c.series_id))
        .order_by(observations.c.obs_id)
    )
    with engine.connect() as conn:
        return list(conn.execute(query))


def run_rows(engine: sa.Engine) -> list[sa.Row]:
    with engine.connect() as conn:
        return list(conn.execute(sa.select(collector_runs).order_by(collector_runs.c.run_id)))


def oct_mh(rows: list[sa.Row]) -> list[sa.Row]:
    return [
        r
        for r in rows
        if r.series_key == "gst.state.MH.total_ex_cess" and r.period_date == OCT_2026
    ]


# --- Test 4: the live path end to end ----------------------------------------------------------


def test_collect_gst_stores_ex_cess_rows_and_one_run_per_file(migrated_db: sa.Engine) -> None:
    body = file_2026()
    with respx.mock(assert_all_called=True) as router:
        routes = mock_gst(router, body_2026=body)
        result = collect_gst()
    assert result.exit_code == 0, result.output
    assert routes[FILE_2026].call_count == 1
    assert f"gst {FILE_2026} ok rows={ROWS_PER_2026_FILE} sha256={sha(body)} error=none" in (
        result.output
    )

    rows = stored(migrated_db)
    assert len(rows) == ROWS_PER_2026_FILE + ROWS_PER_2025_FILE
    for row in rows:
        assert row.source_kind == "gst_statistics_xlsx"
        assert row.availability_basis == "rule:date_eod_ist"
        assert row.vintage == "first_reported"
        assert row.ingested_at == NOW
        assert row.collection_mode == "file_vintage"
        assert row.period_date.day >= 28  # a month end
    (mh,) = oct_mh(rows)
    assert mh.source_ref == f"{BASE}{FILE_2026}#sha256={sha(body)}"
    assert mh.value == total(0, 6)  # CGST + SGST + IGST, no cess
    keys = {row.series_key for row in rows}
    assert keys == {
        "gst.national.total_ex_cess",
        "gst.state.MH.total_ex_cess",
        "gst.state.GJ.total_ex_cess",
        "gst.state.TG.total_ex_cess",
        "gst.state.KA.total_ex_cess",
    }

    runs = run_rows(migrated_db)
    assert [(r.source, r.subject, r.status, r.error) for r in runs] == [
        ("gst", FILE_2025, "ok", None),
        ("gst", FILE_2026, "ok", None),
    ]
    assert [r.rows_written for r in runs] == [ROWS_PER_2025_FILE, ROWS_PER_2026_FILE]


# --- Test 5: availability ---------------------------------------------------------------------


def test_live_mode_stamps_eod_ist_of_the_later_of_publication_and_fetch(
    migrated_db: sa.Engine,
) -> None:
    with respx.mock() as router:
        mock_gst(router)
        assert collect_gst().exit_code == 0
    # Every month here was published before 11 Dec, so the fetch date wins.
    assert {row.available_at for row in stored(migrated_db)} == {EOD_DEC_11}


def test_backfill_stamps_eod_ist_of_the_first_of_the_next_month(migrated_db: sa.Engine) -> None:
    with respx.mock() as router:
        mock_gst(router)
        assert collect_gst("--backfill").exit_code == 0
    rows = stored(migrated_db)
    (mh,) = oct_mh(rows)
    assert mh.available_at == EOD_NOV_01  # October 2026 -> 2026-11-01T18:29:59Z
    for row in rows:
        first_of_next = row.period_date.toordinal() + 1
        assert row.available_at.astimezone(UTC).date().toordinal() == first_of_next
        assert (row.available_at.hour, row.available_at.minute) == (18, 29)


# --- Test 6: vintages ---------------------------------------------------------------------------


def test_a_rerun_on_the_same_bytes_adds_nothing(migrated_db: sa.Engine) -> None:
    for at in (NOW, NEXT_DAY):
        with respx.mock() as router:
            mock_gst(router)
            result = collect_gst(at=at)
        assert result.exit_code == 0, result.output
    assert len(stored(migrated_db)) == ROWS_PER_2026_FILE + ROWS_PER_2025_FILE
    second = run_rows(migrated_db)[2:]
    assert [(r.status, r.rows_written) for r in second] == [("ok", 0), ("ok", 0)]


def test_a_changed_month_is_one_restated_row_and_the_original_stays(
    migrated_db: sa.Engine,
) -> None:
    with respx.mock() as router:
        mock_gst(router)
        assert collect_gst().exit_code == 0
    changed = build_rows()
    changed[body_row("Maharashtra")][column(6, "CGST")] = 1500  # October, Maharashtra
    new_body = workbook_bytes(changed)
    with respx.mock() as router:
        mock_gst(router, body_2026=new_body)
        result = collect_gst(at=NEXT_DAY)
    assert result.exit_code == 0, result.output
    assert f"gst {FILE_2026} ok rows=1 " in result.output

    original, restated = oct_mh(stored(migrated_db))
    assert (original.vintage, original.available_at) == ("first_reported", EOD_DEC_11)
    assert original.value == total(0, 6)
    assert restated.vintage == "restated"
    assert restated.available_at == EOD_DEC_12  # EOD IST of the fetch date
    assert restated.value == total(0, 6) - Decimal(1060) + Decimal(1500)
    assert restated.source_ref.endswith(f"#sha256={sha(new_body)}")
    assert len(stored(migrated_db)) == ROWS_PER_2026_FILE + ROWS_PER_2025_FILE + 1


def test_a_backfill_after_a_live_run_adds_the_earlier_claim_once(migrated_db: sa.Engine) -> None:
    with respx.mock() as router:
        mock_gst(router)
        assert collect_gst().exit_code == 0
    with respx.mock() as router:
        mock_gst(router)
        backfill = collect_gst("--backfill", at=NEXT_DAY)
    assert backfill.exit_code == 0, backfill.output
    live, early = oct_mh(stored(migrated_db))
    assert (live.available_at, early.available_at) == (EOD_DEC_11, EOD_NOV_01)
    assert early.vintage == "first_reported"
    assert early.value == live.value
    # The equal value is now claimed at or before every later instant: nothing more is added.
    for args in ((), ("--backfill",)):
        with respx.mock() as router:
            mock_gst(router)
            assert collect_gst(*args, at=NEXT_DAY).exit_code == 0
    assert len(stored(migrated_db)) == 2 * (ROWS_PER_2026_FILE + ROWS_PER_2025_FILE)


# --- Test 7: the manual seed directory ------------------------------------------------------------


def write_seed(directory: Path, entries: list[tuple[str, bytes, str, str | None]]) -> None:
    """Write files and MANIFEST.toml. Each entry: (name, bytes, downloaded_at, sha override)."""
    lines = ['schema_version = "gst-manifest-1"', ""]
    for name, data, downloaded_at, digest in entries:
        (directory / name).write_bytes(data)
        lines += [
            "[[files]]",
            f'name = "{name}"',
            f'source_url = "{BASE}{name}"',
            f"downloaded_at = {downloaded_at}",
            f'sha256 = "{digest or sha(data)}"',
            "",
        ]
    (directory / "MANIFEST.toml").write_bytes("\n".join(lines).encode("utf-8"))


def test_from_dir_reads_the_manifest_and_backfills(migrated_db: sa.Engine, tmp_path: Path) -> None:
    seed = tmp_path / "gst-seed"
    seed.mkdir()
    body = file_2026()
    write_seed(seed, [(FILE_2026, body, "2026-12-10T09:00:00+05:30", None)])
    with respx.mock(assert_all_called=False) as router:
        network = router.route().mock(return_value=httpx.Response(200))
        result = collect_gst("--from-dir", str(seed), "--backfill")
    assert result.exit_code == 0, result.output
    assert network.call_count == 0  # a seed run never touches the network
    (mh,) = oct_mh(stored(migrated_db))
    assert mh.available_at == EOD_NOV_01
    assert mh.source_ref == f"{BASE}{FILE_2026}#sha256={sha(body)}"


def test_from_dir_without_backfill_uses_the_download_date(
    migrated_db: sa.Engine, tmp_path: Path
) -> None:
    seed = tmp_path / "gst-seed"
    seed.mkdir()
    write_seed(seed, [(FILE_2026, file_2026(), "2026-12-10T09:00:00+05:30", None)])
    assert collect_gst("--from-dir", str(seed)).exit_code == 0
    (mh,) = oct_mh(stored(migrated_db))
    assert mh.available_at == datetime(2026, 12, 10, 18, 29, 59, tzinfo=UTC)


def test_from_dir_hash_mismatch_writes_nothing(migrated_db: sa.Engine, tmp_path: Path) -> None:
    seed = tmp_path / "gst-seed"
    seed.mkdir()
    write_seed(seed, [(FILE_2026, file_2026(), "2026-12-10T09:00:00+05:30", "0" * 64)])
    result = collect_gst("--from-dir", str(seed), "--backfill")
    assert result.exit_code == 3
    assert f"gst {FILE_2026} failed rows=0 sha256=none error=sha256_mismatch" in result.output
    assert stored(migrated_db) == []
    (run,) = run_rows(migrated_db)
    assert (run.status, run.error, run.rows_written) == ("failed", "sha256_mismatch", 0)


@pytest.mark.parametrize(
    "downloaded_at",
    ["2026-12-12T09:00:00+05:30", "2026-12-10T09:00:00"],
    ids=["future", "naive"],
)
def test_from_dir_refuses_a_future_or_naive_download_instant(
    migrated_db: sa.Engine, tmp_path: Path, downloaded_at: str
) -> None:
    seed = tmp_path / "gst-seed"
    seed.mkdir()
    write_seed(seed, [(FILE_2026, file_2026(), downloaded_at, None)])
    result = collect_gst("--from-dir", str(seed))
    assert result.exit_code == 3
    assert "error=manifest_invalid" in result.output
    assert stored(migrated_db) == []


def test_from_dir_with_a_broken_manifest_is_one_failed_run(
    migrated_db: sa.Engine, tmp_path: Path
) -> None:
    seed = tmp_path / "gst-seed"
    seed.mkdir()
    (seed / "MANIFEST.toml").write_bytes(b'schema_version = "gst-manifest-1"\nextra = 1\n')
    result = collect_gst("--from-dir", str(seed))
    assert result.exit_code == 3
    assert "gst MANIFEST.toml failed rows=0 sha256=none error=manifest_invalid" in result.output


def test_a_layout_failure_is_a_failed_run_with_zero_rows(migrated_db: sa.Engine) -> None:
    broken = build_rows()
    broken[2].append("Remarks")
    body = workbook_bytes(broken)
    with respx.mock() as router:
        mock_gst(router, body_2026=body)
        result = collect_gst()
    assert result.exit_code == 3
    assert f"gst {FILE_2026} failed rows=0 sha256={sha(body)} error=layout_mismatch" in (
        result.output
    )
    assert {row.source_ref.split("/")[-1].split("#")[0] for row in stored(migrated_db)} == {
        FILE_2025
    }


# --- Test 8: refusals, retries and the live guard ------------------------------------------------


@pytest.mark.parametrize("status", [401, 403, 429])
def test_a_refusal_is_requested_once_and_is_unavailable(
    migrated_db: sa.Engine, status: int
) -> None:
    with respx.mock() as router:
        router.get(ROBOTS_URL).mock(return_value=httpx.Response(200, text=ROBOTS_ALLOW))
        files = router.get(url__startswith=BASE).mock(return_value=httpx.Response(status))
        result = collect_gst()
    assert result.exit_code == 0, result.output
    assert files.call_count == 2  # one request per file, never retried
    assert f"unavailable rows=0 sha256=none error=http_{status}" in result.output
    assert stored(migrated_db) == []
    assert {r.status for r in run_rows(migrated_db)} == {"unavailable"}


def test_a_server_error_is_retried_then_failed(migrated_db: sa.Engine) -> None:
    with respx.mock() as router:
        router.get(ROBOTS_URL).mock(return_value=httpx.Response(200, text=ROBOTS_ALLOW))
        files = router.get(url__startswith=BASE).mock(return_value=httpx.Response(503))
        result = collect_gst()
    assert result.exit_code == 3
    assert files.call_count == 2 * 4  # first attempt and three retries, per file
    assert result.output.count("failed rows=0 sha256=none error=http_503") == 2
    assert stored(migrated_db) == []


def test_a_robots_disallow_is_unavailable_and_no_file_is_requested(
    migrated_db: sa.Engine,
) -> None:
    with respx.mock(assert_all_called=False) as router:
        routes = mock_gst(router, robots="User-agent: *\nDisallow: /offlineutilities/\n")
        result = collect_gst()
    assert result.exit_code == 0
    assert result.output.count("unavailable rows=0 sha256=none error=robots_disallowed") == 2
    assert routes[FILE_2026].call_count == 0
    assert stored(migrated_db) == []


def test_a_live_write_outside_actions_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:pw@example.invalid:5432/postgres")
    monkeypatch.setenv("CALLEDIT_ENV", "live")
    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200))
        result = collect_gst()
    assert result.exit_code == 1
    assert "collect: refused: live writes run only inside" in result.output
    assert route.call_count == 0
    assert "example.invalid" not in result.output


# --- argument rules ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "args, message",
    [
        (["collect"], "pass --forward or a KIND"),
        (["collect", "gst", "--forward"], "--forward does not take a KIND"),
        (["collect", "weather"], "unknown KIND"),
        (["collect", "gst", "--source", "apple"], "--source does not apply to gst"),
        (["collect", "--forward", "--backfill"], "--backfill does not apply to forward"),
        (["collect", "--forward", "--from-dir", "x"], "--from-dir does not apply to forward"),
    ],
)
def test_bad_argument_combinations_exit_2(args: list[str], message: str) -> None:
    result = invoke(args)
    assert result.exit_code == 2
    assert message in result.output


def test_an_empty_seed_manifest_prints_no_files_and_exits_0(
    migrated_db: sa.Engine, tmp_path: Path
) -> None:
    seed = tmp_path / "gst-seed"
    seed.mkdir()
    write_seed(seed, [])
    result = collect_gst("--from-dir", str(seed), "--backfill")
    assert result.exit_code == 0, result.output
    assert "gst: no files in the manifest" in result.output
    assert stored(migrated_db) == []
    assert run_rows(migrated_db) == []
