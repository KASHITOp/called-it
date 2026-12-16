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
missing input is itself a fault (an unreachable database, an unreadable ledger, a production lock
caller that cannot be read), as an alert, so a missing input never reads as green.

Two guards protect the D-19 rehearsal carve-out and are independent of the switch, the mode and
the clock where stated:

- ``check_lock_callers`` (guardrail 3): each production lock caller must exist, be active and call
  ``lock.yml`` with the literal ``mode: live``. A caller switched to rehearsal would keep every
  other check green while the official lock went to the scratch ledger.
- ``check_rehearsal_callers`` (deletion backstop): once ``LOCKS_ENABLED`` is true, no rehearsal or
  scratch caller of ``lock.yml`` may remain among the workflow files.

Messages are fixed vocabulary plus tickers, sequence numbers, counts, hours, file names and
exception class names. They never contain a URL, a host, a credential, a path or exception text,
because the report is published in a public issue.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

from nowcaster.official import LedgerRecord

# --- Named, documented thresholds (each is asserted at its boundary in the tests) ---------------

WEEKLY_HOUR_UTC = 6  # the weekly lock is scheduled Tuesday 06:00 UTC (D-01, D-02)
WEEKLY_DUE_AFTER = timedelta(hours=3)  # a Tuesday is due 3h after 06:00, never earlier
# A record counts if locked within 36h of Tuesday 06:00. GitHub has started scheduled runs here
# up to 20h12m late (15 Dec 2026 weekly lock: 19h42m), so 20h was too tight to tell a late lock
# from a missing one; 36h stays well inside the week.
WEEKLY_WINDOW = timedelta(hours=36)
FINAL_ALERT_BEFORE = timedelta(
    hours=112
)  # a missing final lock is an alert from 112h before reveal
FINAL_DEADLINE_BEFORE = timedelta(hours=48)  # from 48h before the reveal the alert is "overdue"
FINAL_ALERT_AFTER = timedelta(days=7)  # ... until 7 days after the earliest plausible reveal
COLLECTOR_FRESHNESS = timedelta(hours=36)  # each expected subject needs a run within 36h
HEAD_LAG = timedelta(hours=3)  # database head ahead of the git ledger for more than 3h
PROOF_MISSING_AFTER = timedelta(hours=24)  # a head with no proof for more than 24h
PROOF_PENDING_AFTER = timedelta(hours=48)  # a pending proof committed more than 48h ago
MAX_WEEKS = 80  # a hard bound on the weekly loop (a bad weekly_from cannot loop for long)

TRUE = "true"
PRODUCTION_LOCK_CALLERS = ("final-lock-a.yml", "final-lock-b.yml")
LOCK_WORKFLOW_USES = "./.github/workflows/lock.yml"
LIVE_MODE = "live"
ACTIVE_STATE = "active"

_TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_SAFE_SUBJECT = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._- *"
_JOBS_RE = re.compile(r"jobs:\s*(#.*)?")
_JOB_HEADER_RE = re.compile(r"[A-Za-z0-9_-]+:\s*(#.*)?")
_WITH_RE = re.compile(r"with:\s*(#.*)?")
_MODE_RE = re.compile(r"mode:(.*)")
_CALLS_LOCK_RE = re.compile(
    r"(-\s+)?uses:\s*['\"]?\./\.github/workflows/lock\.ya?ml['\"]?\s*(#.*)?"
)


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
    # the latest run of the nearest earlier UTC day (None: there is none), for the two-day rule
    previous: RunInfo | None = None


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
    # file name -> text of each production lock caller (None: missing or unreadable)
    lock_callers: Mapping[str, str | None]
    # file name -> text of every workflow file (None text: unreadable); None: directory unlistable
    workflow_files: Mapping[str, str | None] | None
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


def _switch_is_true(value: str | None) -> bool:
    """Exactly ``true``: how every workflow compares it (``[ "$LOCKS_ENABLED" != "true" ]``)."""
    return value == TRUE


# --- Lock-caller guard (D-19 guardrail 3) -------------------------------------------------------


def _significant(text: str) -> list[tuple[int, str]]:
    """``(indent, stripped line)`` for every line that is neither blank nor a comment."""
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append((len(raw) - len(raw.lstrip(" ")), stripped))
    return lines


def _job_bodies(lines: list[tuple[int, str]]) -> list[list[tuple[int, str]]] | None:
    """The body lines of each job under the top-level ``jobs:`` key (None when malformed)."""
    start = next(
        (i for i, (indent, text) in enumerate(lines) if indent == 0 and _JOBS_RE.fullmatch(text)),
        None,
    )
    if start is None:
        return None
    block: list[tuple[int, str]] = []
    for indent, text in lines[start + 1 :]:
        if indent == 0:
            break
        block.append((indent, text))
    if not block:
        return None
    job_indent = block[0][0]
    bodies: list[list[tuple[int, str]]] = []
    for indent, text in block:
        if indent < job_indent:
            return None
        if indent == job_indent:
            if _JOB_HEADER_RE.fullmatch(text) is None:
                return None
            bodies.append([])
        else:
            bodies[-1].append((indent, text))
    return bodies


def caller_mode(text: str) -> str | None:
    """The raw ``mode`` value of the one job that calls the local ``lock.yml``, or None.

    A pure, line-based reader (no YAML library). Comment lines are ignored. The job is the one
    whose direct ``uses:`` is exactly ``./.github/workflows/lock.yml``; there must be exactly one
    such job, with exactly one ``with:`` block holding exactly one ``mode:`` key. The value is
    returned stripped of surrounding whitespace and otherwise untouched, so a quoted value, an
    expression or a trailing comment is never mistaken for the bare word. Anything that cannot
    be located (no jobs, no caller, two callers, no ``with:``, no or two ``mode`` keys) is None.
    """
    bodies = _job_bodies(_significant(text))
    if bodies is None:
        return None
    callers = []
    for body in bodies:
        if not body:
            continue
        key_indent = body[0][0]
        direct = [t for indent, t in body if indent == key_indent]
        if any(t.startswith("uses:") and t[5:].strip() == LOCK_WORKFLOW_USES for t in direct):
            callers.append(body)
    if len(callers) != 1:
        return None
    body = callers[0]
    key_indent = body[0][0]
    withs = [
        i for i, (indent, t) in enumerate(body) if indent == key_indent and _WITH_RE.fullmatch(t)
    ]
    if len(withs) != 1:
        return None
    block: list[tuple[int, str]] = []
    for indent, t in body[withs[0] + 1 :]:
        if indent <= key_indent:
            break
        block.append((indent, t))
    if not block:
        return None
    inner = block[0][0]
    values = [
        match.group(1).strip()
        for indent, t in block
        if indent == inner and (match := _MODE_RE.fullmatch(t))
    ]
    return values[0] if len(values) == 1 else None


def check_lock_callers(
    callers: Mapping[str, str | None], states: Mapping[str, str] | None
) -> tuple[Finding, ...]:
    """One pass per production lock caller (D-19 guardrail 3), independent of switch, mode, clock.

    ``lock_caller_missing``: the file is absent or unreadable (nothing else is said about it).
    ``lock_caller_disabled``: its workflow state is anything but ``active`` (``unlisted`` when the
    supplied states do not mention it). ``lock_caller_not_live``: the job calling ``lock.yml`` does
    not carry the literal ``mode: live``. ``states`` None means "not evaluated" (the caller of this
    function adds the note); the file checks still run.
    """
    findings: list[Finding] = []
    for name in PRODUCTION_LOCK_CALLERS:
        text = callers.get(name)
        if text is None:
            findings.append(
                Finding(
                    "lock_caller_missing",
                    name,
                    f"the production lock caller {name} is missing or could not be read",
                )
            )
            continue
        if states is not None:
            state = states.get(name)
            if state != ACTIVE_STATE:
                shown = "unlisted" if state is None else safe_subject(state)
                findings.append(
                    Finding(
                        "lock_caller_disabled",
                        name,
                        f"the production lock caller {name} is not active (state {shown})",
                    )
                )
        if caller_mode(text) != LIVE_MODE:
            findings.append(
                Finding(
                    "lock_caller_not_live",
                    name,
                    f"the production lock caller {name} does not call the lock workflow "
                    f"with the literal mode live",
                )
            )
    return tuple(findings)


def _calls_lock_workflow(text: str | None) -> bool:
    if text is None:
        return False
    return any(_CALLS_LOCK_RE.fullmatch(t) for _, t in _significant(text))


def check_rehearsal_callers(
    workflow_files: Mapping[str, str | None] | None, locks_enabled: str | None
) -> tuple[Finding, ...]:
    """The D-19 deletion backstop: no rehearsal or scratch caller of ``lock.yml`` once live.

    Silent unless the switch is true (compared stripped and lower-cased, because GitHub's ``==``
    is case-insensitive): Plan 02-14's temporary scratch callers legitimately sit on main during
    the rehearsal. With the switch true, every file that is not a production caller and either
    has ``rehearsal`` or ``scratch`` in its name (any case) or carries a non-comment
    ``uses: ./.github/workflows/lock.yml`` line is one finding, in file-name order. Never depends
    on the mode or the clock, and a finding names the file only.
    """
    if workflow_files is None or locks_enabled is None:
        return ()
    if locks_enabled.strip().lower() != TRUE:
        return ()
    findings: list[Finding] = []
    for name in sorted(workflow_files):
        if name in PRODUCTION_LOCK_CALLERS:
            continue
        lowered = name.lower()
        if (
            "rehearsal" in lowered
            or "scratch" in lowered
            or _calls_lock_workflow(workflow_files[name])
        ):
            shown = safe_subject(name)
            findings.append(
                Finding(
                    "rehearsal_caller_present",
                    shown,
                    f"a rehearsal or scratch caller of the lock workflow ({shown}) is present "
                    f"while the switch is on, remove it",
                )
            )
    return tuple(findings)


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
    if git is None:
        return [Finding("ledger_unreadable", "ledger", "the git ledger holds no record")]
    if db is None:
        return [
            Finding(
                "db_behind_git",
                "ledger",
                f"the database holds no record but the git ledger head is seq {git.seq}",
            )
        ]
    if db.seq > git.seq:
        if db.at is not None and inp.now - db.at > HEAD_LAG:
            return [
                Finding(
                    "git_behind_db",
                    "ledger",
                    f"the database head is seq {db.seq} but the git ledger head is seq {git.seq}; "
                    f"the database head is {_hours(inp.now - db.at)}h old, "
                    f"so a git witness push failed",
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


def _due_tuesdays(weekly_from: date, now: datetime) -> list[datetime]:
    """Tuesday 06:00 UTC on or after ``weekly_from``, each already ``WEEKLY_DUE_AFTER`` old."""
    first_day = weekly_from + timedelta(days=(1 - weekly_from.weekday()) % 7)
    start = datetime.combine(first_day, time(WEEKLY_HOUR_UTC), tzinfo=UTC)
    due: list[datetime] = []
    for week in range(MAX_WEEKS):
        tuesday = start + timedelta(weeks=week)
        if tuesday + WEEKLY_DUE_AFTER > now:
            break
        due.append(tuesday)
    return due


def _weekly_hits(
    ledger: Sequence[LedgerRecord], ticker: str, quarter: str, tuesday: datetime
) -> tuple[bool, bool]:
    """``(has prediction, has gap)`` among weekly records of the ticker within the window."""
    prediction = gap = False
    for record in ledger:
        payload = record.payload
        if (
            payload.get("lock_kind") != "weekly"
            or payload.get("ticker") != ticker
            or payload.get("fiscal_quarter") != quarter
        ):
            continue
        stamp = record_time(record)
        if stamp is None or not tuesday <= stamp <= tuesday + WEEKLY_WINDOW:
            continue
        kind = payload.get("record_kind")
        prediction = prediction or kind == "prediction"
        gap = gap or kind == "gap"
    return prediction, gap


def _check_weekly(inp: WatchdogInput) -> list[Finding]:
    if inp.ledger is None or inp.weekly_from is None:
        return []
    findings: list[Finding] = []
    for tuesday in _due_tuesdays(inp.weekly_from, inp.now):
        day = tuesday.date().isoformat()
        for ticker in sorted(inp.reveals):
            if not tuesday < inp.reveals[ticker]:
                continue  # after the reveal a lock is refused: nothing is expected any more
            prediction, gap = _weekly_hits(inp.ledger, ticker, inp.quarter, tuesday)
            if prediction:
                continue
            if gap:
                findings.append(
                    Finding(
                        "weekly_gap",
                        f"{ticker} {day}",
                        f"the weekly lock for {ticker} on {day} ran but wrote a gap record, "
                        f"not a prediction",
                    )
                )
            else:
                findings.append(
                    Finding(
                        "weekly_missing",
                        f"{ticker} {day}",
                        f"no weekly lock record for {ticker} on {day}",
                    )
                )
    return findings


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
        if not reveal - FINAL_ALERT_BEFORE <= inp.now <= reveal + FINAL_ALERT_AFTER:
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


def _check_switch(inp: WatchdogInput) -> list[Finding]:
    """The switch must be exactly true whenever a lock was or is due (never silent)."""
    on = _switch_is_true(inp.locks_enabled)
    findings: list[Finding] = []
    if on and inp.weekly_from is None:
        findings.append(
            Finding(
                "weekly_from_unset",
                "WEEKLY_FROM",
                "the switch is on but the first expected weekly Tuesday is not set, "
                "so no weekly lock is being checked",
            )
        )
    if on:
        return findings
    due: list[str] = []
    if inp.weekly_from is not None:
        for tuesday in _due_tuesdays(inp.weekly_from, inp.now):
            if any(tuesday < reveal for reveal in inp.reveals.values()):
                due.append(f"weekly {tuesday.date().isoformat()}")
    for ticker in sorted(inp.reveals):
        reveal = inp.reveals[ticker]
        if reveal - FINAL_ALERT_BEFORE <= inp.now < reveal:
            due.append(f"final {ticker}")
    if due:
        findings.append(
            Finding(
                "locks_switch_off",
                "LOCKS_ENABLED",
                f"the switch is not true while locks were due: {', '.join(due)}",
            )
        )
    return findings


def _check_collectors(inp: WatchdogInput, notes: list[Finding]) -> list[Finding]:
    if inp.db_error is not None:
        notes.append(Finding("not_evaluated", "collectors", "skipped: the database is unreachable"))
        return []
    if not inp.expected_runs:
        notes.append(
            Finding("not_evaluated", "collectors", "skipped: no expected collector subjects")
        )
        return []
    findings: list[Finding] = []
    for source, subject in inp.expected_runs:
        name = safe_subject(f"{source} {subject}")
        run = inp.runs.get((source, subject))
        if run is None:
            findings.append(
                Finding("collector_missing", name, f"no run of {name} is recorded at all")
            )
        elif inp.now - run.finished_at > COLLECTOR_FRESHNESS:
            findings.append(
                Finding(
                    "collector_stale",
                    name,
                    f"the newest run of {name} finished {_hours(inp.now - run.finished_at)}h ago, "
                    f"older than 36 hours",
                )
            )
        elif run.status not in ("ok", "unavailable"):
            code = safe_subject(run.error or "none")
            prior = run.previous
            if prior is not None and prior.status not in ("ok", "unavailable"):
                prior_code = safe_subject(prior.error or "none")
                findings.append(
                    Finding(
                        "collector_failed",
                        name,
                        f"the newest two daily runs of {name} both failed "
                        f"({prior_code}, then {code})",
                    )
                )
            else:
                # one transient failure is recorded and shown, never an alert (two days running is)
                notes.append(
                    Finding(
                        "collector_failed_once",
                        name,
                        f"the newest run of {name} {run.status} ({code}); one failure is a note, "
                        f"a second day in a row is an alert",
                    )
                )
    return findings


def _check_proofs(inp: WatchdogInput, notes: list[Finding]) -> list[Finding]:
    if inp.proofs is None:
        notes.append(Finding("not_evaluated", "proofs", "skipped: no proof status was supplied"))
        return []
    findings: list[Finding] = []
    head = ledger_head(inp.ledger) if inp.ledger is not None else None
    if head is not None and head.seq not in inp.proofs:
        if head.at is None:
            notes.append(
                Finding("not_evaluated", "proofs", "skipped: the head record time is unknown")
            )
        elif inp.now - head.at > PROOF_MISSING_AFTER:
            findings.append(
                Finding(
                    "proof_missing",
                    f"seq {head.seq}",
                    f"the head (seq {head.seq}) has no timestamp proof "
                    f"{_hours(inp.now - head.at)}h after it was locked",
                )
            )
    for seq in sorted(inp.proofs):
        proof = inp.proofs[seq]
        subject = f"seq {seq}"
        if proof.exit_code is None:
            notes.append(Finding("proof_not_checked", subject, f"proof {seq} was not checked"))
        elif proof.exit_code == 0:
            continue
        elif proof.exit_code == 2:
            if proof.committed_at is None:
                findings.append(
                    Finding(
                        "proof_commit_unknown",
                        subject,
                        f"proof {seq} is pending and its commit time is unknown",
                    )
                )
            elif inp.now - proof.committed_at > PROOF_PENDING_AFTER:
                findings.append(
                    Finding(
                        "proof_pending_overdue",
                        subject,
                        f"proof {seq} has been pending for "
                        f"{_hours(inp.now - proof.committed_at)}h, longer than 48 hours",
                    )
                )
            else:
                notes.append(
                    Finding(
                        "proof_pending",
                        subject,
                        f"proof {seq} is pending for "
                        f"{_hours(inp.now - proof.committed_at)}h, within 48 hours",
                    )
                )
        else:
            findings.append(
                Finding("proof_check_failed", subject, f"the explorer check of proof {seq} failed")
            )
    return findings


def _check_workflows(inp: WatchdogInput) -> list[Finding]:
    if inp.workflow_states is None:
        return []
    findings: list[Finding] = []
    for name in sorted(inp.workflow_states):
        if name in PRODUCTION_LOCK_CALLERS:
            continue  # the lock-caller rule owns them: one finding per fact
        state = inp.workflow_states[name]
        if state != ACTIVE_STATE:
            shown = safe_subject(name)
            findings.append(
                Finding(
                    "workflow_not_active",
                    shown,
                    f"the workflow {shown} is not active (state {safe_subject(state)})",
                )
            )
    return findings


def _check_verifier(inp: WatchdogInput) -> list[Finding]:
    if inp.verifier_exit is None:
        return [
            Finding(
                "verifier_not_run",
                "verify_ledger",
                "the ledger verifier result was not supplied, so it did not run",
            )
        ]
    if inp.verifier_exit != 0:
        return [
            Finding(
                "ledger_verifier_failed",
                "verify_ledger",
                f"the ledger verifier exited {inp.verifier_exit}",
            )
        ]
    return []


def evaluate(inp: WatchdogInput) -> Evaluation:
    """Every rule over ``inp``: a pure function, identical inputs give identical output."""
    alerts: list[Finding] = []
    notes: list[Finding] = []
    alerts.extend(
        Finding(
            "input_unreadable", safe_subject(name), f"the input {safe_subject(name)} is unreadable"
        )
        for name in sorted(inp.unreadable_inputs)
    )
    alerts.extend(_check_ledger(inp))
    alerts.extend(_check_database_head(inp, notes))
    alerts.extend(_check_weekly(inp))
    alerts.extend(_check_finals(inp))
    alerts.extend(_check_switch(inp))
    alerts.extend(_check_collectors(inp, notes))
    alerts.extend(_check_proofs(inp, notes))
    alerts.extend(_check_workflows(inp))
    alerts.extend(check_lock_callers(inp.lock_callers, inp.workflow_states))
    if inp.workflow_states is None:
        notes.append(
            Finding(
                "not_evaluated",
                "workflow states",
                "caller states were not evaluated and scheduled workflows were not checked",
            )
        )
    alerts.extend(check_rehearsal_callers(inp.workflow_files, inp.locks_enabled))
    if inp.workflow_files is None and (
        inp.locks_enabled is not None and inp.locks_enabled.strip().lower() == TRUE
    ):
        notes.append(
            Finding("not_evaluated", "workflow files", "workflow files were not evaluated")
        )
    alerts.extend(_check_verifier(inp))
    if inp.inject_failure:
        alerts.append(
            Finding("injected_failure", "rehearsal", "a deliberate failure was injected (D-08)")
        )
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
    "PRODUCTION_LOCK_CALLERS",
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
    "caller_mode",
    "check_lock_callers",
    "check_rehearsal_callers",
    "evaluate",
    "fingerprint",
    "ledger_head",
    "record_time",
    "render_report",
    "safe_subject",
]
