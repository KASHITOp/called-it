"""Collector configuration: ``config/sources.toml`` (unhashed, Plan 02-05).

New collector settings live here and never in ``config/universe.toml``: that file and
``PREREGISTRATION.md`` are hashed into the rules record, so touching either would make every
unattended lock refuse to run (RESEARCH Pitfall 1). This file is deliberately not hashed.

Every model forbids unknown keys and is frozen. URLs must be ``https`` with a DNS host name (no
credentials, no port, no IP literal, no query on an endpoint). The set of hosts a collector may
contact is derived from exactly the fetched endpoints below (the Apple chart, the Apple lookup and,
when configured, the Play details page and the GST workbook base URL): a careers or terms URL is
documentation, it is never requested, so it never widens the allow-list (T-02-16).

Error messages name the offending key and a fixed reason; they never echo a value.
"""

from __future__ import annotations

import ipaddress
import re
import tomllib
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

SOURCES_SCHEMA_VERSION = "sources-1"
USER_AGENT_PREFIX = "called-it-nowcaster/"
# Careers decisions are made by people; the vocabulary is fixed so the run log can stay a code.
CAREERS_REASON_CODES = ("no_public_feed", "terms_prohibit", "terms_unverified")

_TICKER = re.compile(r"[A-Z0-9]{1,16}")
_PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+")
_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_COUNTRY = re.compile(r"[a-z]{2}")
_PRINTABLE_ASCII = re.compile(r"[ -~]*")
# GSTN state-wise workbook names: statewise_GST_collection_2026-27.xlsx (FY start year, then the
# two-digit end year).
GST_FILE_NAME = re.compile(r"statewise_GST_collection_(\d{4})-(\d{2})\.xlsx")


class SourcesError(ValueError):
    """``config/sources.toml`` is missing, unreadable or invalid (fixed text, no values)."""


def _printable(value: str, what: str) -> str:
    if not value.strip() or _PRINTABLE_ASCII.fullmatch(value) is None:
        raise ValueError(f"{what} must be non-empty printable ASCII")
    return value


def _https_url(value: str, *, endpoint: bool) -> str:
    _printable(value, "a URL")
    parts = urlsplit(value)
    host = parts.hostname
    if parts.scheme != "https" or not host:
        raise ValueError("a URL must be https with a host name")
    if parts.username is not None or parts.password is not None:
        raise ValueError("a URL must not carry credentials")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("a URL has an invalid port") from None
    if port not in (None, 443):
        raise ValueError("a URL must use the default https port")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("a URL must use a DNS host name, not an IP address")
    if "." not in host:
        raise ValueError("a URL must use a fully qualified host name")
    if endpoint and (parts.query or parts.fragment):
        raise ValueError("an endpoint URL must not carry a query or fragment")
    return value


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HttpConfig(_Model):
    user_agent: str
    timeout_seconds: float = 20
    max_retries: int = 3
    max_response_bytes: int = 2_000_000

    @field_validator("user_agent")
    @classmethod
    def _check_agent(cls, value: str) -> str:
        _printable(value, "user_agent")
        if not value.startswith(USER_AGENT_PREFIX):
            raise ValueError(f"user_agent must start with {USER_AGENT_PREFIX}")
        if "research" not in value or "https://" not in value:
            raise ValueError("user_agent must state research use and give the repository URL")
        return value

    @field_validator("timeout_seconds")
    @classmethod
    def _check_timeout(cls, value: float) -> float:
        # Apple's RSS answers 504 after ~30 s (RESEARCH Pitfall 12): stay under it.
        if not 0 < value <= 25:
            raise ValueError("timeout_seconds must be above 0 and at most 25")
        return value

    @field_validator("max_retries")
    @classmethod
    def _check_retries(cls, value: int) -> int:
        if not 0 <= value <= 5:
            raise ValueError("max_retries must be between 0 and 5")
        return value

    @field_validator("max_response_bytes")
    @classmethod
    def _check_cap(cls, value: int) -> int:
        if not 1 <= value <= 50_000_000:
            raise ValueError("max_response_bytes must be between 1 and 50000000")
        return value


class AppleConfig(_Model):
    rss_url: str
    lookup_url: str
    country: str

    @field_validator("rss_url", "lookup_url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        return _https_url(value, endpoint=True)

    @field_validator("country")
    @classmethod
    def _check_country(cls, value: str) -> str:
        if _COUNTRY.fullmatch(value) is None:
            raise ValueError("country must be two lower-case letters")
        return value


class PlayConfig(_Model):
    details_url: str
    hl: str
    gl: str
    max_response_bytes: int
    request_gap_seconds: float

    @field_validator("details_url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        return _https_url(value, endpoint=True)

    @field_validator("hl", "gl")
    @classmethod
    def _check_locale(cls, value: str) -> str:
        if re.fullmatch(r"[A-Za-z]{2}(-[A-Za-z]{2})?", value) is None:
            raise ValueError("a locale must look like en or en-IN")
        return value

    @field_validator("max_response_bytes")
    @classmethod
    def _check_cap(cls, value: int) -> int:
        if not 1 <= value <= 50_000_000:
            raise ValueError("max_response_bytes must be between 1 and 50000000")
        return value

    @field_validator("request_gap_seconds")
    @classmethod
    def _check_gap(cls, value: float) -> float:
        if not 0 <= value <= 60:
            raise ValueError("request_gap_seconds must be between 0 and 60")
        return value


class PlayApp(_Model):
    ticker: str
    package_id: str
    name: str

    @field_validator("ticker")
    @classmethod
    def _check_ticker(cls, value: str) -> str:
        if _TICKER.fullmatch(value) is None:
            raise ValueError("ticker must be upper-case letters and digits")
        return value

    @field_validator("package_id")
    @classmethod
    def _check_package(cls, value: str) -> str:
        if _PACKAGE.fullmatch(value) is None:
            raise ValueError("package_id must be a dotted Android package id")
        return value

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        return _printable(value, "name")


class CareersEntry(_Model):
    """A careers decision. Collection is off by design: the only status is ``unavailable``."""

    ticker: str
    status: Literal["unavailable"]
    reason_code: str
    note: str
    careers_url: str
    terms_url: str | None = None
    checked_on: date

    @field_validator("ticker")
    @classmethod
    def _check_ticker(cls, value: str) -> str:
        if _TICKER.fullmatch(value) is None:
            raise ValueError("ticker must be upper-case letters and digits")
        return value

    @field_validator("reason_code")
    @classmethod
    def _check_reason(cls, value: str) -> str:
        if _CODE.fullmatch(value) is None or value not in CAREERS_REASON_CODES:
            raise ValueError(f"reason_code must be one of {', '.join(CAREERS_REASON_CODES)}")
        return value

    @field_validator("note")
    @classmethod
    def _check_note(cls, value: str) -> str:
        return _printable(value, "note")

    @field_validator("careers_url", "terms_url")
    @classmethod
    def _check_url(cls, value: str | None) -> str | None:
        return None if value is None else _https_url(value, endpoint=False)


class GstConfig(_Model):
    """The GSTN state-wise workbooks (Phase 3, P-01). Files are fetched as ``base_url + name``."""

    base_url: str
    files: tuple[str, ...]
    max_response_bytes: int
    max_unzipped_bytes: int

    @field_validator("base_url")
    @classmethod
    def _check_base(cls, value: str) -> str:
        _https_url(value, endpoint=True)
        if not value.endswith("/"):
            raise ValueError("base_url must end with /")
        return value

    @field_validator("files")
    @classmethod
    def _check_files(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("files must name at least one workbook")
        for name in value:
            match = GST_FILE_NAME.fullmatch(name)
            if match is None:
                raise ValueError("files must look like statewise_GST_collection_YYYY-YY.xlsx")
            if (int(match.group(1)) + 1) % 100 != int(match.group(2)):
                raise ValueError("a GST file name must name one fiscal year")
        if len(set(value)) != len(value):
            raise ValueError("files lists a workbook twice")
        return value

    @field_validator("max_response_bytes", "max_unzipped_bytes")
    @classmethod
    def _check_cap(cls, value: int) -> int:
        if not 1 <= value <= 200_000_000:
            raise ValueError("a byte cap must be between 1 and 200000000")
        return value


class SourcesConfig(_Model):
    schema_version: Literal["sources-1"]
    http: HttpConfig
    apple: AppleConfig
    gst: GstConfig | None = None
    play: PlayConfig | None = None
    play_apps: tuple[PlayApp, ...] = ()
    careers: tuple[CareersEntry, ...] = ()

    @model_validator(mode="after")
    def _check_consistency(self) -> SourcesConfig:
        if self.play_apps and self.play is None:
            raise ValueError("play_apps need a [play] section")
        packages = [app.package_id for app in self.play_apps]
        if len(set(packages)) != len(packages):
            raise ValueError("play_apps lists a package_id twice")
        tickers = [entry.ticker for entry in self.careers]
        if len(set(tickers)) != len(tickers):
            raise ValueError("careers lists a ticker twice")
        return self

    @property
    def allowed_hosts(self) -> frozenset[str]:
        """Hosts a collector may contact: the fetched endpoints only, never documentation URLs."""
        urls = [self.apple.rss_url, self.apple.lookup_url]
        if self.play is not None:
            urls.append(self.play.details_url)
        if self.gst is not None:
            urls.append(self.gst.base_url)
        hosts = {urlsplit(url).hostname for url in urls}
        return frozenset(host.lower() for host in hosts if host)


def parse_sources(data: bytes) -> SourcesConfig:
    try:
        raw = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise SourcesError("sources config is not valid UTF-8 TOML") from None
    try:
        return SourcesConfig.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in err['loc']) or 'config'}: {err['type']}"
            for err in exc.errors()
        )
        raise SourcesError(f"sources config is invalid ({problems})") from None


def load_sources(path: Path) -> SourcesConfig:
    try:
        data = path.read_bytes()
    except OSError:
        raise SourcesError("sources config cannot be read") from None
    return parse_sources(data)


__all__ = [
    "CAREERS_REASON_CODES",
    "GST_FILE_NAME",
    "SOURCES_SCHEMA_VERSION",
    "USER_AGENT_PREFIX",
    "AppleConfig",
    "CareersEntry",
    "GstConfig",
    "HttpConfig",
    "PlayApp",
    "PlayConfig",
    "SourcesConfig",
    "SourcesError",
    "load_sources",
    "parse_sources",
]
