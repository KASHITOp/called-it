"""SYNTHETIC, NOT REAL DATA. A made-up store that exists only to prove the backtest harness.

EVERY NUMBER IN THIS MODULE IS INVENTED. NONE OF IT IS REAL REVENUE, REAL GST OR REAL TRENDS
DATA, AND NOTHING BUILT FROM IT MAY EVER BE PRESENTED AS A REAL RESULT. EVERY ``source_ref``
STARTS WITH ``https://example.invalid/SYNTHETIC/``.

Why it exists: the verified revenue seed holds 8 quarters per company, and the baseline needs
Q-8..Q-1, so no historical quarter can be backtested on real data (P-13). The walk-forward
harness is therefore exercised on this deterministic fixture.

What it holds:

- Revenue, series ``rev.consolidated.<TICKER>``: one ``seed_csv`` row per quarter, vintage
  ``first_reported``, basis ``exchange_timestamp``, available at quarter end + 40 days, 17:30
  IST. The first four quarters come from a fixed base table; after that
  ``rev(q) = rev(q-4) x (1 + alpha + beta x gst_yoy(q) + offset(q))``, where ``gst_yoy(q)`` is
  the synthetic national GST YoY of the quarter and ``offset`` a fixed per-quarter table. So a
  model has real signal to find, and the baseline (last year's growth) is sometimes wrong.
- GST, national and per state (``gst.national.total_ex_cess``, ``gst.state.<CODE>...``): one
  ``gst_statistics_xlsx`` row per month, basis ``rule:date_eod_ist``, available at 23:59:59
  IST on the 1st of the next month (P-03). GST starts four quarters before the first revenue
  quarter, so every revenue quarter has a GST YoY.
- No Google Trends rows: Trends is missing in every historical fold by design (P-05).

``synthetic_store`` builds its own in-memory SQLite (``sqlite://``, ``StaticPool``) and loads
the rows through the production writer. There is deliberately no function here that loads
the rows into a caller's engine, so this data can never reach a configured database by way of
this module.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from types import MappingProxyType
from typing import Final

import sqlalchemy as sa
from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.calendar.tz import IST, date_eod_ist_utc
from calledit_data.db.schema import metadata
from calledit_data.series_keys import (
    GST_SOURCE_KIND,
    gst_national_key,
    gst_state_key,
    series_meta,
)
from calledit_data.store.writer import ObservationIn, ensure_series, insert_observations
from sqlalchemy.pool import StaticPool

DATA_KIND: Final = "SYNTHETIC"
SYNTHETIC_REF: Final = "https://example.invalid/SYNTHETIC/"

SYNTHETIC_TICKERS: tuple[str, ...] = ("DMART", "ETERNAL", "TITAN")
# Every state any configured company lists (config/universe.toml gst_states), sorted.
SYNTHETIC_STATES: tuple[str, ...] = ("DL", "GJ", "HR", "KA", "MH", "TG", "TN")

DEFAULT_FIRST = FiscalQuarter.parse("Q1FY22")
DEFAULT_LAST = FiscalQuarter.parse("Q2FY27")

# Revenue rows become public at quarter end + 40 days, 17:30 IST (a made-up filing time).
REVENUE_LAG_DAYS = 40
REVENUE_TIME_IST = time(17, 30)

_CENT = Decimal("0.01")

# Q1..Q4 revenue of the first fiscal year (INR crore, invented).
_REVENUE_BASE: Final = MappingProxyType(
    {
        "DMART": ("8000.00", "9000.00", "11000.00", "9500.00"),
        "ETERNAL": ("900.00", "1100.00", "1300.00", "1250.00"),
        "TITAN": ("6000.00", "7500.00", "9800.00", "7000.00"),
    }
)
# rev growth = alpha + beta x gst_yoy + offset (invented coefficients).
_ALPHA_BETA: Final = MappingProxyType(
    {
        "DMART": ("0.06", "1.0"),
        "ETERNAL": ("0.20", "2.0"),
        "TITAN": ("0.04", "1.5"),
    }
)
_QUARTER_OFFSETS: tuple[str, ...] = (
    "0.030",
    "-0.025",
    "0.010",
    "-0.035",
    "0.020",
    "-0.005",
    "0.035",
    "-0.015",
    "0.005",
    "-0.030",
    "0.025",
)
# National GST of the first twelve months (INR crore, invented), then YoY growth by month.
_GST_BASE: tuple[str, ...] = (
    "140000",
    "135000",
    "138000",
    "142000",
    "140000",
    "145000",
    "150000",
    "148000",
    "152000",
    "155000",
    "150000",
    "160000",
)
_GST_GROWTH: tuple[str, ...] = (
    "0.020",
    "0.180",
    "0.050",
    "0.150",
    "0.010",
    "0.120",
    "0.200",
    "0.040",
    "0.090",
    "0.160",
    "0.000",
    "0.110",
    "0.070",
    "0.030",
    "0.140",
)
_STATE_SHARE: Final = MappingProxyType(
    {
        "DL": "0.04",
        "GJ": "0.07",
        "HR": "0.05",
        "KA": "0.08",
        "MH": "0.16",
        "TG": "0.05",
        "TN": "0.07",
    }
)


@dataclass(frozen=True)
class SyntheticData:
    """The SYNTHETIC rows and the ``ensure_series`` fields of every series they use."""

    rows: tuple[ObservationIn, ...]
    series: MappingProxyType[str, MappingProxyType[str, str]]
    data_kind: str = DATA_KIND


def revenue_key(ticker: str) -> str:
    return f"rev.consolidated.{ticker}"


def revenue_series_meta(ticker: str) -> dict[str, str]:
    """The same series fields the production seed loader uses for ``rev.consolidated.T``."""
    return {
        "source": "seed_csv",
        "metric": "revenue_from_operations_consolidated",
        "entity": ticker,
        "unit": "inr_crore",
        "frequency": "quarterly",
        "collection_mode": "manual_seed",
    }


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _months(first: date, last: date) -> list[date]:
    out: list[date] = []
    year, month = first.year, first.month
    while (year, month) <= (last.year, last.month):
        out.append(_month_end(year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def _publication(month_end: date) -> datetime:
    """P-03: month M is available at ``M+1-01 23:59:59 IST``."""
    return date_eod_ist_utc(month_end + timedelta(days=1))


def _revenue_available(quarter: FiscalQuarter) -> datetime:
    day = quarter.end + timedelta(days=REVENUE_LAG_DAYS)
    return datetime.combine(day, REVENUE_TIME_IST, IST).astimezone(UTC)


def _national_levels(months: list[date]) -> dict[date, Decimal]:
    levels: dict[date, Decimal] = {}
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_EVEN
        for index, month in enumerate(months):
            if index < 12:
                levels[month] = Decimal(_GST_BASE[index])
                continue
            growth = Decimal(_GST_GROWTH[index % len(_GST_GROWTH)])
            prior = levels[months[index - 12]]
            levels[month] = (prior * (1 + growth)).quantize(_CENT, rounding=ROUND_HALF_EVEN)
    return levels


def _quarter_months(quarter: FiscalQuarter) -> tuple[date, ...]:
    start = quarter.start
    return tuple(_month_end(start.year, start.month + k) for k in range(3))


def _gst_yoy(quarter: FiscalQuarter, levels: dict[date, Decimal]) -> Decimal:
    current = sum((levels[m] for m in _quarter_months(quarter)), Decimal(0))
    base = sum(
        (levels[_month_end(m.year - 1, m.month)] for m in _quarter_months(quarter)), Decimal(0)
    )
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_EVEN
        return current / base - 1


def _quarters(first: FiscalQuarter, last: FiscalQuarter) -> list[FiscalQuarter]:
    out: list[FiscalQuarter] = []
    quarter = first
    while quarter <= last:
        out.append(quarter)
        quarter = quarter.shift(1)
    return out


def synthetic_rows(
    first: FiscalQuarter = DEFAULT_FIRST,
    last: FiscalQuarter = DEFAULT_LAST,
    tickers: tuple[str, ...] = SYNTHETIC_TICKERS,
    states: tuple[str, ...] = SYNTHETIC_STATES,
) -> SyntheticData:
    """SYNTHETIC revenue for ``tickers`` over ``first..last`` and GST from four quarters earlier.

    Deterministic: the same arguments always give the same rows.
    """
    if first > last:
        raise ValueError(f"first {first.label} is after last {last.label}")
    unknown = sorted(set(tickers) - set(_REVENUE_BASE))
    if unknown:
        raise ValueError(f"no SYNTHETIC revenue table for {unknown}")
    unknown_states = sorted(set(states) - set(_STATE_SHARE))
    if unknown_states:
        raise ValueError(f"no SYNTHETIC GST share for {unknown_states}")

    months = _months(first.shift(-4).start, last.end)
    national = _national_levels(months)
    rows: list[ObservationIn] = []
    series: dict[str, MappingProxyType[str, str]] = {}

    def gst(key: str, slug: str, month: date, value: Decimal) -> ObservationIn:
        return ObservationIn(
            series_key=key,
            period_date=month,
            value=value,
            available_at=_publication(month),
            availability_basis="rule:date_eod_ist",
            source_ref=f"{SYNTHETIC_REF}gst/{slug}/{month.isoformat()}",
            vintage="first_reported",
            source_kind=GST_SOURCE_KIND,
        )

    nat_key = gst_national_key()
    series[nat_key] = MappingProxyType(series_meta(nat_key))
    rows += [gst(nat_key, "national", m, national[m]) for m in months]
    for code in sorted(states):
        key = gst_state_key(code)
        series[key] = MappingProxyType(series_meta(key))
        share = Decimal(_STATE_SHARE[code])
        rows += [
            gst(key, code, m, (national[m] * share).quantize(_CENT, rounding=ROUND_HALF_EVEN))
            for m in months
        ]

    for ticker in sorted(tickers):
        key = revenue_key(ticker)
        series[key] = MappingProxyType(revenue_series_meta(ticker))
        alpha, beta = (Decimal(v) for v in _ALPHA_BETA[ticker])
        levels: dict[FiscalQuarter, Decimal] = {}
        for index, quarter in enumerate(_quarters(first, last)):
            if index < 4:
                levels[quarter] = Decimal(_REVENUE_BASE[ticker][quarter.q - 1])
            else:
                offset = Decimal(
                    _QUARTER_OFFSETS[(quarter.fy * 4 + quarter.q) % len(_QUARTER_OFFSETS)]
                )
                with localcontext() as ctx:
                    ctx.prec = 28
                    ctx.rounding = ROUND_HALF_EVEN
                    growth = alpha + beta * _gst_yoy(quarter, national) + offset
                    levels[quarter] = (levels[quarter.shift(-4)] * (1 + growth)).quantize(
                        _CENT, rounding=ROUND_HALF_EVEN
                    )
            rows.append(
                ObservationIn(
                    series_key=key,
                    period_date=quarter.end,
                    value=levels[quarter],
                    available_at=_revenue_available(quarter),
                    availability_basis="exchange_timestamp",
                    source_ref=f"{SYNTHETIC_REF}revenue/{ticker}/{quarter.label}",
                    vintage="first_reported",
                    source_kind="seed_csv",
                )
            )
    return SyntheticData(rows=tuple(rows), series=MappingProxyType(series))


def synthetic_store(
    ingested_at: datetime,
    first: FiscalQuarter = DEFAULT_FIRST,
    last: FiscalQuarter = DEFAULT_LAST,
    tickers: tuple[str, ...] = SYNTHETIC_TICKERS,
) -> sa.Engine:
    """A NEW in-memory SQLite store holding only SYNTHETIC rows; never a configured database."""
    engine = sa.create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    metadata.create_all(engine)
    data = synthetic_rows(first, last, tickers)
    with engine.begin() as conn:
        for key in sorted(data.series):
            ensure_series(conn, key, **data.series[key])
        insert_observations(conn, data.rows, ingested_at)
    return engine


__all__ = [
    "DATA_KIND",
    "SYNTHETIC_REF",
    "SYNTHETIC_STATES",
    "SYNTHETIC_TICKERS",
    "SyntheticData",
    "revenue_key",
    "revenue_series_meta",
    "synthetic_rows",
    "synthetic_store",
]
