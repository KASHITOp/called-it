"""Plant GST and Google Trends rows for the feature-builder tests.

Every value written here is SYNTHETIC test data, never real GST or Trends history. Every
``source_ref`` lives under ``https://example.invalid/SYNTHETIC/``. Rows go in through the
production writer (``ensure_series`` with ``series_meta``, then ``insert_observations``), so
each one is validated exactly as a collector's row would be; counts use Core selects, so the
Postgres scratch schema applies.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal

import sqlalchemy as sa
from calledit_data.calendar.tz import date_eod_ist_utc
from calledit_data.db.schema import observations, series
from calledit_data.series_keys import (
    GST_SOURCE_KIND,
    TRENDS_SOURCE_KIND,
    gst_national_key,
    gst_state_key,
    series_meta,
    trends_key,
)
from calledit_data.store.writer import ObservationIn, ensure_series, insert_observations

SYNTHETIC_REF = "https://example.invalid/SYNTHETIC/"
RULE_EOD = "rule:date_eod_ist"
EXPORT_TIME = "export_time"
NATIONAL = gst_national_key()


def month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def publication_at(period: date) -> datetime:
    """P-03: month M is available at ``M+1-01 23:59:59 IST``."""
    first_next = (period.replace(day=1) + timedelta(days=32)).replace(day=1)
    return date_eod_ist_utc(first_next)


def months(start: tuple[int, int], end: tuple[int, int]) -> list[date]:
    """Month-end dates from ``start`` to ``end`` inclusive, as (year, month) pairs."""
    out: list[date] = []
    year, month = start
    while (year, month) <= end:
        out.append(month_end(year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def gst_row(
    key: str,
    period: date,
    value: Decimal | str | int,
    *,
    available_at: datetime | None = None,
    vintage: str = "first_reported",
    ref: str = "base",
) -> ObservationIn:
    return ObservationIn(
        series_key=key,
        period_date=period,
        value=Decimal(value),
        available_at=publication_at(period) if available_at is None else available_at,
        availability_basis=RULE_EOD,
        source_ref=f"{SYNTHETIC_REF}gst/{ref}#sha256={'0' * 64}",
        vintage=vintage,
        source_kind=GST_SOURCE_KIND,
    )


def national_row(period: date, value: Decimal | str | int, **kwargs: object) -> ObservationIn:
    return gst_row(NATIONAL, period, value, **kwargs)  # type: ignore[arg-type]


def state_row(
    code: str, period: date, value: Decimal | str | int, **kwargs: object
) -> ObservationIn:
    return gst_row(gst_state_key(code), period, value, **kwargs)  # type: ignore[arg-type]


def trends_rows(
    term: str,
    weeks: Iterable[tuple[date, Decimal | str | int]],
    exported_at: datetime,
    ref: str,
) -> list[ObservationIn]:
    """One export of ``term``: every row available at ``exported_at`` (P-05)."""
    return [
        ObservationIn(
            series_key=trends_key(term),
            period_date=week,
            value=Decimal(value),
            available_at=exported_at,
            availability_basis=EXPORT_TIME,
            source_ref=f"{SYNTHETIC_REF}trends/{ref}#sha256={'0' * 64}",
            vintage="first_reported",
            source_kind=TRENDS_SOURCE_KIND,
        )
        for week, value in weeks
    ]


def plant(
    engine: sa.Engine, rows: Sequence[ObservationIn], ingested_at: datetime | None = None
) -> None:
    """Insert ``rows`` in one transaction. ``ingested_at=None`` stamps each at its availability."""
    with engine.begin() as conn:
        for key in sorted({row.series_key for row in rows}):
            ensure_series(conn, key, **series_meta(key))
        for row in rows:
            insert_observations(
                conn, [row], row.available_at if ingested_at is None else ingested_at
            )


def count_rows(engine: sa.Engine, series_key: str) -> int:
    """Raw row count of a series, ignoring any reader."""
    query = (
        sa.select(sa.func.count())
        .select_from(observations.join(series, observations.c.series_id == series.c.series_id))
        .where(series.c.series_key == series_key)
    )
    with engine.connect() as conn:
        return int(conn.execute(query).scalar_one())


def obs_ids_with_ref(engine: sa.Engine, fragment: str) -> set[int]:
    """Ids of every stored row whose ``source_ref`` contains ``fragment``, ignoring any reader."""
    query = sa.select(observations.c.obs_id).where(
        observations.c.source_ref.contains(fragment, autoescape=True)
    )
    with engine.connect() as conn:
        return {int(i) for i in conn.execute(query).scalars()}


def obs_id_of(engine: sa.Engine, series_key: str, period: date, ref: str) -> int:
    query = (
        sa.select(observations.c.obs_id)
        .select_from(observations.join(series, observations.c.series_id == series.c.series_id))
        .where(series.c.series_key == series_key)
        .where(observations.c.period_date == period)
        .where(observations.c.source_ref.contains(f"/{ref}#", autoescape=True))
    )
    with engine.connect() as conn:
        return int(conn.execute(query).scalar_one())
