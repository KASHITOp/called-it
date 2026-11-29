"""Validated writer for the insert-only ``collector_runs`` log (DATA-04, D-12, D-13).

Every collector run, successful or not, leaves one row. A failed or unavailable run can never
claim rows (D-13: a failed source writes no observations), and its ``error`` is a fixed
lower-case code (``http_503``, ``terms_prohibit``), never free text, a URL or a credential: the
log is the public record of what went wrong, so it must not be able to carry more than a code.

``period_date`` is the IST calendar date of ``finished_at``, computed here and never taken from
the caller. This module reads no clock: the caller passes both instants (always tz-aware UTC).

Only plain ``insert()`` is used. The DB triggers from migration 0003 refuse UPDATE, DELETE,
REPLACE and TRUNCATE, so a recorded failure cannot be edited away.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa

from calledit_data.calendar.tz import to_ist
from calledit_data.db.schema import collector_runs
from calledit_data.store.writer import StoreError

RUN_STATUSES = ("ok", "failed", "unavailable")

_ERROR_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_GITHUB_RUN_ID = re.compile(r"[0-9]{1,20}")
_GIT_SHA = re.compile(r"[0-9a-f]{40}")
_MAX_TEXT = 200


@dataclass(frozen=True)
class CollectorRunIn:
    """One collector run. ``period_date`` is derived on insert, not supplied."""

    source: str
    subject: str
    status: str
    rows_written: int
    started_at: datetime
    finished_at: datetime
    error: str | None = None
    github_run_id: str | None = None
    code_git_sha: str | None = None


def _label(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StoreError(f"{name} is required (got {value!r})")
    if len(value) > _MAX_TEXT or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        raise StoreError(f"{name} must be short printable text")
    return value


def _utc_instant(value: object, name: str) -> datetime:
    if not isinstance(value, datetime):
        raise StoreError(f"{name} is required and must be a datetime (got {value!r})")
    if value.tzinfo is None or value.utcoffset() is None:
        raise StoreError(f"{name} must be tz-aware (naive datetimes are rejected)")
    if value.utcoffset() != timedelta(0):
        raise StoreError(f"{name} must be expressed in UTC (offset +00:00)")
    return value.astimezone(UTC)


def _check(run: CollectorRunIn) -> tuple[datetime, datetime]:
    if not isinstance(run, CollectorRunIn):
        raise StoreError(f"expected a CollectorRunIn (got {type(run).__name__})")
    _label(run.source, "source")
    _label(run.subject, "subject")
    if run.status not in RUN_STATUSES:
        raise StoreError(f"status must be one of {', '.join(RUN_STATUSES)}")
    if type(run.rows_written) is not int or run.rows_written < 0:
        raise StoreError(f"rows_written must be an int >= 0 (got {run.rows_written!r})")
    if run.status == "ok":
        if run.error is not None:
            raise StoreError("an ok run must not carry an error")
    else:
        if run.rows_written != 0:
            raise StoreError(f"a {run.status} run must have rows_written 0 (D-13)")
        if run.error is None:
            raise StoreError(f"a {run.status} run must carry an error code")
    if run.error is not None and (
        not isinstance(run.error, str) or _ERROR_CODE.fullmatch(run.error) is None
    ):
        raise StoreError("error must be a fixed code matching ^[a-z][a-z0-9_]{0,63}$")
    started = _utc_instant(run.started_at, "started_at")
    finished = _utc_instant(run.finished_at, "finished_at")
    if finished < started:
        raise StoreError("finished_at must not be before started_at")
    if run.github_run_id is not None and (
        not isinstance(run.github_run_id, str)
        or _GITHUB_RUN_ID.fullmatch(run.github_run_id) is None
    ):
        raise StoreError("github_run_id must be a decimal string")
    if run.code_git_sha is not None and (
        not isinstance(run.code_git_sha, str) or _GIT_SHA.fullmatch(run.code_git_sha) is None
    ):
        raise StoreError("code_git_sha must be 40 lower-case hex characters")
    return started, finished


def insert_collector_run(conn: sa.Connection, run: CollectorRunIn) -> int:
    """Validate and append one run row; return its ``run_id``."""
    started, finished = _check(run)
    result = conn.execute(
        sa.insert(collector_runs).values(
            source=run.source,
            subject=run.subject,
            status=run.status,
            rows_written=run.rows_written,
            error=run.error,
            started_at=started,
            finished_at=finished,
            period_date=to_ist(finished).date(),
            github_run_id=run.github_run_id,
            code_git_sha=run.code_git_sha,
        )
    )
    return int(result.inserted_primary_key[0])


__all__ = ["RUN_STATUSES", "CollectorRunIn", "insert_collector_run"]
