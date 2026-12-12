"""Point-in-time features for one company-quarter at an explicit ``as_of`` (FEAT-01, LEAK-05).

The P-06 set, in this order, all scale-free:

1. ``gst_nat_yoy``: YoY growth of national GST (CGST + SGST + IGST, cess excluded) summed over
   the target quarter's months known at ``as_of``, against the same months a year earlier.
2. ``gst_state_yoy``: the same over the company's configured ``gst_states``.
3. ``trends_yoy``: YoY change of the company's Google Trends terms over the quarter's weeks.
4. ``q_of_fy_2``, ``q_of_fy_3``, ``q_of_fy_4``: seasonality dummies (Q1 is the base).
5. ``break_in_window``: 1 when a declared break touches the YoY comparison.

Rules:

- Reads go only through the ``PointInTimeReader`` passed in (no engine, no SQL, no clock): the
  instant is ``reader.as_of``, which must be a whole second in UTC.
- Horizon matching (LEAK-05): a YoY ratio uses only month (or week) pairs where BOTH sides are
  known at ``as_of``, so a partial quarter is compared with the same partial window last year.
- A feature that cannot be computed is missing: ``None`` in code, ``missing`` in the canonical
  string. Nothing is imputed, interpolated or carried forward.
- Arithmetic is ``Decimal`` only (prec 28, ROUND_HALF_EVEN). A non-Decimal value raises
  ``TypeError``; a non-positive base sum is missing, never divided.
- Every value carries the observation ids it was computed from and a note saying which months,
  weeks, terms or breaks were used, or why the value is missing.

The canonical string is ``canonicalize`` over a flat dict of strings: ``scheme``, ``ticker``,
``fiscal_quarter``, ``as_of``, ``mode`` and, per feature, ``NAME`` (6 dp ratio or ``missing``),
``NAME_obs`` (sorted ids joined by ``|`` or ``none``) and ``NAME_note``.
"""

from __future__ import annotations

import calendar
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.pit.reader import Observation, PointInTimeReader, TiedVintageError
from calledit_data.series_keys import gst_national_key, gst_state_key, trends_key, trends_slug

from nowcaster.ledger.canonical import canonicalize, format_ratio, format_ts, sha256_hex
from nowcaster.universe import Break, Company

FEATURE_SCHEME = "calledit-features-v1"
FEATURE_NAMES: tuple[str, ...] = (
    "gst_nat_yoy",
    "gst_state_yoy",
    "trends_yoy",
    "q_of_fy_2",
    "q_of_fy_3",
    "q_of_fy_4",
    "break_in_window",
)
MISSING = "missing"

NOTE_NO_PAIR = "no_month_pair"
NOTE_NO_STATE_PAIR = "no_month_pair_in_every_state"
NOTE_NO_TERM_PAIR = "no_term_with_a_week_pair"
NOTE_NO_STATES = "no_states_configured"
NOTE_NO_TERMS = "no_terms_configured"
NOTE_INVALID_BASE = "invalid_base_sum"
NOTE_TIED = "tied_available_at"
SKIP_NO_EXPORT = "no_export"
SKIP_NO_WEEK_PAIR = "no_week_pair"
SKIP_TIED = "tied_available_at"

# A Trends week is compared with the week 52 weeks (364 days) earlier: same weekday, no drift.
TRENDS_YOY_LAG = timedelta(days=364)

_NONE = "none"
_JOIN = "|"
_ONE = Decimal(1)
_ZERO = Decimal(0)


@dataclass(frozen=True)
class FeatureValue:
    name: str
    value: Decimal | None
    obs_ids: tuple[int, ...]
    note: str


@dataclass(frozen=True)
class FeatureRow:
    ticker: str
    fiscal_quarter: str
    as_of: datetime
    mode: str
    values: tuple[FeatureValue, ...]
    max_input_available_at: datetime | None
    canonical: str
    sha256: str

    def get(self, name: str) -> FeatureValue:
        for item in self.values:
            if item.name == name:
                return item
        raise KeyError(name)


@dataclass(frozen=True)
class _Built:
    value: FeatureValue
    used: tuple[Observation, ...]


def _decimal(obs: Observation) -> Decimal:
    if type(obs.value) is not Decimal:
        raise TypeError(
            f"{obs.series_key} {obs.period_date.isoformat()}: observation value must be a "
            f"Decimal (got {type(obs.value).__name__}); the feature builder has no float path"
        )
    return obs.value


def _series(reader: PointInTimeReader, key: str) -> tuple[Observation, ...]:
    """``reader.series(key)``, refusing any row whose value is not a ``Decimal``."""
    rows = reader.series(key)
    for obs in rows:
        _decimal(obs)
    return rows


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def quarter_months(quarter: FiscalQuarter) -> tuple[date, ...]:
    """The month-end dates of the quarter's three months, oldest first."""
    start = quarter.start
    return tuple(_month_end(start.year, start.month + k) for k in range(3))


def _year_earlier(month_end: date) -> date:
    return _month_end(month_end.year - 1, month_end.month)


def _ratio(current: Decimal, base: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_EVEN
        return current / base - 1


def _total(values: Sequence[Decimal]) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_EVEN
        return sum(values, _ZERO)


def _ids(rows: Sequence[Observation]) -> tuple[int, ...]:
    return tuple(sorted({obs.obs_id for obs in rows}))


def _missing(name: str, note: str) -> _Built:
    return _Built(FeatureValue(name, None, (), note), ())


def _months_label(months: Sequence[date]) -> str:
    return _JOIN.join(m.strftime("%Y-%m") for m in months)


def _gst_nat_yoy(quarter: FiscalQuarter, reader: PointInTimeReader) -> _Built:
    name = "gst_nat_yoy"
    try:
        known = {obs.period_date: obs for obs in _series(reader, gst_national_key())}
    except TiedVintageError:
        return _missing(name, NOTE_TIED)
    used_months: list[date] = []
    used: list[Observation] = []
    current: list[Decimal] = []
    base: list[Decimal] = []
    for month in quarter_months(quarter):
        now_obs, base_obs = known.get(month), known.get(_year_earlier(month))
        if now_obs is None or base_obs is None:
            continue
        current.append(_decimal(now_obs))
        base.append(_decimal(base_obs))
        used += [now_obs, base_obs]
        used_months.append(month)
    if not used_months:
        return _missing(name, NOTE_NO_PAIR)
    months = _months_label(used_months)
    base_sum = _total(base)
    if base_sum <= 0:
        return _missing(name, f"{NOTE_INVALID_BASE} months={months}")
    value = _ratio(_total(current), base_sum)
    return _Built(FeatureValue(name, value, _ids(used), f"months={months}"), tuple(used))


def _gst_state_yoy(company: Company, quarter: FiscalQuarter, reader: PointInTimeReader) -> _Built:
    """Months where EVERY configured state has both sides; one gap drops the month for all."""
    name = "gst_state_yoy"
    states = company.gst_states
    if not states:
        return _missing(name, NOTE_NO_STATES)
    known: dict[str, dict[date, Observation]] = {}
    for code in states:
        try:
            known[code] = {obs.period_date: obs for obs in _series(reader, gst_state_key(code))}
        except TiedVintageError:
            return _missing(name, f"{NOTE_TIED} state={code}")
    used_months: list[date] = []
    used: list[Observation] = []
    current: list[Decimal] = []
    base: list[Decimal] = []
    for month in quarter_months(quarter):
        prior = _year_earlier(month)
        if not all(month in known[c] and prior in known[c] for c in states):
            continue
        for code in states:
            now_obs, base_obs = known[code][month], known[code][prior]
            current.append(_decimal(now_obs))
            base.append(_decimal(base_obs))
            used += [now_obs, base_obs]
        used_months.append(month)
    label = _JOIN.join(states)
    if not used_months:
        return _missing(name, f"{NOTE_NO_STATE_PAIR} states={label}")
    note = f"states={label} months={_months_label(used_months)}"
    base_sum = _total(base)
    if base_sum <= 0:
        return _missing(name, f"{NOTE_INVALID_BASE} {note}")
    value = _ratio(_total(current), base_sum)
    return _Built(FeatureValue(name, value, _ids(used), note), tuple(used))


def _newest(rows: Sequence[Observation]) -> Observation:
    return max(rows, key=lambda o: (o.available_at, o.ingested_at, o.content_hash))


def _trends_yoy(company: Company, quarter: FiscalQuarter, reader: PointInTimeReader) -> _Built:
    """One export per term (P-05): the export of the term's newest visible row, never mixed.

    Each export is rescaled 0-100 per request, so a week and its base week are compared only
    inside the same export. A week of the quarter is a row whose ``period_date`` (the week's
    first day) falls inside the quarter; its base is the row 364 days earlier. Only pairs with
    both sides in that export count. Sums run over every qualifying term.
    """
    name = "trends_yoy"
    terms = company.trends_terms
    if not terms:
        return _missing(name, NOTE_NO_TERMS)
    used: list[Observation] = []
    current: list[Decimal] = []
    base: list[Decimal] = []
    taken: list[str] = []
    skipped: list[str] = []
    for term in terms:
        slug = trends_slug(term)
        try:
            rows = _series(reader, trends_key(term))
        except TiedVintageError:
            skipped.append(f"{slug}:{SKIP_TIED}")
            continue
        if not rows:
            skipped.append(f"{slug}:{SKIP_NO_EXPORT}")
            continue
        export_ref = _newest(rows).source_ref
        export = {obs.period_date: obs for obs in rows if obs.source_ref == export_ref}
        pairs = [
            (export[week], export[week - TRENDS_YOY_LAG])
            for week in sorted(export)
            if quarter.start <= week <= quarter.end and week - TRENDS_YOY_LAG in export
        ]
        if not pairs:
            skipped.append(f"{slug}:{SKIP_NO_WEEK_PAIR}")
            continue
        for now_obs, base_obs in pairs:
            current.append(_decimal(now_obs))
            base.append(_decimal(base_obs))
            used += [now_obs, base_obs]
        taken.append(f"{slug}:{len(pairs)}")
    skip_note = f" skipped={_JOIN.join(skipped)}" if skipped else ""
    if not taken:
        return _missing(name, f"{NOTE_NO_TERM_PAIR}{skip_note}")
    note = f"terms={_JOIN.join(taken)}{skip_note}"
    base_sum = _total(base)
    if base_sum <= 0:
        return _missing(name, f"{NOTE_INVALID_BASE} {note}")
    value = _ratio(_total(current), base_sum)
    return _Built(FeatureValue(name, value, _ids(used), note), tuple(used))


def breaks_touching(
    ticker: str, quarter: FiscalQuarter, breaks: Sequence[Break]
) -> tuple[str, ...]:
    """Ids of the applicable breaks that touch the YoY comparison (Q, Q-4).

    A date break counts when its effective date lies in (start of Q-4, end of Q]: on the first
    day of Q-4 both sides are already after it. A quarter-range break counts when the range
    overlaps Q-4..Q, so a side inside the range and a pair straddling it both count, as in the
    baseline's break rule (D-06).
    """
    base_q = quarter.shift(-4)
    found: set[str] = set()
    for brk in breaks:
        if not brk.applies(ticker):
            continue
        if brk.kind == "date":
            assert brk.effective is not None
            if base_q.start < brk.effective <= quarter.end:
                found.add(brk.id)
        else:
            start, end = brk.start_quarter, brk.end_quarter
            assert start is not None and end is not None
            if start <= quarter and end >= base_q:
                found.add(brk.id)
    return tuple(sorted(found))


def _break_in_window(ticker: str, quarter: FiscalQuarter, breaks: Sequence[Break]) -> _Built:
    found = breaks_touching(ticker, quarter, breaks)
    value = _ONE if found else _ZERO
    note = f"breaks={_JOIN.join(found) if found else _NONE}"
    return _Built(FeatureValue("break_in_window", value, (), note), ())


def _dummy(quarter: FiscalQuarter, q: int) -> _Built:
    value = _ONE if quarter.q == q else _ZERO
    return _Built(FeatureValue(f"q_of_fy_{q}", value, (), f"Q{quarter.q}"), ())


def _feature_fields(item: FeatureValue) -> dict[str, str]:
    ids = _JOIN.join(str(i) for i in item.obs_ids) if item.obs_ids else _NONE
    return {
        item.name: MISSING if item.value is None else format_ratio(item.value),
        f"{item.name}_obs": ids,
        f"{item.name}_note": item.note,
    }


def build_features(
    company: Company,
    quarter: FiscalQuarter,
    reader: PointInTimeReader,
    breaks: Sequence[Break],
) -> FeatureRow:
    """The P-06 features for ``company`` and ``quarter`` as knowable at ``reader.as_of``."""
    as_of = reader.as_of
    if as_of.microsecond != 0:
        raise ValueError("as_of must be a whole second (sub-second instants are refused)")
    built = (
        _gst_nat_yoy(quarter, reader),
        _gst_state_yoy(company, quarter, reader),
        _trends_yoy(company, quarter, reader),
        _dummy(quarter, 2),
        _dummy(quarter, 3),
        _dummy(quarter, 4),
        _break_in_window(company.ticker, quarter, breaks),
    )
    values = tuple(b.value for b in built)
    assert tuple(v.name for v in values) == FEATURE_NAMES
    used = [obs for b in built for obs in b.used]
    fields: dict[str, str] = {
        "scheme": FEATURE_SCHEME,
        "ticker": company.ticker,
        "fiscal_quarter": quarter.label,
        "as_of": format_ts(as_of),
        "mode": reader.mode,
    }
    for item in values:
        fields.update(_feature_fields(item))
    canonical = canonicalize(fields)
    return FeatureRow(
        ticker=company.ticker,
        fiscal_quarter=quarter.label,
        as_of=as_of,
        mode=reader.mode,
        values=values,
        max_input_available_at=max((obs.available_at for obs in used), default=None),
        canonical=canonical,
        sha256=sha256_hex(canonical),
    )


__all__ = [
    "FEATURE_NAMES",
    "FEATURE_SCHEME",
    "MISSING",
    "FeatureRow",
    "FeatureValue",
    "breaks_touching",
    "build_features",
    "quarter_months",
]
