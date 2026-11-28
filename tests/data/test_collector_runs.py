"""DATA-04 / D-13: the collector run log is insert-only and its writer refuses impossible states.

All values and instants here are SYNTHETIC test data (literals; nothing reads the wall clock).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone

import pytest
import sqlalchemy as sa
from calledit_data.db.check import run_db_check
from calledit_data.db.schema import COLLECTOR_SQLITE_TRIGGERS, collector_runs
from calledit_data.db.settings import get_settings
from calledit_data.store.runs import RUN_STATUSES, CollectorRunIn, insert_collector_run
from calledit_data.store.writer import StoreError

START = datetime(2026, 12, 1, 3, 30, 0, tzinfo=UTC)
FINISH = START + timedelta(seconds=42)
SHA = "0123456789abcdef0123456789abcdef01234567"

OK = CollectorRunIn(
    source="appstore_rss",
    subject="in_top_free",
    status="ok",
    rows_written=6,
    started_at=START,
    finished_at=FINISH,
    github_run_id="45819685139",
    code_git_sha=SHA,
)
FAILED = replace(OK, status="failed", rows_written=0, error="http_503")
UNAVAILABLE = replace(OK, status="unavailable", rows_written=0, error="terms_prohibit")


def _insert(engine: sa.Engine, run: CollectorRunIn) -> int:
    with engine.begin() as conn:
        return insert_collector_run(conn, run)


def _rows(engine: sa.Engine) -> list[sa.Row]:
    with engine.connect() as conn:
        return list(conn.execute(sa.select(collector_runs).order_by(collector_runs.c.run_id)))


# --- Test 1: append-only triggers --------------------------------------------------------


def _trigger_names(engine: sa.Engine) -> set[str]:
    with engine.connect() as conn:
        return set(
            conn.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                "AND tbl_name = 'collector_runs'"
            ).scalars()
        )


def test_triggers_exist_after_upgrade(migrated_sqlite: sa.Engine) -> None:
    assert set(COLLECTOR_SQLITE_TRIGGERS) == _trigger_names(migrated_sqlite)
    assert COLLECTOR_SQLITE_TRIGGERS == (
        "collector_runs_no_update",
        "collector_runs_no_delete",
        "collector_runs_no_replace",
    )


COLUMNS = "run_id, source, subject, status, rows_written, started_at, finished_at, period_date"
FORGED = "1, 'x', 'y', 'ok', 99, '2026-12-01T00:00:00.000000Z', '2026-12-01T00:00:01.000000Z', '2026-12-01'"
MUTATIONS = {
    "update": "UPDATE collector_runs SET status = 'ok'",
    "delete": "DELETE FROM collector_runs",
    "insert-or-replace": f"INSERT OR REPLACE INTO collector_runs ({COLUMNS}) VALUES ({FORGED})",
    "replace": f"REPLACE INTO collector_runs ({COLUMNS}) VALUES ({FORGED})",
}


@pytest.mark.parametrize("statement", list(MUTATIONS.values()), ids=list(MUTATIONS))
def test_mutation_is_refused_and_a_new_row_still_inserts(
    migrated_sqlite: sa.Engine, statement: str
) -> None:
    _insert(migrated_sqlite, FAILED)
    before = [tuple(r) for r in _rows(migrated_sqlite)]
    assert before[0][0] == 1
    with migrated_sqlite.connect() as conn:
        conn.exec_driver_sql("PRAGMA recursive_triggers=OFF")
        with pytest.raises(sa.exc.DBAPIError, match="collector_runs is append-only"):
            conn.exec_driver_sql(statement)
        conn.rollback()
    assert [tuple(r) for r in _rows(migrated_sqlite)] == before
    assert _insert(migrated_sqlite, OK) == 2


# --- Test 2: accepted runs ---------------------------------------------------------------


def test_ok_failed_and_unavailable_runs_are_recorded(migrated_sqlite: sa.Engine) -> None:
    assert RUN_STATUSES == ("ok", "failed", "unavailable")
    ids = [_insert(migrated_sqlite, run) for run in (OK, FAILED, UNAVAILABLE)]
    assert ids == [1, 2, 3]
    ok, failed, unavailable = _rows(migrated_sqlite)
    assert (ok.status, ok.rows_written, ok.error) == ("ok", 6, None)
    assert (failed.status, failed.rows_written, failed.error) == ("failed", 0, "http_503")
    assert (unavailable.status, unavailable.rows_written, unavailable.error) == (
        "unavailable",
        0,
        "terms_prohibit",
    )
    assert ok.started_at == START
    assert ok.finished_at == FINISH
    assert ok.github_run_id == "45819685139"
    assert ok.code_git_sha == SHA


def test_optional_fields_may_be_absent(migrated_sqlite: sa.Engine) -> None:
    run = replace(OK, github_run_id=None, code_git_sha=None)
    _insert(migrated_sqlite, run)
    (row,) = _rows(migrated_sqlite)
    assert row.github_run_id is None
    assert row.code_git_sha is None


# --- Test 3: refused states --------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"status": "done"},
        {"status": ""},
        {"status": "OK"},
        {"status": "failed", "rows_written": 3, "error": "http_503"},
        {"status": "unavailable", "rows_written": 1, "error": "terms_prohibit"},
        {"status": "ok", "error": "http_503"},
        {"status": "failed", "rows_written": 0, "error": None},
        {"status": "unavailable", "rows_written": 0, "error": None},
        {"status": "failed", "rows_written": 0, "error": "https://example.invalid/x?key=s3cret"},
        {"status": "failed", "rows_written": 0, "error": "HTTP_503"},
        {"status": "failed", "rows_written": 0, "error": "http 503"},
        {"status": "failed", "rows_written": 0, "error": ""},
        {"status": "failed", "rows_written": 0, "error": "9_starts_with_digit"},
        {"status": "failed", "rows_written": 0, "error": "a" * 65},
        {"status": "failed", "rows_written": 0, "error": "http_503\n"},
        {"rows_written": -1},
        {"rows_written": True},
        {"rows_written": 2.0},
        {"source": ""},
        {"subject": "   "},
        {"source": "bad\nsource"},
        {"started_at": datetime(2026, 12, 1, 3, 30, 0)},
        {"finished_at": datetime(2026, 12, 1, 3, 30, 42)},
        {"started_at": START.astimezone(timezone(timedelta(hours=5, minutes=30)))},
        {"finished_at": START - timedelta(seconds=1)},
        {"started_at": None},
        {"github_run_id": "run-123"},
        {"github_run_id": ""},
        {"github_run_id": "12.5"},
        {"code_git_sha": "deadbeef"},
        {"code_git_sha": SHA.upper()},
        {"code_git_sha": SHA + "0"},
    ],
    ids=lambda c: "-".join(f"{k}={v!r}"[:40] for k, v in c.items()),
)
def test_impossible_run_is_refused_and_writes_nothing(
    migrated_sqlite: sa.Engine, change: dict
) -> None:
    with pytest.raises(StoreError):
        _insert(migrated_sqlite, replace(OK, **change))
    assert _rows(migrated_sqlite) == []


def test_non_run_object_is_refused(migrated_sqlite: sa.Engine) -> None:
    with pytest.raises(StoreError, match="CollectorRunIn"):
        _insert(migrated_sqlite, {"source": "x"})  # type: ignore[arg-type]


def test_equal_instants_are_allowed(migrated_sqlite: sa.Engine) -> None:
    _insert(migrated_sqlite, replace(OK, finished_at=START))
    assert len(_rows(migrated_sqlite)) == 1


# --- Test 4: period_date is the IST date of finished_at ----------------------------------


@pytest.mark.parametrize(
    ("finished", "expected"),
    [
        (datetime(2026, 12, 1, 19, 0, 0, tzinfo=UTC), date(2026, 12, 2)),  # 00:30 IST next day
        (datetime(2026, 12, 1, 18, 29, 59, tzinfo=UTC), date(2026, 12, 1)),  # 23:59:59 IST
        (datetime(2026, 12, 1, 18, 30, 0, tzinfo=UTC), date(2026, 12, 2)),  # 00:00:00 IST
        (datetime(2026, 12, 1, 3, 30, 42, tzinfo=UTC), date(2026, 12, 1)),
    ],
)
def test_period_date_is_the_ist_date_of_finished_at(
    migrated_sqlite: sa.Engine, finished: datetime, expected: date
) -> None:
    _insert(
        migrated_sqlite,
        replace(OK, started_at=finished - timedelta(seconds=5), finished_at=finished),
    )
    (row,) = _rows(migrated_sqlite)
    assert row.period_date == expected


def test_caller_cannot_supply_period_date() -> None:
    with pytest.raises(TypeError):
        CollectorRunIn(  # type: ignore[call-arg]
            source="a",
            subject="b",
            status="ok",
            rows_written=0,
            started_at=START,
            finished_at=FINISH,
            period_date=date(2020, 1, 1),
        )


# --- Test 5: db check covers the triggers ------------------------------------------------


def test_db_check_lists_the_collector_runs_triggers(migrated_sqlite: sa.Engine) -> None:
    report = run_db_check(get_settings())
    assert report.ok, report.lines
    triggers_line = next(line for line in report.lines if line.startswith("triggers:"))
    assert triggers_line.startswith("triggers: ok")
    for name in COLLECTOR_SQLITE_TRIGGERS:
        assert name in triggers_line


@pytest.mark.parametrize("name", COLLECTOR_SQLITE_TRIGGERS)
def test_db_check_fails_when_a_collector_trigger_is_dropped(
    migrated_sqlite: sa.Engine, name: str
) -> None:
    with migrated_sqlite.begin() as conn:
        conn.exec_driver_sql(f"DROP TRIGGER {name}")
    report = run_db_check(get_settings())
    assert not report.ok
    assert any(line.startswith("triggers: MISSING") and name in line for line in report.lines)
