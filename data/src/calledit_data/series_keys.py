"""Series keys and series metadata for the Phase 3 signals: GST and Google Trends.

Pure functions: this module imports nothing from ``calledit_data.db`` or ``calledit_data.store``,
so the feature builder and the collectors can share one spelling of every key without pulling in
the database layer.

- ``gst.national.total_ex_cess``: national CGST + SGST + IGST, cess excluded (P-02), INR crore.
- ``gst.state.<CODE>.total_ex_cess``: the same for one state or UT (two upper-case letters).
- ``trends.<slug>.IN``: Google Trends interest for one term in India, weekly, index 0-100.
"""

from __future__ import annotations

import re

GST_SOURCE_KIND = "gst_statistics_xlsx"
TRENDS_SOURCE_KIND = "trends_csv_export"

_STATE_CODE = re.compile(r"[A-Z]{2}")
_NON_ALNUM_RUN = re.compile(r"[^a-z0-9]+")
_GST_NATIONAL = "gst.national.total_ex_cess"
_GST_STATE = re.compile(r"gst\.state\.([A-Z]{2})\.total_ex_cess")
_TRENDS = re.compile(r"trends\.([a-z0-9]+(?:_[a-z0-9]+)*)\.IN")


def gst_national_key() -> str:
    return _GST_NATIONAL


def gst_state_key(code: str) -> str:
    if not isinstance(code, str) or _STATE_CODE.fullmatch(code) is None:
        raise ValueError("a GST state code must be two upper-case letters")
    return f"gst.state.{code}.total_ex_cess"


def trends_slug(term: str) -> str:
    """Lower-case ``term`` with each run of non-alphanumerics replaced by one underscore."""
    if not isinstance(term, str):
        raise TypeError("a Trends term must be text")
    slug = _NON_ALNUM_RUN.sub("_", term.lower()).strip("_")
    if not slug:
        raise ValueError("a Trends term must contain a letter or digit")
    return slug


def trends_key(term: str) -> str:
    return f"trends.{trends_slug(term)}.IN"


def series_meta(key: str) -> dict[str, str]:
    """The ``ensure_series`` fields for ``key`` (everything but the key itself)."""
    if key == _GST_NATIONAL:
        entity = "IN"
    elif (match := _GST_STATE.fullmatch(key)) is not None:
        entity = match.group(1)
    elif (match := _TRENDS.fullmatch(key)) is not None:
        return {
            "source": TRENDS_SOURCE_KIND,
            "metric": "google_trends_interest",
            "entity": match.group(1),
            "unit": "index_0_100",
            "frequency": "weekly",
            "collection_mode": "manual_export",
        }
    else:
        raise ValueError("unknown series key prefix")
    return {
        "source": GST_SOURCE_KIND,
        "metric": "gst_cgst_sgst_igst_ex_cess",
        "entity": entity,
        "unit": "inr_crore",
        "frequency": "monthly",
        "collection_mode": "file_vintage",
    }


__all__ = [
    "GST_SOURCE_KIND",
    "TRENDS_SOURCE_KIND",
    "gst_national_key",
    "gst_state_key",
    "series_meta",
    "trends_key",
    "trends_slug",
]
