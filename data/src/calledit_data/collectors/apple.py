"""Apple forward signals (DATA-05, D-14): the India top-free chart rank and the rating count.

Chart (``apple_rss``, one request per day): ``feed.results`` is the ordered top 100; the rank of an
app is its 1-based list index. For every configured app a ``charted`` flag (1 or 0) is recorded and,
only when charted, the rank. Not being in the top 100 is a real observation (``charted`` 0 and no
rank row); a missing rank is never encoded as a number (RESEARCH Pitfall 2).

Every row is ``forward_collected`` with basis ``collector_fetch_time``: ``available_at`` is read from
the injected clock immediately after the response body was read, ``period_date`` is the IST date of
that instant, the vintage is ``first_reported`` and values are ``Decimal``.

Any failure (HTTP, timeout, parse) yields a failed or unavailable subject with a fixed code and no
observation: nothing is carried forward and nothing is synthetic (D-13).
"""

from __future__ import annotations

import json
from decimal import Decimal

from calledit_data.calendar.tz import to_ist
from calledit_data.collectors.forward import (
    SeriesSpec,
    SourceContext,
    SubjectResult,
)
from calledit_data.collectors.http import CollectorError, fetch
from calledit_data.store.writer import FORWARD_COLLECTED, ObservationIn

RSS_SOURCE = "apple_rss"
CHART_SUBJECT = "*"
MAX_CHART_ITEMS = 100
_MAX_ID_LENGTH = 20


def charted_key(app_id: str) -> str:
    return f"apple.top_free_in.charted.{app_id}"


def rank_key(app_id: str) -> str:
    return f"apple.top_free_in.rank.{app_id}"


def _charted_spec(app_id: str) -> SeriesSpec:
    return SeriesSpec(charted_key(app_id), RSS_SOURCE, "top_free_in_charted", app_id, "flag")


def _rank_spec(app_id: str) -> SeriesSpec:
    return SeriesSpec(rank_key(app_id), RSS_SOURCE, "top_free_in_rank", app_id, "rank")


def parse_chart(body: bytes, country: str) -> dict[str, int]:
    """Map each app id on the chart to its 1-based rank; any irregularity is ``parse_error``."""
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise CollectorError("parse_error") from None
    feed = data.get("feed") if isinstance(data, dict) else None
    if not isinstance(feed, dict) or feed.get("country") != country:
        raise CollectorError("parse_error")
    results = feed.get("results")
    if not isinstance(results, list) or not 1 <= len(results) <= MAX_CHART_ITEMS:
        raise CollectorError("parse_error")
    ranks: dict[str, int] = {}
    for rank, item in enumerate(results, start=1):
        app_id = item.get("id") if isinstance(item, dict) else None
        if (
            not isinstance(app_id, str)
            or not app_id.isascii()
            or not app_id.isdigit()
            or len(app_id) > _MAX_ID_LENGTH
            or app_id in ranks
        ):
            raise CollectorError("parse_error")
        ranks[app_id] = rank
    return ranks


def collect_chart(context: SourceContext) -> SubjectResult:
    config = context.plan.sources
    url = config.apple.rss_url
    try:
        body = fetch(context.client, context.policy, url)
        received = context.clock()  # after the body was fully read (Pitfall 3)
        ranks = parse_chart(body, config.apple.country)
    except CollectorError as exc:
        return SubjectResult.from_error(RSS_SOURCE, CHART_SUBJECT, exc)
    period = to_ist(received).date()
    series: list[SeriesSpec] = []
    rows: list[ObservationIn] = []
    for app_id in context.plan.apple_app_ids:
        rank = ranks.get(app_id)
        series.append(_charted_spec(app_id))
        rows.append(
            ObservationIn(
                series_key=charted_key(app_id),
                period_date=period,
                value=Decimal(0 if rank is None else 1),
                available_at=received,
                availability_basis="collector_fetch_time",
                source_ref=url,
                vintage="first_reported",
                source_kind=FORWARD_COLLECTED,
            )
        )
        if rank is not None:
            series.append(_rank_spec(app_id))
            rows.append(
                ObservationIn(
                    series_key=rank_key(app_id),
                    period_date=period,
                    value=Decimal(rank),
                    available_at=received,
                    availability_basis="collector_fetch_time",
                    source_ref=url,
                    vintage="first_reported",
                    source_kind=FORWARD_COLLECTED,
                )
            )
    return SubjectResult.ok(RSS_SOURCE, CHART_SUBJECT, series, rows)


def run_apple(context: SourceContext) -> list[SubjectResult]:
    """The Apple source: the chart now; the batched rating-count lookup joins in Task 2."""
    if not context.plan.apple_app_ids:
        return []
    return [collect_chart(context)]


__all__ = [
    "CHART_SUBJECT",
    "RSS_SOURCE",
    "charted_key",
    "collect_chart",
    "parse_chart",
    "rank_key",
    "run_apple",
]
