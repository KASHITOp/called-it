"""SYNTHETIC TEST FIXTURE - not real data. Google Trends style CSV exports built in code.

The values follow a formula; they are not Google Trends figures. The layout is the classic
trends.google.com "interest over time" CSV: an optional ``Category:`` line and a blank line, then
``Week,TERM: (India)`` and one ``YYYY-MM-DD,N`` row per week. Nothing built here is ever written
to a real store.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path

FIRST_WEEK = date(2026, 9, 6)
WEEKS = 12


def weeks(start: date = FIRST_WEEK, count: int = WEEKS) -> list[date]:
    return [start + timedelta(days=7 * i) for i in range(count)]


def values(count: int = WEEKS, offset: int = 0) -> list[str]:
    """Invented 0-100 values; the fourth week is "<1" (a gap, never a number)."""
    out = [str(min(100, 40 + 5 * i + offset)) for i in range(count)]
    out[3] = "<1"
    return out


def csv_text(
    term: str,
    *,
    dates: Sequence[date] | None = None,
    cells: Sequence[str] | None = None,
    category: bool = True,
    first_column: str = "Week",
) -> str:
    dates = list(dates if dates is not None else weeks())
    cells = list(cells if cells is not None else values(len(dates)))
    lines = ["Category: All categories", ""] if category else []
    lines.append(f"{first_column},{term}: (India)")
    lines += [f"{d.isoformat()},{v}" for d, v in zip(dates, cells, strict=True)]
    return "\n".join(lines) + "\n"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_export(directory: Path, name: str, text: str) -> str:
    data = text.encode("utf-8")
    (directory / name).write_bytes(data)
    return sha(data)


def manifest_entry(
    *,
    file: str,
    term: str,
    sha256: str,
    exported_at: str = "2026-12-10T21:15:00+05:30",
    window_start: str = "2021-12-12",
    window_end: str = "2026-11-22",
    geo: str = "IN",
) -> str:
    return "\n".join(
        [
            "[[exports]]",
            f'file = "{file}"',
            f'term = "{term}"',
            f'geo = "{geo}"',
            f"window_start = {window_start}",
            f"window_end = {window_end}",
            f"exported_at = {exported_at}",
            f'sha256 = "{sha256}"',
            "",
        ]
    )


def write_manifest(directory: Path, entries: Sequence[str], extra: str = "") -> None:
    text = 'schema_version = "trends-manifest-1"\n' + extra + "\n" + "\n".join(entries)
    (directory / "manifest.toml").write_bytes(text.encode("utf-8"))
