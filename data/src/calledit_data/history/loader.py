"""Loader for ``data/history/quarterly_revenue_history.csv`` (Phase 3 history, owner-verified).

One CSV row is one quarter's consolidated "Revenue from operations", in INR crore, as printed in
an official results filing, with the PDF that was downloaded (``sha256``), the page it is on and
the instant it became public (``available_at``, UTC).

Rules the parser enforces (every violation is reported as ``(row, column, reason)`` and nothing
is written when any exists; the header is row 1):

- official company or filing sources only: no exchange scraping hosts, no aggregators;
- ``available_at`` is strictly after the quarter end and equals the documented rule
  (``rule:date_eod_ist``: the filing date at 23:59:59 IST, the late bound, because no exchange
  dissemination time is printed in the PDFs);
- one ``first_reported`` row per (ticker, quarter), never overwritten; a later filing that
  restates a quarter is a separate ``restated`` row with its own, later ``available_at``;
- ``verified`` is ``N`` until the owner has checked the number against the PDF. The store loader
  refuses unverified rows unless the caller says ``allow_unverified=True``, and unverified rows
  are stored with source kind ``seed_csv_unverified`` so the baseline can never mistake them for
  verified ones (D-22).

Reads go through ``PointInTimeReader`` like every other series; this module only writes.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

import sqlalchemy as sa

from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.calendar.tz import date_eod_ist_utc
from calledit_data.store.writer import ObservationIn, ensure_series, insert_observations

HISTORY_CSV = Path("data/history/quarterly_revenue_history.csv")

COLUMNS: tuple[str, ...] = (
    "ticker",
    "fiscal_quarter",
    "revenue_from_operations_cr",
    "source_url",
    "source_doc",
    "pdf_page",
    "available_at",
    "retrieved_at",
    "sha256",
    "verified",
    "verified_by",
    "vintage",
    "period_end",
    "results_date",
    "available_at_basis",
    "printed_value",
    "printed_unit",
    "printed_label",
    "notes",
)

SERIES_PREFIX = "rev.consolidated."
VINTAGES = ("first_reported", "restated")
BASIS = "rule:date_eod_ist"
FORBIDDEN_HOST_PARTS = ("nseindia", "bseindia", "screener.in", "moneycontrol", "tickertape")

_REVENUE = re.compile(r"(0|[1-9][0-9]{0,11})\.[0-9]{2}", re.ASCII)
_SHA = re.compile(r"[0-9a-f]{64}", re.ASCII)
_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", re.ASCII)
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", re.ASCII)


class HistoryError(ValueError):
    """The history CSV is invalid, or a refused load was attempted."""

    def __init__(self, errors: list[tuple[int, str, str]] | str) -> None:
        if isinstance(errors, str):
            self.errors: list[tuple[int, str, str]] = []
            super().__init__(errors)
        else:
            self.errors = errors
            super().__init__(
                "; ".join(f"row {r}, column {c}: {why}" for r, c, why in errors[:12])
                + (f" (+{len(errors) - 12} more)" if len(errors) > 12 else "")
            )


@dataclass(frozen=True)
class HistoryRow:
    row: int
    ticker: str
    fiscal_quarter: str
    value: Decimal
    source_url: str
    source_doc: str
    pdf_page: int
    available_at: datetime
    retrieved_at: datetime
    sha256: str
    verified: str
    vintage: str
    period_end: date

    @property
    def source_ref(self) -> str:
        return f"{self.source_url}#p{self.pdf_page}"


def _stamp(raw: str) -> datetime | None:
    if _STAMP.fullmatch(raw) is None:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def parse_history_csv(
    path: Path, *, tickers: frozenset[str] | None = None, today: date | None = None
) -> list[HistoryRow]:
    """Parse and fully validate ``path``; raise ``HistoryError`` listing every problem."""
    text = path.read_bytes().decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if tuple(reader.fieldnames or ()) != COLUMNS:
        raise HistoryError([(1, "header", f"must be exactly: {','.join(COLUMNS)}")])
    errors: list[tuple[int, str, str]] = []
    rows: list[HistoryRow] = []
    for number, rec in enumerate(reader, start=2):
        if not any((v or "").strip() for v in rec.values()):
            continue
        before = len(errors)

        def bad(col: str, why: str, number: int = number) -> None:
            errors.append((number, col, why))

        get = lambda c, rec=rec: rec.get(c) or ""
        ticker = get("ticker")
        if tickers is not None and ticker not in tickers:
            bad("ticker", f"unknown ticker {ticker!r}")
        quarter: FiscalQuarter | None = None
        try:
            quarter = FiscalQuarter.parse(get("fiscal_quarter"))
            if quarter.label != get("fiscal_quarter"):
                bad("fiscal_quarter", f"must be written canonically as {quarter.label}")
                quarter = None
        except ValueError:
            bad("fiscal_quarter", "not a fiscal quarter label")
        value: Decimal | None = None
        if _REVENUE.fullmatch(get("revenue_from_operations_cr")) is None:
            bad("revenue_from_operations_cr", "INR crore with exactly 2 decimals, no separators")
        else:
            value = Decimal(get("revenue_from_operations_cr"))
            if value <= 0:
                bad("revenue_from_operations_cr", "must be positive")
        url = get("source_url")
        split = urlsplit(url)
        if split.scheme != "https" or not split.hostname or " " in url or "#" in url:
            bad("source_url", "must be an https URL without spaces or a fragment")
        elif any(part in split.hostname for part in FORBIDDEN_HOST_PARTS):
            bad(
                "source_url", f"host {split.hostname} is not an allowed source (official PDFs only)"
            )
        if not get("source_doc").endswith(".pdf"):
            bad("source_doc", "must be the cached PDF file name")
        if not get("pdf_page").isdigit() or int(get("pdf_page")) < 1:
            bad("pdf_page", "must be a positive page number")
        if _SHA.fullmatch(get("sha256")) is None:
            bad("sha256", "must be 64 lower-case hex characters")
        if get("verified") not in ("Y", "N"):
            bad("verified", "must be Y or N")
        elif get("verified") == "Y" and not get("verified_by").strip():
            bad("verified_by", "a verified row must say who or what verified it")
        if get("vintage") not in VINTAGES:
            bad("vintage", "must be first_reported or restated")
        available = _stamp(get("available_at"))
        if available is None:
            bad("available_at", "must be UTC, YYYY-MM-DDTHH:MM:SSZ")
        retrieved = _stamp(get("retrieved_at"))
        if retrieved is None:
            bad("retrieved_at", "must be UTC, YYYY-MM-DDTHH:MM:SSZ")
        period_end: date | None = None
        if _DATE.fullmatch(get("period_end")) is None:
            bad("period_end", "must be YYYY-MM-DD")
        else:
            period_end = date.fromisoformat(get("period_end"))
            if quarter is not None and period_end != quarter.end:
                bad("period_end", f"must equal the quarter end {quarter.end.isoformat()}")
        if get("available_at_basis") != BASIS:
            bad("available_at_basis", f"must be {BASIS}")
        elif _DATE.fullmatch(get("results_date")) is None:
            bad("results_date", "must be YYYY-MM-DD")
        elif available is not None:
            expected = date_eod_ist_utc(date.fromisoformat(get("results_date")))
            if available != expected:
                bad(
                    "available_at",
                    f"must be {expected:%Y-%m-%dT%H:%M:%SZ} (results_date 23:59:59 IST)",
                )
        if available is not None and period_end is not None and available.date() <= period_end:
            bad("available_at", "must fall after the quarter end")
        if available is not None and today is not None and available.date() > today:
            bad("available_at", "is in the future")
        if len(errors) == before and quarter and value is not None and available and retrieved:
            assert period_end is not None
            rows.append(
                HistoryRow(
                    row=number,
                    ticker=ticker,
                    fiscal_quarter=quarter.label,
                    value=value,
                    source_url=url,
                    source_doc=get("source_doc"),
                    pdf_page=int(get("pdf_page")),
                    available_at=available,
                    retrieved_at=retrieved,
                    sha256=get("sha256"),
                    verified=get("verified"),
                    vintage=get("vintage"),
                    period_end=period_end,
                )
            )
    errors.extend(_cross_row(rows))
    if errors:
        raise HistoryError(errors)
    return rows


def _cross_row(rows: list[HistoryRow]) -> list[tuple[int, str, str]]:
    """First-reported rows are unique per quarter; a restatement comes later and has an anchor."""
    errors: list[tuple[int, str, str]] = []
    first: dict[tuple[str, str], HistoryRow] = {}
    for row in rows:
        if row.vintage == "first_reported":
            key = (row.ticker, row.fiscal_quarter)
            if key in first:
                errors.append((row.row, "vintage", f"second first_reported row for {key}"))
            first[key] = row
    for row in rows:
        if row.vintage == "restated":
            anchor = first.get((row.ticker, row.fiscal_quarter))
            if anchor is None:
                errors.append((row.row, "vintage", "restated row without a first_reported row"))
            elif row.available_at <= anchor.available_at:
                errors.append(
                    (row.row, "available_at", "a restatement must be filed after the first report")
                )
    return errors


def history_observations(
    rows: list[HistoryRow], *, allow_unverified: bool = False
) -> list[ObservationIn]:
    """The store rows for ``rows``; unverified rows are refused unless explicitly allowed."""
    unverified = [r.row for r in rows if r.verified != "Y"]
    if unverified and not allow_unverified:
        raise HistoryError(
            f"{len(unverified)} unverified row(s) (rows {unverified[:8]}...): the owner flips "
            "verified to Y after checking each number against its PDF"
        )
    return [
        ObservationIn(
            series_key=SERIES_PREFIX + r.ticker,
            period_date=r.period_end,
            value=r.value,
            available_at=r.available_at,
            availability_basis=BASIS,
            source_ref=r.source_ref,
            vintage=r.vintage,
            source_kind="seed_csv" if r.verified == "Y" else "seed_csv_unverified",
        )
        for r in rows
    ]


def load_history(
    engine: sa.Engine,
    path: Path,
    *,
    now: datetime,
    allow_unverified: bool = False,
    tickers: frozenset[str] | None = None,
) -> int:
    """Validate ``path`` and insert its observations in one transaction; return the count."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise HistoryError("now must be tz-aware")
    rows = parse_history_csv(path, tickers=tickers, today=now.astimezone(UTC).date())
    observations = history_observations(rows, allow_unverified=allow_unverified)
    with engine.begin() as conn:
        for ticker in sorted({r.ticker for r in rows}):
            ensure_series(
                conn,
                SERIES_PREFIX + ticker,
                source="seed_csv",
                metric="revenue_from_operations_consolidated",
                entity=ticker,
                unit="inr_crore",
                frequency="quarterly",
                collection_mode="manual_seed",
            )
        return insert_observations(conn, observations, now.astimezone(UTC))
