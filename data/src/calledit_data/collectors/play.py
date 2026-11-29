"""Play app details (DATA-06, D-14): the rating count and the score of each configured package.

One request per package per day to the public app-details page, fetched through the shared
:func:`fetch` (descriptive User-Agent, timeout, retry on 5xx and timeouts only, no redirects, a
per-source byte cap because Play pages are large) after the robots gate allowed that exact path. The
Play library is used purely as a parser on the bytes httpx fetched: it never opens a connection
here (T-02-24). No chart, search, review or data-safety URL is ever built, and there is no rank.

Importing the library replaces ``ssl._create_default_https_context`` with an unverified context for
the whole process. The context is restored immediately after the import, so every other connection
keeps certificate verification (T-02-02). This is the only module that imports the library.

Each package has its own run-log row (source ``play_details``, subject the package id). A page that
cannot be fetched or parsed, or whose numbers fail strict validation, ends as a failed row with a
fixed code and writes no observation: nothing is carried forward and nothing is synthetic (D-13).
Rows are ``forward_collected`` with basis ``collector_fetch_time``: ``available_at`` is read from
the injected clock right after the body was read, ``period_date`` is the IST date of that instant.
"""

from __future__ import annotations

import math
import ssl
from datetime import datetime
from decimal import Decimal

from calledit_data.calendar.tz import to_ist
from calledit_data.collectors.forward import SeriesSpec, SourceContext, SubjectResult
from calledit_data.collectors.http import CollectorError, fetch, with_params
from calledit_data.store.writer import FORWARD_COLLECTED, ObservationIn

# The library sets ssl._create_default_https_context to an unverified context when it is imported.
# Save the process-wide setting and put it back straight away, whatever the import does.
_ORIGINAL_HTTPS_CONTEXT = ssl._create_default_https_context
try:
    from google_play_scraper.features.app import parse_dom
finally:
    ssl._create_default_https_context = _ORIGINAL_HTTPS_CONTEXT

PLAY_SOURCE = "play_details"
MAX_SCORE = 5


def rating_count_key(package_id: str) -> str:
    return f"play.rating_count.{package_id}"


def score_key(package_id: str) -> str:
    return f"play.score.{package_id}"


def parse_details(body: bytes, package_id: str, url: str) -> tuple[Decimal, Decimal]:
    """Return ``(rating_count, score)`` from a details page, or raise ``parse_error``.

    Any exception from the library is mapped to ``parse_error``. Both numbers must be present and
    plausible: a score that is a finite number from 0 to 5 and a rating count that is a
    non-negative integer. A bool is never a number here.
    """
    try:
        details = parse_dom(body.decode("utf-8", errors="replace"), package_id, url)
        score = details["score"]
        ratings = details["ratings"]
    except Exception:  # noqa: BLE001 - third-party parser on third-party HTML: any failure is a parse error
        raise CollectorError("parse_error") from None
    if type(ratings) is not int or ratings < 0:
        raise CollectorError("parse_error")
    if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= MAX_SCORE:
        raise CollectorError("parse_error")
    # Built from text: the shortest round-trip repr of the parsed number, never float arithmetic.
    return Decimal(str(ratings)), Decimal(repr(score))


def _row(key: str, period, value: Decimal, received: datetime, ref: str) -> ObservationIn:
    return ObservationIn(
        series_key=key,
        period_date=period,
        value=value,
        available_at=received,
        availability_basis="collector_fetch_time",
        source_ref=ref,
        vintage="first_reported",
        source_kind=FORWARD_COLLECTED,
    )


def run_play(context: SourceContext) -> list[SubjectResult]:
    """Collect the details page of every configured package, one request each, with a gap."""
    config = context.plan.sources
    play = config.play
    if play is None or not config.play_apps:
        return []
    results: list[SubjectResult] = []
    requested = False
    for app in config.play_apps:
        package_id = app.package_id
        params = {"id": package_id, "hl": play.hl, "gl": play.gl}
        url = with_params(play.details_url, params)
        try:
            context.gate.check(url)
            if requested:
                context.sleep(play.request_gap_seconds)
            requested = True
            body = fetch(
                context.client,
                context.policy,
                play.details_url,
                params=params,
                max_bytes=play.max_response_bytes,
            )
            received = context.clock()  # after the body was fully read (Pitfall 3)
            rating_count, score = parse_details(body, package_id, url)
        except CollectorError as exc:
            results.append(SubjectResult.from_error(PLAY_SOURCE, package_id, exc))
            continue
        period = to_ist(received).date()
        series = [
            SeriesSpec(
                rating_count_key(package_id), PLAY_SOURCE, "rating_count", package_id, "count"
            ),
            SeriesSpec(score_key(package_id), PLAY_SOURCE, "score", package_id, "stars"),
        ]
        rows = [
            _row(rating_count_key(package_id), period, rating_count, received, url),
            _row(score_key(package_id), period, score, received, url),
        ]
        results.append(SubjectResult.ok(PLAY_SOURCE, package_id, series, rows))
    return results


__all__ = [
    "PLAY_SOURCE",
    "parse_details",
    "rating_count_key",
    "run_play",
    "score_key",
]
