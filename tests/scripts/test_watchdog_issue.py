"""``scripts/watchdog_issue.py``: one GitHub issue per persisting problem, never a flood (D-06).

Every gh call goes through an injectable runner, so no test touches GitHub. The report text in
these tests is SYNTHETIC; the real one is written by ``nowcast watchdog``.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "watchdog_issue.py"
spec = importlib.util.spec_from_file_location("watchdog_issue", SCRIPT)
assert spec is not None and spec.loader is not None
wi = importlib.util.module_from_spec(spec)
sys.modules["watchdog_issue"] = wi
spec.loader.exec_module(wi)

FP_A = "a" * 64
FP_B = "b" * 64


def report(alerts: int, fp: str = FP_A) -> str:
    lines = [
        "# Watchdog report",
        "",
        "checked at: 2026-12-01T04:23:00Z",
        f"status: {'ALERT' if alerts else 'OK'}",
        f"alerts: {alerts}",
        "notes: 0",
        "",
        "## Alerts",
        "",
    ]
    lines += [f"- some_code SUBJ{i}: something is wrong" for i in range(alerts)] or ["none"]
    lines += ["", "## Notes", "", "none", "", f"findings fingerprint: {fp}", ""]
    return "\n".join(lines)


def issue(
    number: int = 7,
    labels: Sequence[str] = ("watchdog",),
    body: str = "",
    comments: Sequence[str] = (),
) -> object:
    return wi.Issue(
        number=number,
        labels=frozenset(labels),
        body=body,
        comments=tuple(comments),
    )


# --- Test 1: the pure decision ---------------------------------------------------------------


def test_plan_action_no_issue_and_no_alerts_is_noop() -> None:
    assert wi.plan_action([], 0, FP_A) == "noop"


def test_plan_action_no_issue_and_alerts_creates() -> None:
    assert wi.plan_action([], 2, FP_A) == "create"


def test_plan_action_same_fingerprint_is_noop() -> None:
    open_issue = issue(body=wi.marker(FP_A))
    assert wi.plan_action([open_issue], 2, FP_A) == "noop"


def test_plan_action_changed_fingerprint_comments() -> None:
    open_issue = issue(body=wi.marker(FP_A))
    assert wi.plan_action([open_issue], 2, FP_B) == "comment"


def test_plan_action_open_issue_and_zero_alerts_closes() -> None:
    assert wi.plan_action([issue(body=wi.marker(FP_A))], 0, FP_A) == "close"


def test_plan_action_an_issue_with_no_marker_is_commented_not_ignored() -> None:
    assert wi.plan_action([issue(body="edited by a person")], 1, FP_A) == "comment"


# --- Test 5: the fingerprint marker ----------------------------------------------------------


def test_marker_round_trips_and_is_an_html_comment() -> None:
    text = wi.marker(FP_A)
    assert text.startswith("<!--") and text.endswith("-->")
    assert wi.parse_marker("some text\n" + text + "\n") == FP_A
    assert wi.parse_marker("no marker here") is None
    assert wi.parse_marker("<!-- watchdog-fingerprint: nothex -->") is None


def test_the_latest_comment_marker_wins_over_the_body_marker() -> None:
    open_issue = issue(
        body=wi.marker(FP_A), comments=["a human note", wi.marker(FP_B), "another human note"]
    )
    assert wi.recorded_fingerprint(open_issue) == FP_B
    assert wi.plan_action([open_issue], 1, FP_B) == "noop"
    assert wi.plan_action([open_issue], 1, FP_A) == "comment"


# --- Test 2: scoping -------------------------------------------------------------------------


def test_a_live_run_sees_only_issues_without_the_rehearsal_label() -> None:
    live = issue(1, ("watchdog",))
    rehearsal = issue(2, ("watchdog", "rehearsal"))
    other = issue(3, ("bug",))
    assert wi.scope([live, rehearsal, other], rehearsal=False) == [live]


def test_a_rehearsal_run_sees_only_issues_with_both_labels() -> None:
    live = issue(1, ("watchdog",))
    rehearsal = issue(2, ("watchdog", "rehearsal"))
    assert wi.scope([live, rehearsal], rehearsal=True) == [rehearsal]


def test_a_rehearsal_run_never_closes_or_comments_on_a_live_issue() -> None:
    fake = FakeGh(issues=[issue(1, ("watchdog",), body=wi.marker(FP_B))])
    code = run_main(fake, report(0), "0", rehearsal=True)
    assert code == 0
    assert not fake.calls_with("close") and not fake.calls_with("comment")


def test_a_live_run_never_closes_a_rehearsal_issue() -> None:
    fake = FakeGh(issues=[issue(2, ("watchdog", "rehearsal"), body=wi.marker(FP_B))])
    code = run_main(fake, report(0), "0", rehearsal=False)
    assert code == 0
    assert not fake.calls_with("close")


# --- Test 3: the gh calls --------------------------------------------------------------------


class FakeGh:
    def __init__(self, issues: Sequence[object] = ()) -> None:
        self.issues = list(issues)
        self.calls: list[list[str]] = []
        self.body_files: list[str] = []

    def calls_with(self, word: str) -> list[list[str]]:
        return [c for c in self.calls if word in c[:3]]

    def __call__(self, args: Sequence[str]) -> str:
        argv = list(args)
        self.calls.append(argv)
        if "--body-file" in argv:
            path = Path(argv[argv.index("--body-file") + 1])
            self.body_files.append(path.read_text(encoding="utf-8"))
        if argv[:2] == ["issue", "list"]:
            return json.dumps(
                [
                    {
                        "number": i.number,
                        "labels": [{"name": name} for name in sorted(i.labels)],
                        "body": i.body,
                        "comments": [{"body": c} for c in i.comments],
                    }
                    for i in self.issues
                ]
            )
        return ""


def run_main(
    fake: FakeGh,
    text: str,
    exit_code: str,
    *,
    rehearsal: bool,
    assignee: str | None = "owner-login",
    tmp_path: Path | None = None,
) -> int:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "report.md"
        path.write_text(text, encoding="utf-8")
        argv = ["--report", str(path), "--exit-code", exit_code]
        if rehearsal:
            argv.append("--rehearsal")
        if assignee:
            argv += ["--assignee", assignee]
        return wi.main(argv, runner=fake)


def test_create_passes_the_report_by_body_file_with_labels_and_assignee() -> None:
    fake = FakeGh()
    code = run_main(fake, report(3), "1", rehearsal=True)
    assert code == 0
    create = fake.calls_with("create")
    creates = [c for c in create if c[:2] == ["issue", "create"]]
    assert len(creates) == 1
    argv = creates[0]
    assert "--body-file" in argv and "--body" not in argv
    assert argv[argv.index("--title") + 1] == "watchdog (rehearsal): 3 alert(s)"
    labels = [argv[i + 1] for i, a in enumerate(argv) if a == "--label"]
    assert sorted(labels) == ["rehearsal", "watchdog"]
    assert argv[argv.index("--assignee") + 1] == "owner-login"
    body = fake.body_files[0]
    assert "some_code SUBJ0" in body and wi.marker(FP_A) in body


def test_a_live_create_carries_only_the_watchdog_label_and_a_plain_title() -> None:
    fake = FakeGh()
    assert run_main(fake, report(1), "1", rehearsal=False, assignee=None) == 0
    argv = next(c for c in fake.calls if c[:2] == ["issue", "create"])
    labels = [argv[i + 1] for i, a in enumerate(argv) if a == "--label"]
    assert labels == ["watchdog"]
    assert argv[argv.index("--title") + 1] == "watchdog: 1 alert(s)"
    assert "--assignee" not in argv


def test_labels_are_created_idempotently_before_any_issue_call() -> None:
    fake = FakeGh()
    run_main(fake, report(1), "1", rehearsal=True)
    kinds = [c[:2] for c in fake.calls]
    first_issue = next(i for i, k in enumerate(kinds) if k[0] == "issue")
    label_calls = [c for c in fake.calls[:first_issue] if c[:2] == ["label", "create"]]
    assert {c[2] for c in label_calls} == {"watchdog", "rehearsal"}
    assert all("--force" in c for c in label_calls)


def test_a_changed_fingerprint_comments_through_a_body_file() -> None:
    fake = FakeGh(issues=[issue(9, ("watchdog",), body=wi.marker(FP_A))])
    assert run_main(fake, report(2, FP_B), "1", rehearsal=False) == 0
    comments = [c for c in fake.calls if c[:2] == ["issue", "comment"]]
    assert len(comments) == 1 and comments[0][2] == "9"
    assert "--body-file" in comments[0]
    assert wi.marker(FP_B) in fake.body_files[0]
    assert not [c for c in fake.calls if c[:2] == ["issue", "create"]]


def test_an_unchanged_fingerprint_makes_no_write_call() -> None:
    fake = FakeGh(issues=[issue(9, ("watchdog",), body=wi.marker(FP_A))])
    assert run_main(fake, report(2, FP_A), "1", rehearsal=False) == 0
    writes = [c for c in fake.calls if c[:2] in (["issue", "create"], ["issue", "comment"])]
    assert writes == []


def test_a_clean_run_closes_the_open_issue_with_a_fixed_comment() -> None:
    fake = FakeGh(issues=[issue(9, ("watchdog",), body=wi.marker(FP_A))])
    assert run_main(fake, report(0), "0", rehearsal=False) == 0
    closes = [c for c in fake.calls if c[:2] == ["issue", "close"]]
    assert len(closes) == 1 and closes[0][2] == "9"
    assert closes[0][closes[0].index("--comment") + 1] == wi.CLEAN_COMMENT


def test_a_clean_run_with_no_open_issue_touches_nothing() -> None:
    fake = FakeGh()
    assert run_main(fake, report(0), "0", rehearsal=False) == 0
    assert [c for c in fake.calls if c[0] == "issue" and c[1] != "list"] == []


def test_the_title_is_built_from_the_alert_count_only() -> None:
    assert wi.title(4, rehearsal=False) == "watchdog: 4 alert(s)"
    assert wi.title(4, rehearsal=True) == "watchdog (rehearsal): 4 alert(s)"


# --- Test 4: safety --------------------------------------------------------------------------


def test_the_script_is_standard_library_only() -> None:
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [(node.module or "").split(".")[0]]
        else:
            continue
        assert set(names) <= stdlib, names


@pytest.mark.parametrize(
    "bad",
    [
        "see http://example.invalid for details",
        "see HTTPS://example.invalid",
        "ping @someone about it",
    ],
)
def test_a_report_with_a_link_or_an_at_sign_is_refused_before_any_gh_call(bad: str) -> None:
    fake = FakeGh()
    assert run_main(fake, report(1) + bad, "1", rehearsal=False) == 2
    assert fake.calls == []


def test_a_report_larger_than_60_kb_is_refused_before_any_gh_call() -> None:
    fake = FakeGh()
    big = report(1) + "x" * (60 * 1024)
    assert run_main(fake, big, "1", rehearsal=False) == 2
    assert fake.calls == []


def test_a_missing_report_is_refused_and_never_closes_an_issue() -> None:
    fake = FakeGh(issues=[issue(9, ("watchdog",), body=wi.marker(FP_A))])
    assert wi.main(["--report", "/nonexistent/report.md", "--exit-code", "0"], runner=fake) == 2
    assert fake.calls == []


@pytest.mark.parametrize(
    ("alerts", "code"),
    [(0, "1"), (2, "0"), (1, "2"), (1, "x"), (0, "")],
)
def test_an_inconsistent_or_unknown_exit_code_is_refused(alerts: int, code: str) -> None:
    fake = FakeGh(issues=[issue(9, ("watchdog",), body=wi.marker(FP_A))])
    assert run_main(fake, report(alerts), code, rehearsal=False) == 2
    assert fake.calls == []


def test_a_report_without_a_fingerprint_line_is_refused() -> None:
    fake = FakeGh()
    text = report(1).replace(f"findings fingerprint: {FP_A}", "")
    assert run_main(fake, text, "1", rehearsal=False) == 2
    assert fake.calls == []


@pytest.mark.parametrize("assignee", ["", "a b", "x;rm", "-evil", "a" * 40, "own@er"])
def test_a_bad_assignee_is_refused_before_any_gh_call(assignee: str) -> None:
    fake = FakeGh()
    path_argv = ["--exit-code", "1", f"--assignee={assignee}"]
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "r.md"
        path.write_text(report(1), encoding="utf-8")
        code = wi.main(["--report", str(path), *path_argv], runner=fake)
    assert code == 2
    assert fake.calls == []


def test_a_failing_gh_call_is_a_non_zero_exit_not_a_silent_pass() -> None:
    def broken(args: Sequence[str]) -> str:
        raise wi.GhError("gh failed")

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "r.md"
        path.write_text(report(1), encoding="utf-8")
        assert wi.main(["--report", str(path), "--exit-code", "1"], runner=broken) == 1


def test_the_script_never_interpolates_report_text_into_a_gh_argument() -> None:
    fake = FakeGh()
    run_main(fake, report(2), "1", rehearsal=False)
    for call in fake.calls:
        for argument in call:
            assert "some_code" not in argument and "something is wrong" not in argument
