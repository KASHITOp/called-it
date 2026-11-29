"""Apple forward signals (DATA-05, D-14): the India top-free chart rank and the rating count.

Two independent requests per day, each with its own run-log source, so one failing never blocks the
other (D-13) and the watchdog can tell them apart:

- ``apple_rss`` (subject ``*``): the top-100 chart. ``feed.results`` is the ordered list; the rank
  of an app is its 1-based list index. For every configured app a ``charted`` flag (1 or 0) is
  recorded and, only when charted, the rank. Not being in the top 100 is a real observation
  (``charted`` 0 and no rank row); a missing rank is never encoded as a number (Pitfall 2).
- ``apple_lookup`` (subject: the app id): ONE batched iTunes lookup for every configured app id (fewer
  than one request per app, D-14) giving each app's ``userRatingCount``. An app absent from the answer
  is ``not_found``, one without a usable count is ``parse_error``; neither writes a row.

Every row is ``forward_collected`` with basis ``collector_fetch_time``: ``available_at`` is read from
the injected clock immediately after the response body was read, ``period_date`` is the IST date of
that instant, the vintage is ``first_reported`` and values are ``Decimal``. The robots gate is
consulted before each host's first content request; a refusal makes every subject of that request
``unavailable`` with zero content requests.

Any failure (HTTP, timeout, parse, robots) yields failed or unavailable subjects with a fixed code
and no observation: nothing is carried forward and nothing is synthetic (D-13). A batch failure
writes one row per subject the batch covers, so every configured subject has a run row each day.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from calledit_data.calendar.tz import to_ist
from calledit_data.collectors.forward import (
    SeriesSpec,
    SourceContext,
    SubjectResult,
)
from calledit_data.collectors.http import CollectorError, fetch, with_params
from calledit_data.store.writer import FORWARD_COLLECTED, ObservationIn

RSS_SOURCE = "apple_rss"
LOOKUP_SOURCE = "apple_lookup"
CHART_SUBJECT = "*"
MAX_CHART_ITEMS = 100
_MAX_ID_LENGTH = 20


def charted_key(country: str, app_id: str) -> str:
    return f"apple.top_free_{country}.charted.{app_id}"


def rank_key(country: str, app_id: str) -> str:
    return f"apple.top_free_{country}.rank.{app_id}"


def rating_key(country: str, app_id: str) -> str:
    return f"apple.rating_count.{country}.{app_id}"


def _row(key: str, period: date, value: int, received: datetime, ref: str) -> ObservationIn:
    return ObservationIn(
        series_key=key,
        period_date=period,
        value=Decimal(value),
        available_at=received,
        availability_basis="collector_fetch_time",
        source_ref=ref,
        vintage="first_reported",
        source_kind=FORWARD_COLLECTED,
    )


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


def parse_lookup(body: bytes, app_ids: Sequence[str]) -> dict[str, int | str]:
    """Map each wanted app id to its rating count, or to the error code of that one app.

    A response that is not the expected shape raises ``parse_error`` for the whole batch.
    """
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise CollectorError("parse_error") from None
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        raise CollectorError("parse_error")
    if "resultCount" in data and data["resultCount"] != len(results):
        raise CollectorError("parse_error")
    found: dict[str, object] = {}
    for item in results:
        track_id = item.get("trackId") if isinstance(item, dict) else None
        if type(track_id) is not int or str(track_id) in found:
            raise CollectorError("parse_error")
        found[str(track_id)] = item.get("userRatingCount")
    counts: dict[str, int | str] = {}
    for app_id in app_ids:
        if app_id not in found:
            counts[app_id] = "not_found"
            continue
        count = found[app_id]
        counts[app_id] = count if type(count) is int and count >= 0 else "parse_error"
    return counts


def collect_chart(context: SourceContext) -> SubjectResult:
    config = context.plan.sources
    country = config.apple.country
    url = config.apple.rss_url
    try:
        context.gate.check(url)
        body = fetch(context.client, context.policy, url)
        received = context.clock()  # after the body was fully read (Pitfall 3)
        ranks = parse_chart(body, country)
    except CollectorError as exc:
        return SubjectResult.from_error(RSS_SOURCE, CHART_SUBJECT, exc)
    period = to_ist(received).date()
    series: list[SeriesSpec] = []
    rows: list[ObservationIn] = []
    for app_id in context.plan.apple_app_ids:
        rank = ranks.get(app_id)
        series.append(
            SeriesSpec(charted_key(country, app_id), RSS_SOURCE, "top_free_charted", app_id, "flag")
        )
        rows.append(
            _row(charted_key(country, app_id), period, 0 if rank is None else 1, received, url)
        )
        if rank is not None:
            series.append(
                SeriesSpec(rank_key(country, app_id), RSS_SOURCE, "top_free_rank", app_id, "rank")
            )
            rows.append(_row(rank_key(country, app_id), period, rank, received, url))
    return SubjectResult.ok(RSS_SOURCE, CHART_SUBJECT, series, rows)


def collect_lookup(context: SourceContext) -> list[SubjectResult]:
    config = context.plan.sources
    country = config.apple.country
    app_ids = context.plan.apple_app_ids
    params = {"id": ",".join(app_ids), "country": country}
    ref = with_params(config.apple.lookup_url, params)
    try:
        context.gate.check(ref)
        body = fetch(context.client, context.policy, config.apple.lookup_url, params=params)
        received = context.clock()
        counts = parse_lookup(body, app_ids)
    except CollectorError as exc:
        # The batch failed: every subject it covers gets its own failed or unavailable row.
        return [SubjectResult.from_error(LOOKUP_SOURCE, app_id, exc) for app_id in app_ids]
    period = to_ist(received).date()
    results: list[SubjectResult] = []
    for app_id in app_ids:
        count = counts[app_id]
        if isinstance(count, str):
            results.append(SubjectResult.from_error(LOOKUP_SOURCE, app_id, CollectorError(count)))
            continue
        key = rating_key(country, app_id)
        spec = SeriesSpec(key, LOOKUP_SOURCE, "rating_count", app_id, "count")
        results.append(
            SubjectResult.ok(
                LOOKUP_SOURCE, app_id, [spec], [_row(key, period, count, received, ref)]
            )
        )
    return results


def run_apple(context: SourceContext) -> list[SubjectResult]:
    """The Apple source: the chart, then the batched rating-count lookup (independent)."""
    if not context.plan.apple_app_ids:
        return []
    return [collect_chart(context), *collect_lookup(context)]


__all__ = [
    "CHART_SUBJECT",
    "LOOKUP_SOURCE",
    "RSS_SOURCE",
    "charted_key",
    "collect_chart",
    "collect_lookup",
    "parse_chart",
    "parse_lookup",
    "rank_key",
    "rating_key",
    "run_apple",
]
