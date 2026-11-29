"""Keep exactly one GitHub issue per persisting watchdog problem (D-06).

    python3 scripts/watchdog_issue.py --report build/watchdog-report.md --exit-code 1 \
        [--rehearsal] [--assignee LOGIN]

The report is the file ``nowcast watchdog`` wrote. This script reads three facts from it, the
alert count, the findings fingerprint and the text itself, and then does one of four things:

- no open issue and no alerts: nothing;
- no open issue and alerts: create ONE issue (label ``watchdog``, assigned when asked);
- an open issue and a different fingerprint: add one comment (a persisting problem with the
  same fingerprint adds nothing, so a long outage is one issue and no spam);
- an open issue and no alerts: close it with a short fixed comment (the first clean run).

The fingerprint is kept in the issue body, and in every later comment, as an HTML comment
marker, so the next run reads it back without any other state.

Scoping: a live run only sees open issues labelled ``watchdog`` and NOT ``rehearsal``; a
rehearsal run only sees issues labelled both. A rehearsal can therefore never update or close a
live alert, and a live run never touches a rehearsal one.

Safety: everything that reaches GitHub is the report file (through ``--body-file``) or a fixed
string; no report text is ever put on a command line. A report over 60 KB, or one containing
``http`` or an at sign (a link or a mention in a public issue), is refused before any gh call. An
exit code that is not 0 or 1, or that disagrees with the report's alert count, is refused and
never closes an issue. Standard library only; GH_TOKEN comes from the environment of the gh CLI
and is never read or printed here.

Exit codes: 0 done, 1 a gh call failed, 2 refused (bad arguments or an unusable report).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

EXIT_OK = 0
EXIT_GH_FAILED = 1
EXIT_REFUSED = 2

LABEL_WATCHDOG = "watchdog"
LABEL_REHEARSAL = "rehearsal"
LABEL_DESCRIPTIONS = {
    LABEL_WATCHDOG: "Raised by the daily watchdog run",
    LABEL_REHEARSAL: "Raised by a rehearsal watchdog run on scratch data",
}
LABEL_COLORS = {LABEL_WATCHDOG: "B60205", LABEL_REHEARSAL: "FBCA04"}
CLEAN_COMMENT = "The watchdog's latest run found no alerts. Closing this issue."

MAX_REPORT_BYTES = 60 * 1024
GH_TIMEOUT_SECONDS = 90
ISSUE_LIST_LIMIT = "100"

_FINGERPRINT_LINE = re.compile(r"(?m)^findings fingerprint: ([0-9a-f]{64})$")
_ALERTS_LINE = re.compile(r"(?m)^alerts: ([0-9]{1,6})$")
_MARKER = re.compile(r"<!-- watchdog-fingerprint: ([0-9a-f]{64}) -->")
_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")

Runner = Callable[[Sequence[str]], str]


class GhError(RuntimeError):
    """A gh call failed. The message never carries the command line."""


class Refused(ValueError):
    """The input is not safe or not usable; nothing was sent to GitHub."""


@dataclass(frozen=True)
class Issue:
    number: int
    labels: frozenset[str]
    body: str
    comments: tuple[str, ...]


def marker(fingerprint: str) -> str:
    return f"<!-- watchdog-fingerprint: {fingerprint} -->"


def parse_marker(text: str) -> str | None:
    """The last fingerprint marker in ``text``, or None."""
    found = _MARKER.findall(text)
    return found[-1] if found else None


def recorded_fingerprint(issue: Issue) -> str | None:
    """The fingerprint of the latest comment that has a marker, else the body's, else None."""
    for comment in reversed(issue.comments):
        value = parse_marker(comment)
        if value is not None:
            return value
    return parse_marker(issue.body)


def scope(issues: Sequence[Issue], *, rehearsal: bool) -> list[Issue]:
    """The open issues a run of this kind may touch (see the module docstring)."""
    if rehearsal:
        return [i for i in issues if LABEL_WATCHDOG in i.labels and LABEL_REHEARSAL in i.labels]
    return [i for i in issues if LABEL_WATCHDOG in i.labels and LABEL_REHEARSAL not in i.labels]


def plan_action(open_issues: Sequence[Issue], alerts: int, fingerprint: str) -> str:
    """``noop``, ``create``, ``comment`` or ``close``. Pure; the whole decision lives here."""
    if not open_issues:
        return "create" if alerts > 0 else "noop"
    if alerts == 0:
        return "close"
    if recorded_fingerprint(open_issues[0]) == fingerprint:
        return "noop"
    return "comment"


def title(alerts: int, *, rehearsal: bool) -> str:
    kind = "watchdog (rehearsal)" if rehearsal else "watchdog"
    return f"{kind}: {alerts} alert(s)"


def read_report(path: Path) -> tuple[str, int, str]:
    """``(text, alert count, fingerprint)`` of a safe report, or raise Refused."""
    try:
        size = path.stat().st_size
    except OSError:
        raise Refused("the report file is missing or unreadable") from None
    if size > MAX_REPORT_BYTES:
        raise Refused("the report is larger than 60 KB")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise Refused("the report file is missing or unreadable") from None
    lowered = text.lower()
    if "http" in lowered or "@" in text:
        raise Refused("the report contains a link or an at sign")
    alerts = _ALERTS_LINE.search(text)
    fp = _FINGERPRINT_LINE.search(text)
    if alerts is None or fp is None:
        raise Refused("the report has no alert count or no findings fingerprint line")
    return text, int(alerts.group(1)), fp.group(1)


def check_exit_code(raw: str, alerts: int) -> None:
    if raw not in ("0", "1"):
        raise Refused("the watchdog exit code must be 0 or 1")
    if (raw == "1") != (alerts > 0):
        raise Refused("the watchdog exit code disagrees with the report's alert count")


def default_runner(args: Sequence[str]) -> str:
    try:
        completed = subprocess.run(
            ["gh", *args],
            capture_output=True,
            text=True,
            timeout=GH_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise GhError("gh could not be run or timed out") from None
    if completed.returncode != 0:
        detail = completed.stderr.strip().splitlines()[:3]
        raise GhError("gh failed: " + " | ".join(detail))
    return completed.stdout


def _list_issues(run: Runner) -> list[Issue]:
    raw = run(
        [
            "issue",
            "list",
            "--state",
            "open",
            "--label",
            LABEL_WATCHDOG,
            "--limit",
            ISSUE_LIST_LIMIT,
            "--json",
            "number,labels,body,comments",
        ]
    )
    try:
        data = json.loads(raw or "[]")
    except ValueError:
        raise GhError("gh returned an issue list that is not JSON") from None
    issues = [
        Issue(
            number=int(item["number"]),
            labels=frozenset(label["name"] for label in item.get("labels", [])),
            body=str(item.get("body") or ""),
            comments=tuple(str(c.get("body") or "") for c in item.get("comments", [])),
        )
        for item in data
    ]
    return sorted(issues, key=lambda i: i.number)


def _ensure_labels(run: Runner, names: Sequence[str]) -> None:
    for name in names:
        run(
            [
                "label",
                "create",
                name,
                "--force",
                "--description",
                LABEL_DESCRIPTIONS[name],
                "--color",
                LABEL_COLORS[name],
            ]
        )


def _write_body(directory: Path, text: str, fingerprint: str) -> Path:
    path = directory / "issue-body.md"
    path.write_text(f"{text.rstrip()}\n\n{marker(fingerprint)}\n", encoding="utf-8", newline="\n")
    return path


def upsert(
    run: Runner,
    *,
    text: str,
    alerts: int,
    fingerprint: str,
    rehearsal: bool,
    assignee: str | None,
) -> str:
    """Do what ``plan_action`` says; returns the action taken."""
    labels = [LABEL_WATCHDOG, LABEL_REHEARSAL] if rehearsal else [LABEL_WATCHDOG]
    _ensure_labels(run, labels)
    open_issues = scope(_list_issues(run), rehearsal=rehearsal)
    action = plan_action(open_issues, alerts, fingerprint)
    if action == "noop":
        return action
    if action == "close":
        for found in open_issues:
            run(["issue", "close", str(found.number), "--comment", CLEAN_COMMENT])
        return action
    with tempfile.TemporaryDirectory() as tmp:
        body = _write_body(Path(tmp), text, fingerprint)
        if action == "create":
            argv = ["issue", "create", "--title", title(alerts, rehearsal=rehearsal)]
            argv += ["--body-file", str(body)]
            for label in labels:
                argv += ["--label", label]
            if assignee:
                argv += ["--assignee", assignee]
            run(argv)
        else:
            run(["issue", "comment", str(open_issues[0].number), "--body-file", str(body)])
    return action


def main(argv: Sequence[str] | None = None, runner: Runner | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--exit-code", required=True)
    parser.add_argument("--rehearsal", action="store_true")
    parser.add_argument("--assignee", default=None)
    args = parser.parse_args(argv)
    try:
        if args.assignee is not None and not _LOGIN.fullmatch(args.assignee):
            raise Refused("the assignee is not a valid GitHub login")
        text, alerts, fingerprint = read_report(args.report)
        check_exit_code(args.exit_code, alerts)
    except Refused as refusal:
        print(f"watchdog_issue: refused: {refusal}")
        return EXIT_REFUSED
    try:
        action = upsert(
            runner or default_runner,
            text=text,
            alerts=alerts,
            fingerprint=fingerprint,
            rehearsal=args.rehearsal,
            assignee=args.assignee,
        )
    except GhError as error:
        print(f"watchdog_issue: {error}")
        return EXIT_GH_FAILED
    print(f"watchdog_issue: {action} ({alerts} alert(s))")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
