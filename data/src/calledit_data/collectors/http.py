"""HTTP policy for every collector (Plan 02-05): one door for all requests.

- Only ``https`` and only hosts on the allow-list derived from ``config/sources.toml`` are ever
  requested; the check runs before the request is built (T-02-16). No URL comes from user input or
  from a response body.
- Redirects are never followed: a 3xx is ``redirect_refused``.
- The body is streamed with a byte cap, so a huge or compressed-bomb response is cut off
  (``response_too_large``) instead of being held in memory (T-02-17).
- Failures surface as :class:`CollectorError` carrying a fixed lower-case code. The code, never the
  URL or the response, is what reaches the run log and the console.

This module reads no clock: the caller stamps ``available_at`` after the body is returned.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
from tenacity import (
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)
from tenacity.wait import wait_base

from calledit_data.collectors.sources import HttpConfig

FIXED_ERROR_CODES = frozenset(
    {
        "timeout",
        "network_error",
        "redirect_refused",
        "host_not_allowed",
        "response_too_large",
        "parse_error",
        "robots_disallowed",
        "robots_unreadable",
        "not_found",
        "terms_prohibit",
        "no_public_feed",
        "terms_unverified",
        "store_rejected",
        "internal_error",
        # Phase 3 file collectors (GST workbooks, Trends exports).
        "layout_mismatch",
        "units_unknown",
        "sha256_mismatch",
        "unzipped_too_large",
        "manifest_invalid",
    }
)
_HTTP_CODE = re.compile(r"http_[1-5][0-9]{2}")

# A run whose outcome is "not collected by design or by the source's own rules" is unavailable,
# not failed: the watchdog treats it as healthy (RESEARCH Pitfall 9).
UNAVAILABLE_CODES = frozenset(
    {
        "robots_disallowed",
        "robots_unreadable",
        "terms_prohibit",
        "no_public_feed",
        "terms_unverified",
    }
)


class CollectorError(Exception):
    """A source could not be collected. ``code`` is the fixed vocabulary of the run log."""

    def __init__(self, code: str) -> None:
        if code not in FIXED_ERROR_CODES and _HTTP_CODE.fullmatch(code) is None:
            raise ValueError(f"unknown collector error code: {code!r}")
        super().__init__(code)
        self.code = code

    @property
    def status(self) -> str:
        """The run status this error maps to: ``unavailable`` or ``failed``."""
        return "unavailable" if self.code in UNAVAILABLE_CODES else "failed"


# Exponential backoff with jitter: first wait about 2 s, never above 20 s. A module-level default
# so tests (and only tests) can swap it; there is no command-line way to change it.
DEFAULT_WAIT: wait_base = wait_exponential_jitter(multiplier=2, max=20)


@dataclass(frozen=True)
class FetchPolicy:
    """What ``fetch`` may do: the allow-list, the byte cap and the retry policy."""

    allowed_hosts: frozenset[str]
    max_bytes: int
    max_retries: int
    wait: wait_base


def make_policy(
    config: HttpConfig, allowed_hosts: frozenset[str], wait: wait_base | None = None
) -> FetchPolicy:
    return FetchPolicy(
        allowed_hosts=allowed_hosts,
        max_bytes=config.max_response_bytes,
        max_retries=config.max_retries,
        wait=DEFAULT_WAIT if wait is None else wait,
    )


def make_client(config: HttpConfig, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """A client with the descriptive User-Agent, a timeout and redirects off."""
    return httpx.Client(
        headers={"User-Agent": config.user_agent},
        timeout=httpx.Timeout(config.timeout_seconds),
        follow_redirects=False,
        transport=transport,
    )


def check_url(url: str, policy: FetchPolicy) -> None:
    """Refuse a non-https URL, credentials, an odd port or an unlisted host (before any request)."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise CollectorError("host_not_allowed") from None
    if (
        parts.scheme != "https"
        or not host
        or parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
        or host.lower() not in policy.allowed_hosts
    ):
        raise CollectorError("host_not_allowed")


def with_params(url: str, params: Mapping[str, str]) -> str:
    """``url`` with ``params`` merged into its query, exactly as ``fetch`` will request it."""
    return str(httpx.URL(url).copy_merge_params(params))


class _Transient(Exception):
    """A failure worth another attempt: a timeout, a transport error or a 5xx."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _attempt(client: httpx.Client, url: str, params: Mapping[str, str] | None, cap: int) -> bytes:
    try:
        with client.stream("GET", url, params=params) as response:
            status = response.status_code
            if 300 <= status < 400:
                raise CollectorError("redirect_refused")
            if status >= 500:
                raise _Transient(f"http_{status}" if status <= 599 else "network_error")
            if status != 200:
                raise CollectorError(f"http_{status}" if 100 <= status <= 599 else "network_error")
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > cap:
                    raise CollectorError("response_too_large")
            return bytes(body)
    except httpx.TimeoutException:
        raise _Transient("timeout") from None
    except httpx.TransportError:
        raise _Transient("network_error") from None
    except httpx.RequestError:
        raise CollectorError("network_error") from None


def fetch(
    client: httpx.Client,
    policy: FetchPolicy,
    url: str,
    *,
    params: Mapping[str, str] | None = None,
    max_bytes: int | None = None,
) -> bytes:
    """GET ``url`` and return the body bytes, or raise :class:`CollectorError`.

    Timeouts, transport errors and 5xx responses are retried up to ``max_retries`` times with
    backoff (D-13); a 4xx, a redirect and an oversized body are never retried, so a block (403, 429,
    a captcha page) is requested exactly once. ``max_bytes`` overrides the global cap for one call
    (Play pages are large).
    """
    check_url(url, policy)
    cap = policy.max_bytes if max_bytes is None else max_bytes
    retrying = Retrying(
        stop=stop_after_attempt(policy.max_retries + 1),
        wait=policy.wait,
        retry=retry_if_exception_type(_Transient),
        reraise=True,
    )
    try:
        return retrying(_attempt, client, url, params, cap)
    except _Transient as exc:
        raise CollectorError(exc.code) from None


__all__ = [
    "DEFAULT_WAIT",
    "FIXED_ERROR_CODES",
    "UNAVAILABLE_CODES",
    "CollectorError",
    "FetchPolicy",
    "check_url",
    "fetch",
    "make_client",
    "make_policy",
    "with_params",
]
