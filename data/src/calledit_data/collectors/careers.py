"""Careers open-roles (DATA-07, D-11): three decisions, recorded daily, no collection at all.

All three companies are ``unavailable`` by decision (2026-11-27), each with a fixed reason code that
comes from ``config/sources.toml``:

- DMART ``no_public_feed``: the careers page is a JavaScript shell and no machine-readable feed was
  found.
- ETERNAL ``terms_prohibit``: the terms of service prohibit automated access to the services.
- TITAN ``terms_unverified``: the page shows an open-role count and its robots file allows it, but
  no terms were found for that site and the corporate-site terms forbid robots. Marked unavailable
  by the user's decision of 2026-11-27.

This module makes NO network request, not even for ``robots.txt``: it imports no network library
and never touches the client in the context (a test scans this file with ``ast`` and counts zero
requests with an empty mock router). There is deliberately no open-role parser, active or dormant,
and no series name for open roles. Enabling a company later is a new plan: the config model only
accepts the status ``unavailable``, so it takes a code change as well.

One run-log row per ticker per day (source ``careers``, subject the ticker, status ``unavailable``,
error the reason code) keeps the decision visible to ``nowcast runs`` and to the watchdog.
"""

from __future__ import annotations

from calledit_data.collectors.forward import SourceContext, SubjectResult
from calledit_data.collectors.http import CollectorError

CAREERS_SOURCE = "careers"


def run_careers(context: SourceContext) -> list[SubjectResult]:
    """One ``unavailable`` result per careers entry of the config. No observations, no request."""
    return [
        SubjectResult.from_error(CAREERS_SOURCE, entry.ticker, CollectorError(entry.reason_code))
        for entry in context.plan.sources.careers
    ]


__all__ = ["CAREERS_SOURCE", "run_careers"]
