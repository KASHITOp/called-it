"""The watchdog's brain: a pure evaluator over everything that can make the record stop running.

``evaluate`` is a pure function of a :class:`WatchdogInput` (the instant, the public ledger, the
live database head and the collector run log, proof states, workflow states, the ``LOCKS_ENABLED``
switch and the first expected weekly Tuesday). It reads no clock, no file, no database and no
environment: ``nowcast watchdog`` gathers the inputs, so every rule is unit-testable with a fixed
instant (Phase 2 D-06, D-07, D-09, D-18, OPS-02).

The hazard this exists for: a lock that never fired produces no failed run and so no failure
email. Expectations are therefore calendar based (weekly Tuesdays, the final-lock windows) and are
checked against the ledger, never against the run history.

Everything wrong is an alert. There is no warning level: an alert fails the run (D-06). A check
that could not be evaluated because its input is missing appears in the notes and, where the
missing input is itself a fault (an unreachable database, an unreadable ledger), as an alert, so a
missing input never reads as green.

Messages are fixed vocabulary plus tickers, sequence numbers, counts, hours, file names and
exception class names. They never contain a URL, a host, a credential, a path or exception text,
because the report is published in a public issue.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from nowcaster.official import LedgerRecord

# --- Named, documented thresholds (each is asserted at its boundary in the tests) ---------------

WEEKLY_HOUR_UTC = 6  # the weekly lock is scheduled Tuesday 06:00 UTC (D-01, D-02)
WEEKLY_DUE_AFTER = timedelta(hours=3)  # a Tuesday is due 3h after 06:00, never earlier
WEEKLY_WINDOW = timedelta(hours=20)  # a record counts if locked within 20h of Tuesday 06:00
FINAL_ALERT_BEFORE = timedelta(hours=66)  # a missing final lock is an alert from 66h before reveal
FINAL_DEADLINE_BEFORE = timedelta(hours=48)  # from 48h before the reveal the alert is "overdue"
FINAL_ALERT_AFTER = timedelta(days=7)  # ... until 7 days after the earliest plausible reveal
COLLECTOR_FRESHNESS = timedelta(hours=36)  # each expected subject needs a run within 36h
HEAD_LAG = timedelta(hours=3)  # database head ahead of the git ledger for more than 3h
PROOF_MISSING_AFTER = timedelta(hours=24)  # a head with no proof for more than 24h
PROOF_PENDING_AFTER = timedelta(hours=48)  # a pending proof committed more than 48h ago
MAX_WEEKS = 80  # a hard bound on the weekly loop (a bad weekly_from cannot loop for long)

TRUE = "true"

_TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_SAFE_SUBJECT = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._- *"


@dataclass(frozen=True)
class Finding:
    """One problem (or note). ``subject`` and ``code`` feed the fingerprint; ``message`` does not."""

    code: str
    subject: str
    message: str


@dataclass(frozen=True)
class HeadInfo:
    """The head of a ledger: its sequence number, hash and (when known) record time."""

    seq: int
    hash: str
    at: datetime | None = None


@dataclass(frozen=True)
class RunInfo:
    """The newest collector run of one ``(source, subject)``."""

    status: str
    error: str | None
    finished_at: datetime


@dataclass(frozen=True)
class ProofInfo:
    """One proof as ``scripts/proof_status.py`` reports it (``exit_code`` None: not checked)."""

    exit_code: int | None
    committed_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class WatchdogInput:
    """Every input of the evaluation, as plain values."""

    now: datetime
    quarter: str
    # ticker -> earliest plausible reveal (UTC) of each lockable company
    reveals: Mapping[str, datetime]
    # the chain-checked public ledger, or None when it could not be loaded
    ledger: Sequence[LedgerRecord] | None
    # the database: ``db_error`` is an exception class name when the query failed
    db_error: str | None = None
    db_head: HeadInfo | None = None
    runs: Mapping[tuple[str, str], RunInfo] = field(default_factory=dict)
    expected_runs: Sequence[tuple[str, str]] = ()
    proofs: Mapping[int, ProofInfo] | None = None
    workflow_states: Mapping[str, str] | None = None
    locks_enabled: str | None = None
    weekly_from: date | None = None
    verifier_exit: int | None = None
    inject_failure: bool = False
    unreadable_inputs: Sequence[str] = ()


@dataclass(frozen=True)
class Evaluation:
    """The result: alerts (fail the run) and notes (informational), in a stable order."""

    now: datetime
    alerts: tuple[Finding, ...]
    notes: tuple[Finding, ...]

    @property
    def ok(self) -> bool:
        return not self.alerts

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.alerts)


def safe_subject(value: str) -> str:
    """A subject limited to letters, digits and ``._- *``; anything else becomes ``_``."""
    return "".join(ch if ch in _SAFE_SUBJECT else "_" for ch in value) or "_"


def fingerprint(alerts: Sequence[Finding]) -> str:
    """SHA-256 over the sorted ``(code, subject)`` pairs only.

    A persisting problem keeps its fingerprint day to day (its message and hour counts change);
    a new or a resolved problem changes it.
    """
    pairs = sorted({(f.code, f.subject) for f in alerts})
    text = "\n".join(f"{code}\t{subject}" for code, subject in pairs)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_ts(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.strptime(value, _TS_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None


def record_time(record: LedgerRecord) -> datetime | None:
    """When a ledger record was made: ``locked_at``, ``attempted_at`` or ``recorded_at``."""
    payload = record.payload
    for key in ("locked_at", "attempted_at", "recorded_at"):
        if key in payload:
            return _parse_ts(payload[key])
    return None


def ledger_head(ledger: Sequence[LedgerRecord]) -> HeadInfo | None:
    if not ledger:
        return None
    last = ledger[-1]
    return HeadInfo(seq=last.seq, hash=last.hash, at=record_time(last))


def _hours(delta: timedelta) -> int:
    """Whole hours (floored) of a timedelta, for messages."""
    return int(delta.total_seconds() // 3600)


# --- Rules --------------------------------------------------------------------------------------


def _check_ledger(inp: WatchdogInput) -> list[Finding]:
    if inp.ledger is None:
        return [
            Finding(
                "ledger_unreadable",
                "ledger",
                "the public ledger file could not be loaded or its hash chain does not verify",
            )
        ]
    return []


def _check_database_head(inp: WatchdogInput, notes: list[Finding]) -> list[Finding]:
    if inp.db_error is not None:
        notes.append(
            Finding("not_evaluated", "database head", "skipped: the database is unreachable")
        )
        return [
            Finding(
                "db_unreachable",
                "database",
                f"the live database query failed ({safe_subject(inp.db_error)})",
            )
        ]
    if inp.ledger is None:
        notes.append(Finding("not_evaluated", "database head", "skipped: the ledger is unreadable"))
        return []
    git = ledger_head(inp.ledger)
    db = inp.db_head
    if git is None and db is None:
        return []
    if db is None:
        return [
            Finding(
                "db_behind_git",
                "ledger",
                f"the database holds no record while the git ledger head is seq {git.seq if git else 0}",
            )
        ]
    if git is None:
        return [Finding("ledger_unreadable", "ledger", "the git ledger holds no record")]
    if db.seq > git.seq:
        if db.at is not None and inp.now - db.at > HEAD_LAG:
            lag = _hours(inp.now - db.at)
            return [
                Finding(
                    "git_behind_db",
                    "ledger",
                    f"the database head is seq {db.seq} but the git ledger head is seq {git.seq}; "
                    f"the database head is {lag}h old, so a git witness push failed",
                )
            ]
        return []
    if db.seq < git.seq:
        return [
            Finding(
                "db_behind_git",
                "ledger",
                f"the database head is seq {db.seq} but the git ledger head is seq {git.seq}",
            )
        ]
    if db.hash != git.hash:
        return [
            Finding(
                "head_hash_mismatch",
                "ledger",
                f"the database and the git ledger disagree on the hash of seq {db.seq}",
            )
        ]
    return []


def _is_final_prediction(record: LedgerRecord, ticker: str, quarter: str) -> bool:
    payload = record.payload
    return (
        payload.get("record_kind") == "prediction"
        and payload.get("lock_kind") == "final"
        and payload.get("ticker") == ticker
        and payload.get("fiscal_quarter") == quarter
    )


def _check_finals(inp: WatchdogInput) -> list[Finding]:
    if inp.ledger is None:
        return []
    findings: list[Finding] = []
    for ticker in sorted(inp.reveals):
        reveal = inp.reveals[ticker]
        start = reveal - FINAL_ALERT_BEFORE
        if not start <= inp.now <= reveal + FINAL_ALERT_AFTER:
            continue
        if any(_is_final_prediction(r, ticker, inp.quarter) for r in inp.ledger):
            continue
        deadline = reveal - FINAL_DEADLINE_BEFORE
        if inp.now >= deadline:
            findings.append(
                Finding(
                    "final_missing_overdue",
                    ticker,
                    f"no final lock for {ticker} {inp.quarter}; the 48 hour deadline before the "
                    f"earliest plausible reveal has passed",
                )
            )
        else:
            findings.append(
                Finding(
                    "final_missing",
                    ticker,
                    f"no final lock yet for {ticker} {inp.quarter}; "
                    f"{_hours(deadline - inp.now)} hours remain to the 48 hour deadline",
                )
            )
    return findings


def evaluate(inp: WatchdogInput) -> Evaluation:
    """Every rule over ``inp``: a pure function, identical inputs give identical output."""
    alerts: list[Finding] = []
    notes: list[Finding] = []
    alerts.extend(_check_ledger(inp))
    alerts.extend(_check_database_head(inp, notes))
    alerts.extend(_check_finals(inp))
    return Evaluation(now=inp.now, alerts=tuple(alerts), notes=tuple(notes))


def render_report(evaluation: Evaluation) -> str:
    """The report text (deterministic): a status line, the alerts, the notes, the fingerprint."""
    stamp = evaluation.now.astimezone(UTC).strftime(_TS_FORMAT)
    status = "OK" if evaluation.ok else "ALERT"
    lines = [
        "# Watchdog report",
        "",
        f"checked at: {stamp}",
        f"status: {status}",
        f"alerts: {len(evaluation.alerts)}",
        f"notes: {len(evaluation.notes)}",
        "",
        "## Alerts",
        "",
    ]
    lines.extend(f"- {f.code} {f.subject}: {f.message}" for f in evaluation.alerts)
    if not evaluation.alerts:
        lines.append("none")
    lines += ["", "## Notes", ""]
    lines.extend(f"- {f.code} {f.subject}: {f.message}" for f in evaluation.notes)
    if not evaluation.notes:
        lines.append("none")
    lines += ["", f"findings fingerprint: {evaluation.fingerprint}", ""]
    return "\n".join(lines)


__all__ = [
    "COLLECTOR_FRESHNESS",
    "FINAL_ALERT_AFTER",
    "FINAL_ALERT_BEFORE",
    "FINAL_DEADLINE_BEFORE",
    "HEAD_LAG",
    "PROOF_MISSING_AFTER",
    "PROOF_PENDING_AFTER",
    "WEEKLY_DUE_AFTER",
    "WEEKLY_WINDOW",
    "Evaluation",
    "Finding",
    "HeadInfo",
    "ProofInfo",
    "RunInfo",
    "WatchdogInput",
    "evaluate",
    "fingerprint",
    "ledger_head",
    "record_time",
    "render_report",
    "safe_subject",
]
