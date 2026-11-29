"""Per-host robots.txt gate, fail closed (D-14, RESEARCH Pitfall 5).

Before a host's first content request in a run, ``check(url)`` fetches ``https://<host>/robots.txt``
once through the same allow-listed, size-capped, redirect-refusing :func:`fetch` and asks protego
(which honours the wildcard rules the stdlib parser ignores on Python 3.12) whether the project's
user-agent token may fetch ``url``.

- 200: the rules decide. A disallowed URL raises ``robots_disallowed``.
- 404 or 410: the host publishes no robots file, so there are no restrictions (RFC 9309).
- anything else (5xx after the normal retry policy, 403, 429, a redirect, a transport failure, an
  unreadable body): ``robots_unreadable``. The gate fails closed and the source is recorded
  ``unavailable``; no content request is made to that host.

A host's outcome, refusal included, is cached for the life of the gate (one run), so a refusing host
is asked once. This module reads no clock.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import httpx
from protego import Protego

from calledit_data.collectors.http import CollectorError, FetchPolicy, check_url, fetch

_NO_RESTRICTIONS = frozenset({"http_404", "http_410"})


def user_agent_token(user_agent: str) -> str:
    """The product token robots.txt groups match on: ``called-it-nowcaster`` for ``name/1.0 (...)``."""
    return user_agent.split("/", 1)[0].split(" ", 1)[0]


class RobotsGate:
    def __init__(self, client: httpx.Client, policy: FetchPolicy, user_agent: str) -> None:
        self._client = client
        self._policy = policy
        self._token = user_agent_token(user_agent)
        self._hosts: dict[str, Protego | CollectorError] = {}

    def check(self, url: str) -> None:
        """Return if ``url`` may be fetched; raise ``robots_disallowed`` or ``robots_unreadable``."""
        check_url(url, self._policy)  # an unlisted host never reaches the network
        host = (urlsplit(url).hostname or "").lower()
        if host not in self._hosts:
            self._hosts[host] = self._load(host)
        rules = self._hosts[host]
        if isinstance(rules, CollectorError):
            raise CollectorError(rules.code)
        if not rules.can_fetch(url, self._token):
            raise CollectorError("robots_disallowed")

    def _load(self, host: str) -> Protego | CollectorError:
        try:
            body = fetch(self._client, self._policy, f"https://{host}/robots.txt")
        except CollectorError as exc:
            if exc.code in _NO_RESTRICTIONS:
                return Protego.parse("")
            return CollectorError("robots_unreadable")
        return Protego.parse(body.decode("utf-8", errors="replace"))


__all__ = ["RobotsGate", "user_agent_token"]
