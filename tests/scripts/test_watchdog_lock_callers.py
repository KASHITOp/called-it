"""The watchdog's two D-19 guards, run over the REAL workflow files and wired in watchdog.yml.

Guardrail 3 (lock callers): ``final-lock-a.yml`` and ``final-lock-b.yml`` must exist, be active
and carry the literal ``mode: live``. ``nowcast watchdog`` raises ``lock_caller_missing``,
``lock_caller_disabled`` or ``lock_caller_not_live`` otherwise. Tests 7 and 8 run that rule over
the real files and over in-memory mutations of their text (a repository file is never edited by a
test), and pin that watchdog.yml feeds it in every mode and cannot swallow a failure.

Deletion backstop (rehearsal callers): the rehearsal uses temporary scratch callers that are
deleted before ``LOCKS_ENABLED`` is set; with the switch true any rehearsal or scratch caller of
``lock.yml`` left on main is a ``rehearsal_caller_present`` alert. Tests 9, 10 and 11 pin the rule
on the real tree, the wiring of ``--locks-enabled`` in the live branch, the scratch-only shape every
rehearsal-named workflow must have while it exists, and the env-gated absence test that Plan 02-14's
go-live pre-flight runs with ``LOCKS_ENABLED=true`` before any variable is set.
"""

from __future__ import annotations

import os
import re
import textwrap
from pathlib import Path

import pytest
from nowcaster.watchdog import (
    PRODUCTION_LOCK_CALLERS,
    caller_mode,
    check_lock_callers,
    check_rehearsal_callers,
    safe_subject,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
WATCHDOG_TEXT = (WORKFLOWS / "watchdog.yml").read_text(encoding="utf-8")
LOCAL_LOCK = "./.github/workflows/lock.yml"
ACTIVE = {name: "active" for name in PRODUCTION_LOCK_CALLERS}


def _listing() -> dict[str, str]:
    """Every workflow file of the real tree, name to text."""
    paths = sorted(p for p in WORKFLOWS.iterdir() if p.suffix in (".yml", ".yaml"))
    return {p.name: p.read_text(encoding="utf-8") for p in paths}


def _real_callers() -> dict[str, str | None]:
    listing = _listing()
    return {name: listing.get(name) for name in PRODUCTION_LOCK_CALLERS}


def _code(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def _is_scratch_name(name: str) -> bool:
    lowered = name.lower()
    return "rehearsal" in lowered or "scratch" in lowered


MODE_LINE = "      mode: live\n"
MUTATIONS = {
    "rehearsal": lambda t: t.replace(MODE_LINE, "      mode: rehearsal\n", 1),
    "expression": lambda t: t.replace(MODE_LINE, "      mode: ${{ inputs.mode || 'live' }}\n", 1),
    "deleted": lambda t: t.replace(MODE_LINE, "", 1),
    "second_mode_line": lambda t: t.replace(MODE_LINE, MODE_LINE + MODE_LINE, 1),
}


# --- Test 7: lock callers on the real files (D-19 guardrail 3) --------------------------------


def test_lock_caller_names_equal_the_final_lock_files_present() -> None:
    present = {p.name for p in WORKFLOWS.glob("final-lock-*.yml")}
    assert set(PRODUCTION_LOCK_CALLERS) == present, (PRODUCTION_LOCK_CALLERS, sorted(present))


def test_lock_caller_guard_is_silent_over_the_real_files_and_reads_live() -> None:
    callers = _real_callers()
    assert all(text is not None for text in callers.values())
    for name, text in callers.items():
        assert text is not None and caller_mode(text) == "live", name
    assert check_lock_callers(callers, ACTIVE) == ()


@pytest.mark.parametrize("mutation", sorted(MUTATIONS))
@pytest.mark.parametrize("target", PRODUCTION_LOCK_CALLERS)
def test_lock_caller_not_live_for_each_mutation_of_each_real_file(
    target: str, mutation: str
) -> None:
    callers = _real_callers()
    original = callers[target]
    assert original is not None and original.count(MODE_LINE) == 1, target
    mutated = MUTATIONS[mutation](original)
    assert mutated != original
    callers[target] = mutated
    findings = check_lock_callers(callers, ACTIVE)
    assert [(f.code, f.subject) for f in findings] == [("lock_caller_not_live", target)]


def test_lock_caller_missing_gives_one_finding_for_that_file_only() -> None:
    callers = _real_callers()
    callers["final-lock-a.yml"] = None
    findings = check_lock_callers(callers, ACTIVE)
    assert [(f.code, f.subject) for f in findings] == [("lock_caller_missing", "final-lock-a.yml")]


@pytest.mark.parametrize("state", ["disabled_manually", "disabled_inactivity", None])
def test_lock_caller_disabled_or_unlisted_gives_one_finding(state: str | None) -> None:
    states = dict(ACTIVE)
    if state is None:
        del states["final-lock-b.yml"]
    else:
        states["final-lock-b.yml"] = state
    findings = check_lock_callers(_real_callers(), states)
    assert [(f.code, f.subject) for f in findings] == [("lock_caller_disabled", "final-lock-b.yml")]


# --- Test 8: the wiring in watchdog.yml (lock callers) --------------------------------------------


def _jobs(text: str) -> dict[str, str]:
    body = _code(text).split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([A-Za-z0-9_-]+):\n", body)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def _step(job: str, name_prefix: str) -> str:
    chunks = re.split(r"(?m)^      - ", job)[1:]
    found = [("      - " + c) for c in chunks if c.startswith(f"name: {name_prefix}")]
    assert len(found) == 1, (name_prefix, len(found))
    return found[0]


def _run_block(step: str) -> str:
    match = re.search(r"(?ms)^        run: \|\n(.*)\Z", step)
    assert match, step[:80]
    return textwrap.dedent(match.group(1))


CHECK = _jobs(WATCHDOG_TEXT)["check"]


def _depth_zero_lines(script: str) -> list[str]:
    """The lines of a bash script that sit outside every ``if ... fi`` block."""
    depth = 0
    outside: list[str] = []
    for line in script.splitlines():
        stripped = line.strip()
        if re.match(r"^if\b", stripped):
            depth += 1
            continue
        if stripped == "fi":
            depth -= 1
            continue
        if depth == 0:
            outside.append(line)
    return outside


def test_lock_caller_workflow_states_cover_both_callers_and_cannot_swallow_a_failure() -> None:
    step = _step(CHECK, "Workflow states")
    for name in (
        "collect.yml",
        "lock.yml",
        "final-lock-a.yml",
        "final-lock-b.yml",
        "watchdog.yml",
        "site.yml",  # B-06: a disabled public paper is reported like any other workflow
    ):
        assert f'"{name}"' in step, name
    assert "continue-on-error" not in step
    run = _run_block(step)
    assert not re.search(r"\|\|", run), "no trailing fallback may force success"
    assert "set +e" not in run and "|| true" not in run and "exit 0" not in run
    assert "gh api --paginate" in run and "jq" in run
    assert "jq -e 'length > 0'" in run, "an empty state map must fail the job"


def test_lock_caller_guard_reads_the_real_workflows_directory_of_the_checkout() -> None:
    checkout = re.search(r"(?m)^      - uses: actions/checkout@\S+.*\n(?:        .*\n)*", CHECK)
    assert checkout is not None
    assert not re.search(r"(?m)^\s+path:", checkout.group(0)), "the checkout must not move"
    for occurrence in re.findall(r"--workflows-dir\s+(\S+)", CHECK):
        assert occurrence.strip("\"'") == ".github/workflows", occurrence
    assert "working-directory" not in CHECK


def test_lock_caller_guard_runs_in_both_modes_and_whatever_the_switch_is() -> None:
    run = _run_block(_step(CHECK, "Run the watchdog"))
    outside = "\n".join(_depth_zero_lines(run))
    assert "--workflow-states build/workflow-states.json" in outside
    assert "uv run nowcast watchdog" in outside
    assert "--workflows-dir" not in run
    guard_lines = [line for line in run.splitlines() if "--workflow-states" in line]
    assert len(guard_lines) == 1
    assert "LOCKS_ENABLED" not in guard_lines[0] and "MODE" not in guard_lines[0]
    # no job or step condition keyed on the mode or the switch may skip the states or the run
    for name in ("Workflow states", "Run the watchdog"):
        step = _step(CHECK, name)
        assert not re.search(r"(?m)^        if:", step), name


# --- Test 9: the rehearsal-caller rule (D-19 deletion backstop) -----------------------------------


def test_rehearsal_caller_rule_over_the_real_tree_flags_exactly_the_scratch_names() -> None:
    listing = _listing()
    findings = check_rehearsal_callers(listing, "true")
    expected = {safe_subject(name) for name in listing if _is_scratch_name(name)}
    assert {f.subject for f in findings} == expected, sorted(listing)
    assert all(f.code == "rehearsal_caller_present" for f in findings)


@pytest.mark.parametrize("switch", ["false", "", None, "no", "1"])
def test_rehearsal_caller_rule_is_silent_when_the_switch_is_not_true(switch: str | None) -> None:
    listing = dict(_listing())
    listing["rehearsal-dispatch-caller.yml"] = listing["final-lock-a.yml"]
    assert check_rehearsal_callers(listing, switch) == ()


@pytest.mark.parametrize("added", ["rehearsal-dispatch-caller.yml", "extra-caller.yml"])
def test_rehearsal_caller_added_in_memory_gives_exactly_one_finding_naming_it(added: str) -> None:
    listing = dict(_listing())
    base = listing["final-lock-a.yml"]
    assert base.count(MODE_LINE) == 1
    listing[added] = base.replace(MODE_LINE, "      mode: rehearsal\n", 1)
    findings = check_rehearsal_callers(listing, "true")
    named = [f for f in findings if f.subject == safe_subject(added)]
    assert len(named) == 1
    assert not [f for f in findings if f.subject in PRODUCTION_LOCK_CALLERS]
    others = {f.subject for f in findings} - {safe_subject(added)}
    assert others == {safe_subject(n) for n in _listing() if _is_scratch_name(n)}


@pytest.mark.parametrize(
    "added", ["rehearsal-x.yml", "Rehearsal-Y.yaml", "my-scratch.yml", "SCRATCH.yml"]
)
def test_rehearsal_caller_named_file_is_flagged_by_name_alone(added: str) -> None:
    listing = dict(_listing())
    listing[added] = "name: x"
    findings = check_rehearsal_callers(listing, "true")
    assert [f.subject for f in findings if f.subject == safe_subject(added)] == [
        safe_subject(added)
    ]
    assert check_rehearsal_callers(listing, "false") == ()


def test_rehearsal_caller_wiring_passes_the_switch_from_the_variable_in_the_live_branch() -> None:
    run = _run_block(_step(CHECK, "Run the watchdog"))
    assert run.count("--locks-enabled") == 1
    live_branch = re.search(r'(?ms)^if \[ "\$MODE" = "live" \]; then\n(.*?)^fi$', run)
    assert live_branch, "the live branch is missing"
    assert '--locks-enabled "$LOCKS_ENABLED"' in live_branch.group(1)
    assert "--locks-enabled" not in run.replace(live_branch.group(0), "")
    assert not re.search(r"--locks-enabled\s+\"?(true|false)\b", run)
    env = re.search(r"(?m)^      LOCKS_ENABLED: (.*)$", CHECK)
    assert env and env.group(1).strip() == "${{ vars.LOCKS_ENABLED }}"
    assert "else" not in run, "a rehearsal branch must not exist that could pass the switch"


# --- Test 10: scratch-only shape of every rehearsal-named workflow (always on) -----------------


def scratch_violations(text: str) -> list[str]:
    """What is wrong with a rehearsal-named workflow; an empty list means it is scratch-only."""
    code = _code(text)
    problems: list[str] = []
    if caller_mode(text) != "rehearsal":
        problems.append("mode is not the literal rehearsal")
    if re.search(r"(?m)^\s*mode:\s*live\b", code):
        problems.append("a mode: live line")
    if re.search(r"(?i)concurrency", code):
        problems.append("a concurrency key")
    if re.search(r"(?m)^\s*secrets:\s*inherit\b", code):
        problems.append("secrets: inherit")
    uses = re.findall(r"(?m)^\s*(?:-\s*)?uses:\s*(\S+)", code)
    if uses != [LOCAL_LOCK]:
        problems.append(f"uses is not only the local lock workflow: {uses}")
    if re.search(r"(?m)^\s*pull_request(_target)?:", code):
        problems.append("a pull_request trigger")
    if not re.search(r"(?m)^permissions:\n  contents: read\n(?=\n|\S)", code):
        problems.append("workflow permissions are not contents read")
    jobs = re.split(r"(?m)^  ([A-Za-z0-9_-]+):\n", code.split("\njobs:\n", 1)[-1])
    for job_id, body in zip(jobs[1::2], jobs[2::2], strict=False):
        writes = "contents: write" in body
        calls_lock = re.search(rf"(?m)^    uses: {re.escape(LOCAL_LOCK)}\s*$", body) is not None
        if writes and not calls_lock:
            problems.append(f"job {job_id} has contents write but does not call lock.yml")
    top = code.split("\njobs:\n", 1)[0]
    if "contents: write" in top:
        problems.append("workflow-level contents write")
    return problems


_JOB = """\
jobs:
  lock:
    permissions:
      contents: write
    uses: ./.github/workflows/lock.yml
    with:
      action: predict
      mode: rehearsal
      kind: weekly
    secrets:
      DATABASE_URL: ${{ secrets.DATABASE_URL }}
"""

SCHEDULED_CALLER = (
    'name: rehearsal-sched-caller\n\non:\n  schedule:\n    - cron: "*/15 * * * *"\n\n'
    "permissions:\n  contents: read\n\n" + _JOB
)
DISPATCH_CALLER = (
    "# a temporary scratch caller\nname: rehearsal-dispatch-caller\n\non:\n  workflow_dispatch:\n"
    "    inputs:\n      ticker:\n        type: string\n\npermissions:\n  contents: read\n\n" + _JOB
)


@pytest.mark.parametrize("fixture", [SCHEDULED_CALLER, DISPATCH_CALLER])
def test_rehearsal_caller_scratch_only_accepts_the_compliant_fixtures(fixture: str) -> None:
    assert scratch_violations(fixture) == []


@pytest.mark.parametrize(
    ("label", "broken"),
    [
        ("mode live", SCHEDULED_CALLER.replace("mode: rehearsal", "mode: live")),
        (
            "concurrency key",
            SCHEDULED_CALLER.replace("jobs:\n", "concurrency:\n  group: x\n\njobs:\n"),
        ),
        (
            "secrets inherit",
            SCHEDULED_CALLER.replace(
                "    secrets:\n      DATABASE_URL: ${{ secrets.DATABASE_URL }}\n",
                "    secrets: inherit\n",
            ),
        ),
        ("pull_request", DISPATCH_CALLER.replace("workflow_dispatch:", "pull_request:")),
        ("extra uses", SCHEDULED_CALLER + "  other:\n    uses: ./.github/workflows/other.yml\n"),
        (
            "wide permissions",
            SCHEDULED_CALLER.replace("  contents: read\n\njobs", "  contents: write\n\njobs"),
        ),
        (
            "write on a plan job",
            SCHEDULED_CALLER + "  plan:\n    permissions:\n      contents: write\n",
        ),
    ],
)
def test_rehearsal_caller_scratch_only_rejects_each_violation(label: str, broken: str) -> None:
    assert scratch_violations(broken), label


def test_rehearsal_caller_scratch_only_holds_for_every_rehearsal_named_file_on_the_tree() -> None:
    named = {name: text for name, text in _listing().items() if _is_scratch_name(name)}
    for name, text in named.items():
        assert scratch_violations(text) == [], name
    if not named:
        assert named == {}, "no rehearsal-named workflow exists: the check passes vacuously"


# --- Test 11: the go-live gate, env-gated -------------------------------------------------------


def test_rehearsal_caller_absent_when_locks_enabled() -> None:
    if os.environ.get("LOCKS_ENABLED", "").strip().lower() != "true":
        pytest.skip("go-live gate: runs only with LOCKS_ENABLED=true in the environment")
    listing = _listing()
    offenders = sorted(name for name in listing if _is_scratch_name(name))
    assert offenders == [], f"rehearsal or scratch workflow files still exist: {offenders}"
    findings = check_rehearsal_callers(listing, "true")
    assert findings == (), [f.subject for f in findings]
