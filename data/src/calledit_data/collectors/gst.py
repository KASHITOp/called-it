"""GST collections from the GSTN state-wise workbooks (Phase 3: DATA-02, P-01, P-02, P-03).

Layout contract ``gst-statewise-1``
-----------------------------------
This contract is DECLARED and UNVERIFIED: no real GSTN workbook was downloaded when it was
written (BLOCKERS B-05). The first real parse is an owner step and may need a contract revision.
Anything that does not fit the contract fails loudly with zero rows; nothing is guessed.

- Only the first worksheet is read.
- A "crore" marker (any text cell containing "crore", any case) appears in rows 1-5; otherwise
  ``units_unknown``.
- The header row is the first row whose column A is a declared state-column label
  (``STATE_COLUMN_LABELS``). Every other non-empty header cell names a month and a component:
  a three-letter month, a two- or four-digit year, then CGST, SGST, IGST or CESS
  (``Apr-2025 CGST``, ``Oct 26 IGST``). Each month has exactly one CGST, SGST and IGST column (CESS
  is optional, read and validated but never summed: P-02) and lies inside the fiscal year named
  by the file name (``statewise_GST_collection_2026-27.xlsx`` is April 2026 to March 2027).
- Each body row's column A is a declared Grand Total label (the national series), a state or UT
  name from ``STATE_CODES`` (ISO 3166-2:IN codes; Telangana is TG, as in config/universe.toml), a
  declared ignored label (``IGNORED_ROW_LABELS``), or the whole row is blank. Anything else is
  ``layout_mismatch``.
- A numeric cell becomes a Decimal (floats through ``repr``). An empty or ``-`` cell is a gap: no
  row, and it is counted. Any other text is ``layout_mismatch``. A state-month has a value only
  when all three components are present; the value is CGST + SGST + IGST, computed from the
  components and never taken from a headline total.

Before openpyxl ever sees the bytes, the body size is checked against ``max_response_bytes`` and
the summed uncompressed sizes of the zip members against ``max_unzipped_bytes``
(``unzipped_too_large``). Python's zipfile never inflates a member beyond its declared size, so the
declared total bounds the real one. The workbook is opened read-only and always closed.

Availability (P-03) and vintages
--------------------------------
GSTN overwrites each fiscal-year file in place, so every fetched file is a vintage keyed by its
SHA-256: each row's ``source_ref`` is the file URL plus ``#sha256=<hex>``. For month M, with
``pub`` = the 1st of M+1:

- the first report is available at EOD IST of ``pub`` with ``--backfill``, and at EOD IST of
  ``max(pub, fetch IST date)`` otherwise (``first_reported``);
- if the value at that instant is already the stored one, nothing is written (a rerun on the same
  bytes adds zero rows);
- if it differs, the file's value is a restatement known only from the fetch: it is a new
  ``restated`` row at EOD IST of ``max(pub, fetch IST date)``, unless that value is already the
  latest claim there. The original row is never touched.

Basis ``rule:date_eod_ist``; ``ingested_at`` is the clock reading after the parse. One file is one
transaction: its observations and its ``collector_runs`` row (source ``gst``, subject = file
name). A 401, 403 or 429 is ``unavailable`` (P-01: a refusal is not fought, the owner falls back to
the manual seed); a robots refusal is ``unavailable`` too. Nothing is ever synthesised,
interpolated or carried forward. This module reads no clock: ``clock`` is injected.
"""

from __future__ import annotations

import hashlib
import io
import math
import re
import tomllib
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator
from tenacity.wait import wait_base

from calledit_data.calendar.tz import date_eod_ist_utc, ist_date
from calledit_data.collectors.http import (
    UNAVAILABLE_CODES,
    CollectorError,
    fetch,
    make_client,
    make_policy,
)
from calledit_data.collectors.robots import RobotsGate
from calledit_data.collectors.sources import GST_FILE_NAME, GstConfig, SourcesConfig
from calledit_data.db.schema import observations, series
from calledit_data.series_keys import gst_national_key, gst_state_key, series_meta
from calledit_data.store.runs import CollectorRunIn, insert_collector_run
from calledit_data.store.writer import (
    GST_STATISTICS_XLSX,
    ObservationIn,
    StoreError,
    ensure_series,
    insert_observations,
)

Clock = Callable[[], datetime]

LAYOUT_CONTRACT = "gst-statewise-1"
GST_RUN_SOURCE = "gst"
MANIFEST_NAME = "MANIFEST.toml"
MANIFEST_SCHEMA = "gst-manifest-1"
RULE_EOD = "rule:date_eod_ist"
NATIONAL = "IN"

# A refusal by the publisher is not fought (P-01): the run is unavailable, not failed.
_REFUSAL_CODES = frozenset({"http_401", "http_403", "http_429"})

_MAX_ROWS = 2000
_MAX_COLS = 1000
_VALUE_QUANTUM = Decimal("0.000001")
_COMPONENTS = ("CGST", "SGST", "IGST")
_MONTHS = {
    name: number
    for number, name in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"),
        start=1,
    )
}
_HEADER = re.compile(
    r"(?P<mon>[A-Za-z]{3})[\s\-'/._]*(?P<year>\d{4}|\d{2})[\s\-_/]*(?P<comp>CGST|SGST|IGST|CESS)",
    re.IGNORECASE,
)
_NON_ALNUM_RUN = re.compile(r"[^a-z0-9]+")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def normalise_label(text: str) -> str:
    """Lower case, ``&`` as ``and``, every run of other punctuation or space as one space."""
    return _NON_ALNUM_RUN.sub(" ", text.lower().replace("&", " and ")).strip()


STATE_COLUMN_LABELS = frozenset({"state", "state ut", "state name", "name of the state ut"})
GRAND_TOTAL_LABELS = frozenset({"grand total", "total"})
IGNORED_ROW_LABELS = frozenset(
    {"other territory", "other territories", "centre jurisdiction", "center jurisdiction"}
)
STATE_CODES: dict[str, str] = {
    normalise_label(name): code
    for name, code in (
        ("Andaman and Nicobar Islands", "AN"),
        ("Andhra Pradesh", "AP"),
        ("Arunachal Pradesh", "AR"),
        ("Assam", "AS"),
        ("Bihar", "BR"),
        ("Chandigarh", "CH"),
        ("Chhattisgarh", "CT"),
        ("Dadra and Nagar Haveli and Daman and Diu", "DH"),
        ("Dadra and Nagar Haveli", "DN"),
        ("Daman and Diu", "DD"),
        ("Delhi", "DL"),
        ("NCT of Delhi", "DL"),
        ("Goa", "GA"),
        ("Gujarat", "GJ"),
        ("Haryana", "HR"),
        ("Himachal Pradesh", "HP"),
        ("Jammu and Kashmir", "JK"),
        ("Jharkhand", "JH"),
        ("Karnataka", "KA"),
        ("Kerala", "KL"),
        ("Ladakh", "LA"),
        ("Lakshadweep", "LD"),
        ("Madhya Pradesh", "MP"),
        ("Maharashtra", "MH"),
        ("Manipur", "MN"),
        ("Meghalaya", "ML"),
        ("Mizoram", "MZ"),
        ("Nagaland", "NL"),
        ("Odisha", "OD"),
        ("Puducherry", "PY"),
        ("Punjab", "PB"),
        ("Rajasthan", "RJ"),
        ("Sikkim", "SK"),
        ("Tamil Nadu", "TN"),
        ("Telangana", "TG"),
        ("Tripura", "TR"),
        ("Uttar Pradesh", "UP"),
        ("Uttarakhand", "UT"),
        ("West Bengal", "WB"),
    )
}


# --- parsing --------------------------------------------------------------------------------


@dataclass(frozen=True)
class GstValue:
    """One parsed figure: ``entity`` is ``IN`` (Grand Total) or a state code."""

    entity: str
    period_date: date  # the month end
    value: Decimal


@dataclass(frozen=True)
class ParsedWorkbook:
    values: tuple[GstValue, ...]
    gaps: int  # empty or "-" CGST/SGST/IGST cells: no row was written for them


def _mismatch() -> CollectorError:
    return CollectorError("layout_mismatch")


def fiscal_start_year(file_name: str) -> int:
    """The fiscal year a state-wise file covers, as its start year (2026 for ``..._2026-27``)."""
    match = GST_FILE_NAME.fullmatch(file_name)
    if match is None or (int(match.group(1)) + 1) % 100 != int(match.group(2)):
        raise _mismatch()
    return int(match.group(1))


def check_archive(data: bytes, max_bytes: int, max_unzipped_bytes: int) -> None:
    """Refuse an oversized body or a zip that would inflate past the cap, before any parse."""
    if len(data) > max_bytes:
        raise CollectorError("response_too_large")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            total = sum(info.file_size for info in archive.infolist())
    except (zipfile.BadZipFile, ValueError, OSError):
        raise CollectorError("parse_error") from None
    if total > max_unzipped_bytes:
        raise CollectorError("unzipped_too_large")


def _read_rows(data: bytes) -> list[tuple[object, ...]]:
    # Imported here so only the GST path pays for openpyxl.
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - any reader failure is a parse error, never a crash
        raise CollectorError("parse_error") from None
    try:
        if not workbook.worksheets:
            raise _mismatch()
        rows: list[tuple[object, ...]] = []
        for index, row in enumerate(workbook.worksheets[0].iter_rows(values_only=True)):
            if index >= _MAX_ROWS or len(row) > _MAX_COLS:
                raise _mismatch()
            rows.append(tuple(row))
        return rows
    except CollectorError:
        raise
    except Exception:  # noqa: BLE001
        raise CollectorError("parse_error") from None
    finally:
        workbook.close()


def _is_blank(cell: object) -> bool:
    return cell is None or (isinstance(cell, str) and not cell.strip())


def _cell_value(cell: object) -> Decimal | None:
    """A Decimal, or ``None`` for a gap (empty or ``-``). Anything else is a layout mismatch."""
    if cell is None:
        return None
    if isinstance(cell, bool):
        raise _mismatch()
    if isinstance(cell, int):
        return Decimal(cell)
    if isinstance(cell, float):
        if not math.isfinite(cell):
            raise _mismatch()
        return Decimal(repr(cell))
    if isinstance(cell, Decimal):
        if not cell.is_finite():
            raise _mismatch()
        return cell
    if isinstance(cell, str) and cell.strip() in ("", "-"):
        return None
    raise _mismatch()


def _month_end(year: int, month: int) -> date:
    first_next = date(year + (month == 12), month % 12 + 1, 1)
    return first_next - timedelta(days=1)


def _header_columns(header: Sequence[object], fy_start: int) -> dict[date, dict[str, int]]:
    months: dict[date, dict[str, int]] = {}
    for column, cell in enumerate(header):
        if column == 0 or _is_blank(cell):
            continue
        if not isinstance(cell, str):
            raise _mismatch()
        match = _HEADER.fullmatch(cell.strip())
        if match is None:
            raise _mismatch()
        month = _MONTHS.get(match["mon"].lower())
        if month is None:
            raise _mismatch()
        year = int(match["year"])
        if len(match["year"]) == 2:
            year += 2000
        if not ((year == fy_start and month >= 4) or (year == fy_start + 1 and month <= 3)):
            raise _mismatch()
        component = match["comp"].upper()
        slot = months.setdefault(_month_end(year, month), {})
        if component in slot:
            raise _mismatch()
        slot[component] = column
    if not months:
        raise _mismatch()
    for slot in months.values():
        if any(component not in slot for component in _COMPONENTS):
            raise _mismatch()
    return dict(sorted(months.items()))


def parse_rows(rows: Sequence[Sequence[object]], fy_start: int) -> ParsedWorkbook:
    """Apply the layout contract to the first worksheet's cell values."""
    marker = any(
        isinstance(cell, str) and "crore" in cell.lower() for row in rows[:5] for cell in row
    )
    if not marker:
        raise CollectorError("units_unknown")
    header_index = next(
        (
            index
            for index, row in enumerate(rows)
            if row and isinstance(row[0], str) and normalise_label(row[0]) in STATE_COLUMN_LABELS
        ),
        None,
    )
    if header_index is None:
        raise _mismatch()
    months = _header_columns(rows[header_index], fy_start)
    values: list[GstValue] = []
    gaps = 0
    seen: set[str] = set()
    for row in rows[header_index + 1 :]:
        if all(_is_blank(cell) for cell in row):
            continue
        label = row[0] if row else None
        if not isinstance(label, str) or not label.strip():
            raise _mismatch()
        name = normalise_label(label)
        if name in IGNORED_ROW_LABELS:
            continue
        if name in GRAND_TOTAL_LABELS:
            entity = NATIONAL
        elif name in STATE_CODES:
            entity = STATE_CODES[name]
        else:
            raise _mismatch()
        if entity in seen:
            raise _mismatch()
        seen.add(entity)
        for month_end, slot in months.items():
            parts: list[Decimal] = []
            complete = True
            for component, column in slot.items():
                value = _cell_value(row[column] if column < len(row) else None)
                if component == "CESS":
                    continue  # validated above, never summed (P-02)
                if value is None:
                    gaps += 1
                    complete = False
                else:
                    parts.append(value)
            if complete:
                values.append(GstValue(entity, month_end, sum(parts, Decimal(0))))
    return ParsedWorkbook(tuple(values), gaps)


def parse_statewise_workbook(
    data: bytes, file_name: str, *, max_bytes: int, max_unzipped_bytes: int
) -> ParsedWorkbook:
    """Size guards, then the ``gst-statewise-1`` contract. Raises :class:`CollectorError`."""
    fy_start = fiscal_start_year(file_name)
    check_archive(data, max_bytes, max_unzipped_bytes)
    return parse_rows(_read_rows(data), fy_start)


# --- availability and vintages ----------------------------------------------------------------


def _series_key(entity: str) -> str:
    return gst_national_key() if entity == NATIONAL else gst_state_key(entity)


def _publication_day(month_end: date) -> date:
    return month_end + timedelta(days=1)


def first_report_at(month_end: date, fetched_at: datetime, backfill: bool) -> datetime:
    """P-03: EOD IST of M+1-01 with ``--backfill``; else EOD IST of max(M+1-01, fetch date)."""
    publication = _publication_day(month_end)
    if backfill:
        return date_eod_ist_utc(publication)
    return date_eod_ist_utc(max(publication, ist_date(fetched_at)))


def restatement_at(month_end: date, fetched_at: datetime) -> datetime:
    """A changed value is known only from the fetch: EOD IST of max(M+1-01, fetch date)."""
    return date_eod_ist_utc(max(_publication_day(month_end), ist_date(fetched_at)))


@dataclass(frozen=True)
class StoredClaim:
    available_at: datetime
    obs_id: int
    value: Decimal


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_VALUE_QUANTUM)


def _latest_at(claims: Sequence[StoredClaim], instant: datetime) -> StoredClaim | None:
    visible = [claim for claim in claims if claim.available_at <= instant]
    return max(visible, key=lambda c: (c.available_at, c.obs_id)) if visible else None


def plan_rows(
    values: Sequence[GstValue],
    existing: dict[tuple[str, date], list[StoredClaim]],
    fetched_at: datetime,
    backfill: bool,
    source_ref: str,
) -> list[ObservationIn]:
    """The rows one file vintage adds, given what is already stored (see the module docstring)."""
    rows: list[ObservationIn] = []
    for item in values:
        key = _series_key(item.entity)
        claims = existing.get((key, item.period_date), [])
        value = _quantize(item.value)
        first_at = first_report_at(item.period_date, fetched_at, backfill)
        current = _latest_at(claims, first_at)
        if current is None:
            at, vintage = first_at, "first_reported"
        elif _quantize(current.value) == value:
            continue
        else:
            at = restatement_at(item.period_date, fetched_at)
            latest = _latest_at(claims, at)
            if latest is not None and _quantize(latest.value) == value:
                continue
            vintage = "restated"
        rows.append(
            ObservationIn(
                series_key=key,
                period_date=item.period_date,
                value=item.value,
                available_at=at,
                availability_basis=RULE_EOD,
                source_ref=source_ref,
                vintage=vintage,
                source_kind=GST_STATISTICS_XLSX,
            )
        )
    return rows


def _stored_claims(
    conn: sa.Connection, keys: Sequence[str]
) -> dict[tuple[str, date], list[StoredClaim]]:
    query = (
        sa.select(
            series.c.series_key,
            observations.c.period_date,
            observations.c.available_at,
            observations.c.obs_id,
            observations.c.value,
        )
        .select_from(observations.join(series, series.c.series_id == observations.c.series_id))
        .where(series.c.series_key.in_(sorted(keys)))
    )
    out: dict[tuple[str, date], list[StoredClaim]] = {}
    for row in conn.execute(query):
        out.setdefault((row.series_key, row.period_date), []).append(
            StoredClaim(row.available_at, int(row.obs_id), Decimal(row.value))
        )
    return out


# --- manual seed manifest -------------------------------------------------------------------


class _ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    source_url: str
    downloaded_at: datetime
    sha256: str

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        match = GST_FILE_NAME.fullmatch(value)
        if match is None or (int(match.group(1)) + 1) % 100 != int(match.group(2)):
            raise ValueError("name must be a state-wise workbook name for one fiscal year")
        return value

    @field_validator("sha256")
    @classmethod
    def _check_sha(cls, value: str) -> str:
        if _SHA256.fullmatch(value) is None:
            raise ValueError("sha256 must be 64 lower-case hex characters")
        return value

    @model_validator(mode="after")
    def _check_url(self) -> _ManifestEntry:
        parts = urlsplit(self.source_url)
        if parts.scheme != "https" or not parts.hostname or parts.query or parts.fragment:
            raise ValueError("source_url must be a plain https URL")
        if not parts.path.endswith("/" + self.name):
            raise ValueError("source_url must end with the file name")
        return self


class _Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["gst-manifest-1"]
    files: tuple[_ManifestEntry, ...] = ()

    @model_validator(mode="after")
    def _check_unique(self) -> _Manifest:
        names = [entry.name for entry in self.files]
        if len(set(names)) != len(names):
            raise ValueError("a file is listed twice")
        return self


def _load_manifest(path: Path) -> _Manifest:
    if not path.is_file():
        raise CollectorError("not_found")
    try:
        raw = tomllib.loads(path.read_bytes().decode("utf-8"))
        return _Manifest.model_validate(raw)
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, ValidationError):
        raise CollectorError("manifest_invalid") from None


def _read_manifest_file(
    directory: Path, entry: _ManifestEntry, config: GstConfig, now: datetime
) -> bytes:
    stamp = entry.downloaded_at
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise CollectorError("manifest_invalid")  # a naive instant cannot be placed in time
    if stamp.astimezone(UTC) > now:
        raise CollectorError("manifest_invalid")  # downloaded in the future of this run
    path = directory / entry.name
    if not path.is_file():
        raise CollectorError("not_found")
    if path.stat().st_size > config.max_response_bytes:
        raise CollectorError("response_too_large")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != entry.sha256:
        raise CollectorError("sha256_mismatch")
    return data


# --- the run --------------------------------------------------------------------------------


@dataclass(frozen=True)
class GstFileResult:
    """One run-log line for one workbook."""

    file: str
    status: str
    rows_written: int
    sha256: str | None
    error: str | None


def _status_for(code: str) -> str:
    return "unavailable" if code in UNAVAILABLE_CODES or code in _REFUSAL_CODES else "failed"


@dataclass(frozen=True)
class _RunMeta:
    clock: Clock
    github_run_id: str | None
    code_git_sha: str | None


def _record_failure(
    engine: sa.Engine,
    name: str,
    code: str,
    digest: str | None,
    started: datetime,
    meta: _RunMeta,
) -> GstFileResult:
    status = _status_for(code)
    with engine.begin() as conn:
        insert_collector_run(
            conn,
            CollectorRunIn(
                source=GST_RUN_SOURCE,
                subject=name,
                status=status,
                rows_written=0,
                started_at=started,
                finished_at=meta.clock(),
                error=code,
                github_run_id=meta.github_run_id,
                code_git_sha=meta.code_git_sha,
            ),
        )
    return GstFileResult(name, status, 0, digest, code)


def _ingest(
    engine: sa.Engine,
    name: str,
    source_url: str,
    data: bytes,
    fetched_at: datetime,
    started: datetime,
    config: GstConfig,
    backfill: bool,
    meta: _RunMeta,
) -> GstFileResult:
    digest = hashlib.sha256(data).hexdigest()
    try:
        parsed = parse_statewise_workbook(
            data,
            name,
            max_bytes=config.max_response_bytes,
            max_unzipped_bytes=config.max_unzipped_bytes,
        )
    except CollectorError as exc:
        return _record_failure(engine, name, exc.code, digest, started, meta)
    except Exception:  # noqa: BLE001 - a parser bug is recorded, never a partial write
        return _record_failure(engine, name, "internal_error", digest, started, meta)
    ingested_at = meta.clock()
    source_ref = f"{source_url}#sha256={digest}"
    keys = sorted({_series_key(item.entity) for item in parsed.values})
    try:
        with engine.begin() as conn:
            rows = plan_rows(
                parsed.values, _stored_claims(conn, keys), fetched_at, backfill, source_ref
            )
            for key in keys:
                ensure_series(conn, key, **series_meta(key))
            count = insert_observations(conn, rows, ingested_at)
            insert_collector_run(
                conn,
                CollectorRunIn(
                    source=GST_RUN_SOURCE,
                    subject=name,
                    status="ok",
                    rows_written=count,
                    started_at=started,
                    finished_at=meta.clock(),
                    github_run_id=meta.github_run_id,
                    code_git_sha=meta.code_git_sha,
                ),
            )
    except StoreError:
        return _record_failure(engine, name, "store_rejected", digest, started, meta)
    return GstFileResult(name, "ok", count, digest, None)


def run_gst(
    engine: sa.Engine,
    plan: SourcesConfig,
    clock: Clock,
    backfill: bool = False,
    from_dir: Path | None = None,
    transport: httpx.BaseTransport | None = None,
    *,
    on_result: Callable[[GstFileResult], None] | None = None,
    github_run_id: str | None = None,
    code_git_sha: str | None = None,
    wait: wait_base | None = None,
) -> list[GstFileResult]:
    """Collect every configured workbook (or every manifest entry under ``from_dir``).

    A database failure propagates to the caller; every source failure is a run row.
    """
    config = plan.gst
    if config is None:
        raise ValueError("the sources config has no [gst] section")
    meta = _RunMeta(clock, github_run_id, code_git_sha)
    results: list[GstFileResult] = []

    def emit(result: GstFileResult) -> None:
        results.append(result)
        if on_result is not None:
            on_result(result)

    if from_dir is not None:
        started = clock()
        try:
            manifest = _load_manifest(from_dir / MANIFEST_NAME)
        except CollectorError as exc:
            emit(_record_failure(engine, MANIFEST_NAME, exc.code, None, started, meta))
            return results
        for entry in manifest.files:
            started = clock()
            try:
                data = _read_manifest_file(from_dir, entry, config, started)
            except CollectorError as exc:
                emit(_record_failure(engine, entry.name, exc.code, None, started, meta))
                continue
            emit(
                _ingest(
                    engine,
                    entry.name,
                    entry.source_url,
                    data,
                    entry.downloaded_at,
                    started,
                    config,
                    backfill,
                    meta,
                )
            )
        return results

    policy = make_policy(plan.http, plan.allowed_hosts, wait)
    with make_client(plan.http, transport) as client:
        gate = RobotsGate(client, policy, plan.http.user_agent)
        for name in config.files:
            started = clock()
            url = config.base_url + name
            try:
                gate.check(url)
                data = fetch(client, policy, url, max_bytes=config.max_response_bytes)
            except CollectorError as exc:
                emit(_record_failure(engine, name, exc.code, None, started, meta))
                continue
            fetched_at = clock()
            emit(_ingest(engine, name, url, data, fetched_at, started, config, backfill, meta))
    return results


__all__ = [
    "GRAND_TOTAL_LABELS",
    "GST_RUN_SOURCE",
    "IGNORED_ROW_LABELS",
    "LAYOUT_CONTRACT",
    "MANIFEST_NAME",
    "MANIFEST_SCHEMA",
    "STATE_CODES",
    "STATE_COLUMN_LABELS",
    "GstFileResult",
    "GstValue",
    "ParsedWorkbook",
    "check_archive",
    "first_report_at",
    "fiscal_start_year",
    "normalise_label",
    "parse_rows",
    "parse_statewise_workbook",
    "plan_rows",
    "restatement_at",
    "run_gst",
]
