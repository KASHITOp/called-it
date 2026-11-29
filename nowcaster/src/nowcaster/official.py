"""The official call (LEDG-06, PREREGISTRATION section 8, Phase 2 D-17): derived, never stored.

``derive`` is a pure function over parsed ledger records. For one company and quarter the
official call is the last *valid* prediction record. A prediction is valid iff

1. it is bound to a rules record: ``rules_seq`` names an earlier record of kind ``rules``
   whose hash equals ``rules_hash``;
2. ``locked_at`` is strictly before its own ``earliest_plausible_reveal``;
3. when the company's actual ``reveal_at`` is known, ``locked_at`` is strictly before it.
   A lock at or after a known ``reveal_at`` is VOID (shown as a note, never hidden).

A gap record is never a lock and never voids an earlier valid prediction; it is reported as a
note. A company with no valid prediction has no official call: that is a published miss.

``load_ledger`` re-hashes every raw line of the public ``ledger.jsonl`` and checks the seq
sequence and the ``prev_hash`` chain before anything is derived, so a forged or edited file
is refused (T-02-14). Its messages name only a seq, never payload contents.

Nothing in this module writes anything, and nothing in it reads the wall clock.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

from calledit_data.calendar.fiscal import FiscalQuarter

from nowcaster.ledger.canonical import (
    GENESIS_PREV_HASH,
    CanonicalError,
    canonicalize,
    sha256_hex,
)

LEDGER_FILE = "ledger.jsonl"
_TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

REASON_MALFORMED = "malformed"
REASON_RULES_BINDING = "rules_binding"
REASON_PAST_EPR = "locked_at_not_before_earliest_plausible_reveal"
REASON_VOID = "void_locked_at_or_after_reveal_at"


class OfficialError(RuntimeError):
    """The ledger file is missing or fails the chain check; nothing is derived from it."""


@dataclass(frozen=True)
class LedgerRecord:
    seq: int
    hash: str
    payload: Mapping[str, str]


@dataclass(frozen=True)
class OfficialCall:
    """The derived call for one company and quarter.

    ``official`` is ``None`` for NO OFFICIAL CALL. ``per_model`` holds each ``model_version``'s
    own last valid lock; it never changes the headline (PREREGISTRATION section 8 does not look
    at ``model_version``), it only lets Phase 4 decide a headline policy later.
    """

    ticker: str
    quarter: str
    official: LedgerRecord | None
    notes: tuple[str, ...] = ()
    per_model: Mapping[str, LedgerRecord] = field(default_factory=dict)


def load_ledger(path: Path) -> tuple[LedgerRecord, ...]:
    """Read ``ledger.jsonl`` and verify the hash chain; raise ``OfficialError`` naming a seq."""
    path = Path(path)
    if not path.is_file():
        raise OfficialError(f"{LEDGER_FILE} not found")
    data = path.read_bytes()
    if not data:
        raise OfficialError(f"{LEDGER_FILE} is empty")
    if not data.endswith(b"\n"):
        raise OfficialError(f"ledger refused: {LEDGER_FILE} does not end with a newline")
    records: list[LedgerRecord] = []
    expected_prev = GENESIS_PREV_HASH
    for index, raw in enumerate(data.split(b"\n")[:-1]):
        try:
            line = raw.decode("ascii")
            payload = json.loads(line)
            if type(payload) is not dict or canonicalize(payload) != line:
                raise ValueError("not canonical")
        except (ValueError, CanonicalError):
            raise OfficialError(f"ledger refused at seq {index}: not a canonical record") from None
        if payload.get("seq") != str(index):
            raise OfficialError(f"ledger refused at seq {index}: seq out of sequence")
        if payload.get("prev_hash") != expected_prev:
            raise OfficialError(f"ledger refused at seq {index}: prev_hash does not chain")
        digest = sha256_hex(line)
        records.append(LedgerRecord(seq=index, hash=digest, payload=MappingProxyType(payload)))
        expected_prev = digest
    return tuple(records)


def _parse_ts(value: str | None) -> datetime:
    if value is None:
        raise ValueError("missing timestamp")
    return datetime.strptime(value, _TS_FORMAT).replace(tzinfo=UTC)


def _reasons(
    record: LedgerRecord,
    rules_by_seq: Mapping[int, LedgerRecord],
    reveal_at: datetime | None,
) -> tuple[str, ...]:
    """Why ``record`` is not a valid lock (empty tuple means valid)."""
    payload = record.payload
    try:
        locked_at = _parse_ts(payload.get("locked_at"))
        epr = _parse_ts(payload.get("earliest_plausible_reveal"))
        rules_seq = int(payload["rules_seq"])
        rules_hash = payload["rules_hash"]
        payload["model_version"]
    except (ValueError, KeyError):
        return (REASON_MALFORMED,)
    reasons: list[str] = []
    rules = rules_by_seq.get(rules_seq)
    if rules is None or rules.seq >= record.seq or rules.hash != rules_hash:
        reasons.append(REASON_RULES_BINDING)
    if not locked_at < epr:
        reasons.append(REASON_PAST_EPR)
    if reveal_at is not None and not locked_at < reveal_at:
        reasons.append(REASON_VOID)
    return tuple(reasons)


def derive(
    records: Sequence[LedgerRecord],
    tickers: Iterable[str],
    quarter: FiscalQuarter,
    reveal_at: Mapping[str, datetime | None] | None = None,
) -> tuple[OfficialCall, ...]:
    """One ``OfficialCall`` per ticker, in the order given. Pure: no I/O, no clock, no mutation.

    ``reveal_at`` maps a ticker to its known actual reveal instant (UTC), or ``None``/absent
    while no reveal event is known; then only the record's own earliest plausible reveal applies.
    """
    label = quarter.label
    known_reveal = reveal_at or {}
    rules_by_seq = {r.seq: r for r in records if r.payload.get("record_kind") == "rules"}
    calls: list[OfficialCall] = []
    for ticker in tickers:
        mine = [
            r
            for r in records
            if r.payload.get("ticker") == ticker and r.payload.get("fiscal_quarter") == label
        ]
        predictions = [r for r in mine if r.payload.get("record_kind") == "prediction"]
        gaps = [r for r in mine if r.payload.get("record_kind") == "gap"]
        valid: list[LedgerRecord] = []
        found: list[tuple[int, str]] = []
        for record in predictions:
            reasons = _reasons(record, rules_by_seq, known_reveal.get(ticker))
            if not reasons:
                valid.append(record)
            elif REASON_VOID in reasons:
                found.append((record.seq, f"VOID seq={record.seq}: {', '.join(reasons)}"))
            else:
                found.append((record.seq, f"invalid seq={record.seq}: {', '.join(reasons)}"))
        for gap in gaps:
            code = gap.payload.get("reason_code", "none")
            found.append(
                (
                    gap.seq,
                    f"gap seq={gap.seq} reason_code={code}: a gap is not a lock; voids nothing",
                )
            )
        notes = [text for _, text in sorted(found)]
        official = max(valid, key=lambda r: r.seq) if valid else None
        per_model: dict[str, LedgerRecord] = {}
        for record in sorted(valid, key=lambda r: r.seq):
            per_model[record.payload["model_version"]] = record
        if official is None:
            notes.append(
                f"no valid lock: {len(predictions)} prediction record(s) examined, "
                f"{len(predictions) - len(valid)} not valid, {len(gaps)} gap record(s)"
            )
        calls.append(
            OfficialCall(
                ticker=ticker,
                quarter=label,
                official=official,
                notes=tuple(notes),
                per_model=MappingProxyType(per_model),
            )
        )
    return tuple(calls)
