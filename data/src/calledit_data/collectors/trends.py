"""Google Trends from manual CSV exports (Phase 3: DATA-03 manual half, P-04, P-05).

There is no network access here. The owner exports one CSV per term from trends.google.com, saves
it unchanged under ``data/seed/trends/`` and records it in ``manifest.toml``
(schema ``trends-manifest-1``; extra keys refused)::

    [[exports]]
    file = "dmart_2026-12-10.csv"
    term = "DMart"
    geo = "IN"
    window_start = 2021-12-12
    window_end = 2026-12-06
    exported_at = 2026-12-10T21:15:00+05:30
    sha256 = "<64 hex>"

Availability (P-05): Trends values are rescaled 0-100 per request and sampled, so an export is
"data as seen at export time". Every row of a file is available at its manifest ``exported_at``
(basis ``export_time``, source kind ``trends_csv_export``; the writer accepts each only with the
other), never at the week it describes. No lock earlier than the export can see it, so Trends
features are missing in historical walk-forward folds, by design.

Every row of an export is stored, even a value equal to an earlier export's, because the feature
builder must be able to use one export alone. A second export of a term is a new set of rows; the
first is untouched.

CSV contract: an optional ``Category:`` line followed by a blank line, then the header
``Week,TERM: (India)`` with TERM equal to the manifest term, then ``YYYY-MM-DD,N`` rows one week
apart inside the manifest window, N an integer 0..100. ``<1`` is a counted gap with no row. A
``Month`` header means the window was longer than about five years: ``layout_mismatch``, with a
hint to export a window of five years or less.

Refusals write zero rows and one run row (source ``trends``, subject = file name): a hash mismatch
(``sha256_mismatch``); a naive ``exported_at``, one in the future of the clock, one before
``window_end``, or one shared by two exports of a term, or a term that is not in the enabled
companies' ``trends_terms`` (``manifest_invalid``); a missing file (``not_found``). This module reads
no clock: ``clock`` is injected.
"""

from __future__ import annotations

import csv
import hashlib
import re
import tomllib
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from calledit_data.calendar.reveal import EXPORT_TIME
from calledit_data.calendar.tz import ist_date
from calledit_data.collectors.http import CollectorError
from calledit_data.series_keys import series_meta, trends_key
from calledit_data.store.runs import CollectorRunIn, insert_collector_run
from calledit_data.store.writer import (
    TRENDS_CSV_EXPORT,
    ObservationIn,
    StoreError,
    ensure_series,
    insert_observations,
)

Clock = Callable[[], datetime]

TRENDS_RUN_SOURCE = "trends"
MANIFEST_NAME = "manifest.toml"
MANIFEST_SCHEMA = "trends-manifest-1"
SEED_REF_PREFIX = "data/seed/trends/"
MAX_EXPORT_BYTES = 2_000_000
MAX_WINDOW = timedelta(days=5 * 366)
MONTHLY_HINT = "export a window of 5 years or less so Google Trends returns weekly rows"

_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.csv")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_VALUE = re.compile(r"[0-9]{1,3}")
_WEEK = timedelta(days=7)


class _Export(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    file: str
    term: str
    geo: Literal["IN"]
    window_start: date
    window_end: date
    exported_at: datetime
    sha256: str

    @field_validator("file")
    @classmethod
    def _check_file(cls, value: str) -> str:
        if _FILE_NAME.fullmatch(value) is None:
            raise ValueError("file must be a plain .csv file name")
        return value

    @field_validator("term")
    @classmethod
    def _check_term(cls, value: str) -> str:
        if not value.strip() or any(ord(ch) < 0x20 for ch in value):
            raise ValueError("term must be printable text")
        return value

    @field_validator("sha256")
    @classmethod
    def _check_sha(cls, value: str) -> str:
        if _SHA256.fullmatch(value) is None:
            raise ValueError("sha256 must be 64 lower-case hex characters")
        return value

    @model_validator(mode="after")
    def _check_window(self) -> _Export:
        if self.window_end < self.window_start:
            raise ValueError("window_end is before window_start")
        if self.window_end - self.window_start > MAX_WINDOW:
            raise ValueError("the window is longer than 5 years (Trends turns monthly)")
        return self


class _Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["trends-manifest-1"]
    exports: tuple[_Export, ...] = ()

    @model_validator(mode="after")
    def _check_files(self) -> _Manifest:
        files = [entry.file for entry in self.exports]
        if len(set(files)) != len(files):
            raise ValueError("a file is listed twice")
        return self


@dataclass(frozen=True)
class TrendsFileResult:
    """One run-log line for one export (``hint`` is console help, never stored)."""

    file: str
    status: str
    rows_written: int
    gaps: int
    sha256: str | None
    error: str | None
    hint: str | None = None


@dataclass(frozen=True)
class ParsedExport:
    weeks: tuple[tuple[date, Decimal], ...]
    gaps: int


class _LayoutError(CollectorError):
    def __init__(self, hint: str | None = None) -> None:
        super().__init__("layout_mismatch")
        self.hint = hint


def parse_export(text: str, term: str, window_start: date, window_end: date) -> ParsedExport:
    """Apply the CSV contract; raise ``layout_mismatch`` on anything else."""
    lines = text.splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    if lines and lines[0].startswith("Category:"):
        if len(lines) < 2 or lines[1].strip():
            raise _LayoutError()
        lines = lines[2:]
    if not lines:
        raise _LayoutError()
    rows = list(csv.reader(lines))
    header = rows[0]
    if header and header[0].strip() == "Month":
        raise _LayoutError(MONTHLY_HINT)
    if header != ["Week", f"{term}: (India)"]:
        raise _LayoutError()
    weeks: list[tuple[date, Decimal]] = []
    gaps = 0
    previous: date | None = None
    for row in rows[1:]:
        if len(row) != 2:
            raise _LayoutError()
        try:
            week = date.fromisoformat(row[0])
        except ValueError:
            raise _LayoutError() from None
        if len(row[0]) != 10 or not window_start <= week <= window_end:
            raise _LayoutError()
        if previous is not None and week - previous != _WEEK:
            raise _LayoutError()
        previous = week
        cell = row[1].strip()
        if cell == "<1":
            gaps += 1
            continue
        if _VALUE.fullmatch(cell) is None or int(cell) > 100:
            raise _LayoutError()
        weeks.append((week, Decimal(int(cell))))
    if previous is None:
        raise _LayoutError()
    return ParsedExport(tuple(weeks), gaps)


def _load_manifest(path: Path) -> _Manifest:
    if not path.is_file():
        raise CollectorError("not_found")
    try:
        return _Manifest.model_validate(tomllib.loads(path.read_bytes().decode("utf-8")))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, ValidationError):
        raise CollectorError("manifest_invalid") from None


def _check_entry(entry: _Export, terms: frozenset[str], duplicated: bool, now: datetime) -> None:
    stamp = entry.exported_at
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise CollectorError("manifest_invalid")
    if stamp.astimezone(UTC) > now:
        raise CollectorError("manifest_invalid")
    if ist_date(stamp) < entry.window_end:
        raise CollectorError("manifest_invalid")
    if duplicated or entry.term not in terms:
        raise CollectorError("manifest_invalid")


@dataclass(frozen=True)
class _RunMeta:
    clock: Clock
    github_run_id: str | None
    code_git_sha: str | None


def _run_row(
    conn: sa.Connection,
    name: str,
    status: str,
    rows: int,
    error: str | None,
    started: datetime,
    meta: _RunMeta,
) -> None:
    insert_collector_run(
        conn,
        CollectorRunIn(
            source=TRENDS_RUN_SOURCE,
            subject=name,
            status=status,
            rows_written=rows,
            started_at=started,
            finished_at=meta.clock(),
            error=error,
            github_run_id=meta.github_run_id,
            code_git_sha=meta.code_git_sha,
        ),
    )


def _failure(
    engine: sa.Engine,
    name: str,
    exc: CollectorError,
    digest: str | None,
    started: datetime,
    meta: _RunMeta,
) -> TrendsFileResult:
    with engine.begin() as conn:
        _run_row(conn, name, exc.status, 0, exc.code, started, meta)
    return TrendsFileResult(name, exc.status, 0, 0, digest, exc.code, getattr(exc, "hint", None))


def _load_one(
    engine: sa.Engine,
    seed_dir: Path,
    entry: _Export,
    started: datetime,
    meta: _RunMeta,
) -> TrendsFileResult:
    path = seed_dir / entry.file
    if not path.is_file():
        return _failure(engine, entry.file, CollectorError("not_found"), None, started, meta)
    if path.stat().st_size > MAX_EXPORT_BYTES:
        exc = CollectorError("response_too_large")
        return _failure(engine, entry.file, exc, None, started, meta)
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != entry.sha256:
        exc = CollectorError("sha256_mismatch")
        return _failure(engine, entry.file, exc, digest, started, meta)
    try:
        text = data.decode("utf-8-sig")
        parsed = parse_export(text, entry.term, entry.window_start, entry.window_end)
    except UnicodeDecodeError:
        exc = CollectorError("parse_error")
        return _failure(engine, entry.file, exc, digest, started, meta)
    except CollectorError as exc:
        return _failure(engine, entry.file, exc, digest, started, meta)
    key = trends_key(entry.term)
    available_at = entry.exported_at.astimezone(UTC)
    source_ref = f"{SEED_REF_PREFIX}{entry.file}#sha256={digest}"
    rows = [
        ObservationIn(
            series_key=key,
            period_date=week,
            value=value,
            available_at=available_at,
            availability_basis=EXPORT_TIME,
            source_ref=source_ref,
            vintage="first_reported",
            source_kind=TRENDS_CSV_EXPORT,
        )
        for week, value in parsed.weeks
    ]
    ingested_at = meta.clock()
    try:
        with engine.begin() as conn:
            ensure_series(conn, key, **series_meta(key))
            count = insert_observations(conn, rows, ingested_at)
            _run_row(conn, entry.file, "ok", count, None, started, meta)
    except StoreError:
        exc = CollectorError("store_rejected")
        return _failure(engine, entry.file, exc, digest, started, meta)
    return TrendsFileResult(entry.file, "ok", count, parsed.gaps, digest, None)


def load_trends(
    engine: sa.Engine,
    seed_dir: Path,
    terms: Sequence[str],
    clock: Clock,
    *,
    on_result: Callable[[TrendsFileResult], None] | None = None,
    github_run_id: str | None = None,
    code_git_sha: str | None = None,
) -> list[TrendsFileResult]:
    """Load every export listed in ``seed_dir/manifest.toml``; return one result per run row.

    An empty manifest returns an empty list and writes nothing. A database failure propagates.
    """
    meta = _RunMeta(clock, github_run_id, code_git_sha)
    allowed = frozenset(terms)
    results: list[TrendsFileResult] = []

    def emit(result: TrendsFileResult) -> None:
        results.append(result)
        if on_result is not None:
            on_result(result)

    started = clock()
    try:
        manifest = _load_manifest(seed_dir / MANIFEST_NAME)
    except CollectorError as exc:
        emit(_failure(engine, MANIFEST_NAME, exc, None, started, meta))
        return results
    instants = Counter((e.term, e.exported_at) for e in manifest.exports)
    for entry in manifest.exports:
        started = clock()
        try:
            _check_entry(entry, allowed, instants[(entry.term, entry.exported_at)] > 1, started)
        except CollectorError as exc:
            emit(_failure(engine, entry.file, exc, None, started, meta))
            continue
        emit(_load_one(engine, seed_dir, entry, started, meta))
    return results


__all__ = [
    "MANIFEST_NAME",
    "MANIFEST_SCHEMA",
    "MONTHLY_HINT",
    "SEED_REF_PREFIX",
    "TRENDS_RUN_SOURCE",
    "ParsedExport",
    "TrendsFileResult",
    "load_trends",
    "parse_export",
]
