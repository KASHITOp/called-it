"""First-reported actuals and the grading of ledger calls against them (PREREGISTRATION 3, 8, 9).

Grades are derived, never stored: the ledger holds only rules, prediction and gap records. This
module reads three owner-kept CSV files in ``data/actuals/`` and the public ``ledger.jsonl``:

- ``actuals.csv``: one first-reported figure per company and quarter. Only rows marked
  ``verified = Y`` are ever graded.
- ``restatements.csv``: the same columns, for a figure the company changed later. Shown next to
  the grade, and never used to grade.
- ``reveals.csv``: only needed when a number became public BEFORE a lock. It voids the locks made
  at or after that instant, as section 8 requires.

An unverified row is refused and stays ungraded. A row marked verified that is wrong in any way
raises ``ActualsError`` with every problem listed, so a bad row can never print a wrong grade.

Which lock is graded is decided by ``nowcaster.official.derive`` and nothing else. Pure apart from
reading the named files: no clock, no network, no writes.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from urllib.parse import urlsplit

from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.calendar.reveal import earliest_plausible_reveal
from calledit_data.calendar.tz import IST, date_eod_ist_utc, date_start_ist_utc

from nowcaster.grading import Grade, grade
from nowcaster.official import LedgerRecord, OfficialCall, derive

ACTUALS_FILE = "data/actuals/actuals.csv"
RESTATEMENTS_FILE = "data/actuals/restatements.csv"
REVEALS_FILE = "data/actuals/reveals.csv"

ACTUALS_FIELDS = (
    "ticker",
    "fiscal_quarter",
    "revenue_from_operations_cr",
    "source_url",
    "source_doc",
    "pdf_page",
    "printed_label",
    "available_at",
    "sha256",
    "verified",
    "verified_by",
)
REVEALS_FIELDS = (
    "ticker",
    "fiscal_quarter",
    "revealed_at",
    "what",
    "source_url",
    "verified",
    "verified_by",
)

CALLED_IT = "CALLED IT"
MISSED = "MISSED"
NO_OFFICIAL_CALL = "NO OFFICIAL CALL"

FLAG_BEFORE_EPR = "revealed_before_earliest_plausible_reveal"
FLAG_LATE = "available_at_more_than_75_days_after_quarter_end"

# Printed units and how many of them make one crore.
UNITS_PER_CRORE = {"crore": Decimal(1), "million": Decimal(10), "lakh": Decimal(100)}
# Titan prints two lines and no subtotal; every other company prints the one line.
TITAN = "TITAN"
TITAN_LINES = ("sale of products", "other operating revenue")
ONE_LINE = "revenue from operations"
NEVER_LABELS = ("total income", "adjusted")
# Aggregators re-key numbers. The source has to be the filing itself.
AGGREGATOR_HOSTS = ("screener.in", "moneycontrol", "tickertape", "trendlyne", "google")

_CENT = Decimal("0.01")
_MONEY_RE = re.compile(r"[0-9]+\.[0-9]{2}", re.ASCII)
_SHA_RE = re.compile(r"[0-9a-f]{64}", re.ASCII)
_PAGE_RE = re.compile(r"[1-9][0-9]{0,3}", re.ASCII)
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", re.ASCII)
_STAMP_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2})?(Z|\+05:30)", re.ASCII
)
_LABEL_RE = re.compile(r"(?P<lines>.+) \[INR (?P<unit>[a-z]+)\]", re.ASCII)
_LINE_RE = re.compile(r"(?P<label>[^=]*[^=\s]) = (?P<amount>[0-9][0-9,]*(\.[0-9]+)?)", re.ASCII)
_VOID_RE = re.compile(r"(VOID|invalid) seq=([0-9]+):")


class ActualsError(ValueError):
    """A verified row cannot be used. ``problems`` lists every reason; nothing is graded."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("actuals refused:\n" + "\n".join(f"- {p}" for p in self.problems))


@dataclass(frozen=True)
class Actual:
    """One checked figure, in INR crore, with the bounds of when it became public (UTC)."""

    ticker: str
    quarter: FiscalQuarter
    revenue_cr: Decimal
    source_url: str
    source_doc: str
    pdf_page: int
    printed_label: str
    available_at: datetime
    revealed_at: datetime
    sha256: str
    verified_by: str
    file: str
    row: int

    @property
    def key(self) -> tuple[str, str]:
        return (self.ticker, self.quarter.label)


@dataclass(frozen=True)
class Reveal:
    """A declared earlier reveal: the instant the number was first public (UTC, early bound)."""

    ticker: str
    quarter: FiscalQuarter
    revealed_at: datetime
    what: str
    source_url: str
    file: str
    row: int

    @property
    def key(self) -> tuple[str, str]:
        return (self.ticker, self.quarter.label)


@dataclass(frozen=True)
class ActualsBook:
    """Everything usable, plus the plain reasons for every row that is not."""

    actuals: tuple[Actual, ...] = ()
    restatements: tuple[Actual, ...] = ()
    reveals: tuple[Reveal, ...] = ()
    refused: tuple[str, ...] = ()


@dataclass(frozen=True)
class LockGrade:
    """One ledger record in the convergence history. Only ``official`` counts in the headline."""

    record: LedgerRecord
    status: str  # "official", "earlier", "VOID", "invalid" or "gap"
    grade: Grade | None


@dataclass(frozen=True)
class GradedCall:
    actual: Actual
    call: OfficialCall
    verdict: str
    grade: Grade | None
    inside_interval: bool | None
    beat_baseline: bool | None
    history: tuple[LockGrade, ...]
    flags: tuple[str, ...] = ()
    restatements: tuple[Actual, ...] = field(default_factory=tuple)

    @property
    def key(self) -> tuple[str, str]:
        return self.actual.key


# --- parsing -------------------------------------------------------------------------------


def parse_public_time(value: str) -> tuple[datetime, datetime]:
    """``(available_at, revealed_at)`` in UTC for a date or an exact time stamp.

    A bare date (or D 23:59:59 IST, the same thing written out) is available at the end of day D
    and, for deadlines, counts as revealed at the start of day D. An exact stamp is both.
    """
    if _DATE_RE.fullmatch(value):
        day = date.fromisoformat(value)
        return date_eod_ist_utc(day), date_start_ist_utc(day)
    if not _STAMP_RE.fullmatch(value):
        raise ValueError(
            "must be a date like 2027-01-09, or a time like 2027-01-09T19:42:00+05:30 (or ...Z)"
        )
    instant = datetime.fromisoformat(value).astimezone(UTC)
    local = instant.astimezone(IST)
    if local.time() == time(23, 59, 59):
        return instant, date_start_ist_utc(local.date())
    return instant, instant


def printed_total_cr(ticker: str, printed_label: str) -> Decimal:
    """Recompute INR crore from the lines as printed in the filing.

    ``Revenue from operations = 163150 [INR million]`` is 16315.00.
    ``Sale of products/services = 24915 + Other operating revenues = 501 [INR crore]`` is 25416.00.
    """
    match = _LABEL_RE.fullmatch(printed_label)
    if match is None:
        raise ValueError(
            "printed_label must look like 'Revenue from operations = 18100.88 [INR crore]'"
        )
    unit = match["unit"]
    if unit not in UNITS_PER_CRORE:
        raise ValueError(f"unknown unit {unit!r}; use {', '.join(UNITS_PER_CRORE)}")
    labels: list[str] = []
    total = Decimal(0)
    for part in match["lines"].split(" + "):
        line = _LINE_RE.fullmatch(part)
        if line is None:
            raise ValueError(f"cannot read the printed line {part!r}; write 'label = amount'")
        labels.append(line["label"].lower())
        total += Decimal(line["amount"].replace(",", ""))
    for label in labels:
        for never in NEVER_LABELS:
            if never in label:
                raise ValueError(f"{label!r} is never the target; use revenue from operations")
    if ticker == TITAN:
        if len(labels) != 2 or not all(
            sum(want in label for label in labels) == 1 for want in TITAN_LINES
        ):
            raise ValueError(
                "Titan needs exactly two lines: 'Sale of products/services' and "
                "'Other operating revenues'"
            )
    elif len(labels) != 1 or ONE_LINE not in labels[0]:
        raise ValueError("needs exactly one line, 'Revenue from operations'")
    return (total / UNITS_PER_CRORE[unit]).quantize(_CENT, rounding=ROUND_HALF_EVEN)


def _https_problem(url: str) -> str | None:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or "." not in host or any(c.isspace() for c in url):
        return "source_url must be a full https:// link to the filing"
    if any(bad in host for bad in AGGREGATOR_HOSTS):
        return f"source_url must be the company or exchange filing, not {host}"
    return None


def _rows(blob: bytes, fields: Sequence[str], file: str) -> list[tuple[int, dict[str, str]]]:
    reader = csv.DictReader(io.StringIO(blob.decode("utf-8-sig"), newline=""), strict=True)
    try:
        if tuple(reader.fieldnames or ()) != tuple(fields):
            raise ActualsError([f"{file}: header must be exactly {','.join(fields)}"])
        out = []
        for number, row in enumerate(reader, start=2):
            if None in row or None in row.values():
                raise ActualsError(
                    [f"{file} row {number}: needs exactly {len(fields)} columns (quote commas)"]
                )
            out.append((number, {k: v.strip() for k, v in row.items()}))
    except csv.Error as exc:
        raise ActualsError([f"{file}: not a readable CSV ({exc})"]) from None
    return out


class _Problems(list):
    def attempt(self, column: str, fn, *args):
        """Run ``fn``; on ``ValueError`` note the column and return ``None``."""
        try:
            return fn(*args)
        except ValueError as exc:
            self.append(f"{column}: {exc}")
            return None


def _identity(row: Mapping[str, str], tickers: Iterable[str], bad: _Problems):
    if row["ticker"] not in tickers:
        bad.append(f"ticker: {row['ticker']!r} is not an enabled company")
    quarter = bad.attempt("fiscal_quarter", FiscalQuarter.parse, row["fiscal_quarter"])
    if quarter is not None and quarter.label != row["fiscal_quarter"]:
        bad.append(f"fiscal_quarter: write it as {quarter.label}")
    if row["verified"] == "Y" and not row["verified_by"]:
        bad.append("verified_by: say who checked it")
    url_problem = _https_problem(row["source_url"])
    if url_problem:
        bad.append(url_problem)
    return quarter


def _actual(row: Mapping[str, str], tickers: Iterable[str], file: str, number: int):
    bad = _Problems()
    quarter = _identity(row, tickers, bad)
    revenue = None
    if not _MONEY_RE.fullmatch(row["revenue_from_operations_cr"]):
        bad.append("revenue_from_operations_cr: digits with exactly 2 decimals, no commas")
    else:
        revenue = Decimal(row["revenue_from_operations_cr"])
        if revenue <= 0:
            bad.append("revenue_from_operations_cr: must be above zero")
    printed = bad.attempt("printed_label", printed_total_cr, row["ticker"], row["printed_label"])
    if printed is not None and revenue is not None and printed != revenue:
        bad.append(
            f"revenue_from_operations_cr is {revenue} but the printed lines come to {printed}"
        )
    if not row["source_doc"].lower().endswith(".pdf"):
        bad.append("source_doc: the PDF's file name, ending in .pdf")
    if not _PAGE_RE.fullmatch(row["pdf_page"]):
        bad.append("pdf_page: the PDF page as a plain number")
    if not _SHA_RE.fullmatch(row["sha256"]):
        bad.append("sha256: 64 lowercase hex characters")
    times = bad.attempt("available_at", parse_public_time, row["available_at"])
    if times is not None and quarter is not None and times[1] <= date_eod_ist_utc(quarter.end):
        bad.append(f"available_at: on or before the quarter's last day ({quarter.end})")
    if bad:
        return None, bad
    return (
        Actual(
            ticker=row["ticker"],
            quarter=quarter,
            revenue_cr=revenue,
            source_url=row["source_url"],
            source_doc=row["source_doc"],
            pdf_page=int(row["pdf_page"]),
            printed_label=row["printed_label"],
            available_at=times[0],
            revealed_at=times[1],
            sha256=row["sha256"],
            verified_by=row["verified_by"],
            file=file,
            row=number,
        ),
        bad,
    )


def _reveal(row: Mapping[str, str], tickers: Iterable[str], file: str, number: int):
    bad = _Problems()
    quarter = _identity(row, tickers, bad)
    if not row["what"]:
        bad.append("what: say what became public")
    times = bad.attempt("revealed_at", parse_public_time, row["revealed_at"])
    if times is not None and quarter is not None and times[1] < quarter.period_start_utc:
        bad.append("revealed_at: before the quarter began")
    if bad:
        return None, bad
    return (
        Reveal(
            ticker=row["ticker"],
            quarter=quarter,
            revealed_at=times[1],
            what=row["what"],
            source_url=row["source_url"],
            file=file,
            row=number,
        ),
        bad,
    )


def load_actuals(root: Path, tickers: Iterable[str]) -> ActualsBook:
    """Read and check the three files under ``root``.

    Unverified rows go to ``refused`` with their reasons. Any problem in a row marked ``Y`` (or a
    ``verified`` value other than Y or N, or a duplicate) raises ``ActualsError``.
    """
    known = tuple(tickers)
    fatal: list[str] = []
    refused: list[str] = []

    def read(file: str, fields: Sequence[str], parse) -> list:
        good = []
        for number, row in _rows((Path(root) / file).read_bytes(), fields, file):
            where = f"{file} row {number} ({row['ticker']} {row['fiscal_quarter']})"
            item, bad = parse(row, known, file, number)
            if row["verified"] == "N":
                refused.append(f"{where}: unverified, so not graded")
                refused.extend(f"{where}: {b}" for b in bad)
            elif row["verified"] != "Y":
                fatal.append(f"{where}: verified must be Y or N")
            elif bad:
                fatal.extend(f"{where}: {b}" for b in bad)
            else:
                good.append(item)
        return good

    actuals = read(ACTUALS_FILE, ACTUALS_FIELDS, _actual)
    restatements = read(RESTATEMENTS_FILE, ACTUALS_FIELDS, _actual)
    reveals = read(REVEALS_FILE, REVEALS_FIELDS, _reveal)

    first: dict[tuple[str, str], Actual] = {}
    for item in actuals:
        if item.key in first:
            fatal.append(
                f"{item.file} row {item.row}: {' '.join(item.key)} already has a first-reported "
                f"figure in row {first[item.key].row}; a later figure goes in {RESTATEMENTS_FILE}"
            )
        else:
            first[item.key] = item
    for item in restatements:
        base = first.get(item.key)
        if base is None:
            fatal.append(f"{item.file} row {item.row}: no verified first-reported row to restate")
        elif item.available_at <= base.available_at:
            fatal.append(f"{item.file} row {item.row}: not later than the first-reported figure")
    if fatal:
        raise ActualsError(fatal)
    return ActualsBook(tuple(actuals), tuple(restatements), tuple(reveals), tuple(refused))


# --- grading -------------------------------------------------------------------------------


def is_baseline(record: LedgerRecord) -> bool:
    return record.payload["model_version"].startswith("baseline-")


def _point(record: LedgerRecord, name: str = "point_inr_cr") -> Decimal:
    return Decimal(record.payload[name])


def _inside(record: LedgerRecord, actual: Decimal) -> bool | None:
    """Inside the 80% interval. N/A for the baseline; a model with no interval is not inside."""
    if is_baseline(record):
        return None
    lo, hi = record.payload["lo80_inr_cr"], record.payload["hi80_inr_cr"]
    if "none" in (lo, hi):
        return False
    return Decimal(lo) <= actual <= Decimal(hi)


def _history(
    records: Sequence[LedgerRecord], call: OfficialCall, actual: Decimal
) -> tuple[LockGrade, ...]:
    excluded = {int(m[2]): m[1] for note in call.notes if (m := _VOID_RE.match(note))}
    out = []
    for record in records:
        payload = record.payload
        if (payload.get("ticker"), payload.get("fiscal_quarter")) != (call.ticker, call.quarter):
            continue
        if payload["record_kind"] == "gap":
            out.append(LockGrade(record, "gap", None))
        elif payload["record_kind"] == "prediction":
            status = excluded.get(record.seq, "earlier")
            if call.official is not None and record.seq == call.official.seq:
                status = "official"
            out.append(LockGrade(record, status, grade(_point(record), actual)))
    return tuple(out)


def grade_book(
    records: Sequence[LedgerRecord], book: ActualsBook, reveal_offsets: Mapping[str, int]
) -> tuple[GradedCall, ...]:
    """Grade every verified actual against its official call, in file order.

    ``reveal_offsets`` maps a ticker to its ``reveal_offset_days``. Raises ``ActualsError`` for an
    actual that became public at or before the official lock without a declared reveal: that is
    either a wrong date, or an early reveal that must void locks, and it is never guessed.
    """
    declared: dict[tuple[str, str], datetime] = {}
    for item in book.reveals:
        declared[item.key] = min(item.revealed_at, declared.get(item.key, item.revealed_at))
    problems: list[str] = []
    graded: list[GradedCall] = []
    for actual in book.actuals:
        early = declared.get(actual.key)
        (call,) = derive(records, [actual.ticker], actual.quarter, {actual.ticker: early})
        official = call.official
        if official is not None:
            locked = datetime.fromisoformat(official.payload["locked_at"])
            if actual.revealed_at <= locked:
                problems.append(
                    f"{actual.file} row {actual.row} ({' '.join(actual.key)}): available_at is not "
                    f"after the official lock (seq {official.seq}, {official.payload['locked_at']}). "
                    f"Check the date. If the number really was public first, add it to {REVEALS_FILE}"
                )
                continue
        flags = []
        revealed = min(actual.revealed_at, early or actual.revealed_at)
        if revealed < earliest_plausible_reveal(actual.quarter, reveal_offsets[actual.ticker]):
            flags.append(FLAG_BEFORE_EPR)
        if actual.available_at > date_eod_ist_utc(actual.quarter.end + timedelta(days=75)):
            flags.append(FLAG_LATE)
        result = inside = beat = None
        verdict = NO_OFFICIAL_CALL
        if official is not None:
            result = grade(_point(official), actual.revenue_cr)
            inside = _inside(official, actual.revenue_cr)
            verdict = CALLED_IT if result.called_it and inside is not False else MISSED
            if not is_baseline(official):
                base = grade(_point(official, "baseline_inr_cr"), actual.revenue_cr)
                beat = result.abs_error < base.abs_error
        graded.append(
            GradedCall(
                actual=actual,
                call=call,
                verdict=verdict,
                grade=result,
                inside_interval=inside,
                beat_baseline=beat,
                history=_history(records, call, actual.revenue_cr),
                flags=tuple(flags),
                restatements=tuple(r for r in book.restatements if r.key == actual.key),
            )
        )
    if problems:
        raise ActualsError(problems)
    return tuple(graded)
