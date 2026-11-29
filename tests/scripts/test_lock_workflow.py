"""Structural guards on the lock workflow (T-01-41, T-01-42, T-01-46), without a YAML parser."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
TEXT = (WORKFLOWS / "lock.yml").read_text(encoding="utf-8")


def test_dispatch_only_inputs_and_concurrency() -> None:
    assert re.search(r"(?m)^on:\n  workflow_dispatch:\n", TEXT)
    assert "pull_request" not in TEXT
    for name in ("action", "mode", "quarter", "confirm_live"):
        assert re.search(rf"(?m)^      {name}:$", TEXT), name
    assert "options: [rules, predict, stamp, upgrade]" in TEXT
    assert "options: [rehearsal, live]\n        default: rehearsal" in TEXT
    # Plan 02-08 replaced the Phase 1 substring assertion (a workflow-level `group: ledger` block)
    # by the stricter exactly-once, job-level checks in
    # test_the_ledger_concurrency_group_is_declared_once_at_job_level below.
    assert "permissions:\n  contents: write" in TEXT


def test_inputs_never_reach_a_shell_command_directly() -> None:
    for block in re.findall(r"(?ms)^        run: \|\n(.*?)(?=^      - |\Z)", TEXT):
        assert "${{" not in block, block[:80]


def test_the_secret_is_only_in_step_level_env() -> None:
    lines = TEXT.splitlines()
    uses = [i for i, line in enumerate(lines) if "secrets.DATABASE_URL" in line]
    assert uses
    for index in uses:
        assert lines[index - 1].strip() == "env:", index
        assert lines[index].startswith("          DATABASE_URL: "), index


def test_no_shell_tracing_and_actions_are_sha_pinned() -> None:
    assert "set -x" not in TEXT and "xtrace" not in TEXT
    for ref in re.findall(r"uses: (\S+)", TEXT):
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", ref), ref


def test_live_requires_confirmation_and_main() -> None:
    assert '"$CONFIRM_LIVE" != "LIVE"' in TEXT and '"$GIT_REF" != "refs/heads/main"' in TEXT


def test_no_workflow_variable_collides_with_a_settings_field_name() -> None:
    # pydantic-settings also reads a field by its bare name (validate_by_name), so a runner
    # variable called LEDGER_DIR made live settings invalid on the first live dispatch
    # (CALLEDIT_LEDGER_DIR cannot be overridden when CALLEDIT_ENV=live). Run 45492469491.
    collisions = re.findall(
        r"(?<![A-Za-z_])(LEDGER_DIR|DB_SCHEMA|PREREG_PATH|UNIVERSE_PATH)\b", TEXT
    )
    assert not collisions, collisions


# --- Plan 02-08: schedule, workflow_call, gates, verify, push retry, isolation ----------------

_STEP_SPLIT = re.compile(r"(?m)^      - ")


def _steps() -> list[str]:
    """Each step of the lock job, from its ``- `` marker to the next one."""
    jobs = TEXT.split("\njobs:\n", 1)[1]
    return [("      - " + chunk) for chunk in _STEP_SPLIT.split(jobs)[1:]]


def _step(name_prefix: str) -> str:
    found = [s for s in _steps() if s.startswith(f"      - name: {name_prefix}")]
    assert len(found) == 1, (name_prefix, len(found))
    return found[0]


def _run_block(step: str) -> str:
    match = re.search(r"(?ms)^        run: \|\n(.*)\Z", step)
    assert match, step[:80]
    return textwrap.dedent(match.group(1))


def test_triggers_inputs_schedule_and_workflow_call() -> None:
    assert re.search(r"(?m)^on:\n  workflow_dispatch:\n", TEXT)
    assert re.search(r"(?m)^      kind:$", TEXT) and re.search(r"(?m)^      ticker:$", TEXT)
    assert "options: [dispatch, weekly, final]\n        default: dispatch" in TEXT
    assert TEXT.count("cron:") == 1
    assert 'cron: "0 6 * * 2"' in TEXT
    on_block = TEXT.split("\npermissions:\n", 1)[0]
    call = on_block.split("\n  workflow_call:\n", 1)[1].split("\n  schedule:\n", 1)[0]
    for name in ("action", "mode", "quarter", "confirm_live", "kind", "ticker"):
        assert re.search(rf"(?m)^      {name}:$", call), name
    assert "    secrets:\n      DATABASE_URL:\n        required: true" in call


def test_the_ledger_concurrency_group_is_declared_once_at_job_level() -> None:
    assert not re.search(r"(?m)^concurrency:", TEXT), "no workflow-level concurrency block"
    assert TEXT.count("group: ledger") == 1
    jobs = TEXT.split("\njobs:\n", 1)[1]
    assert (
        "    concurrency:\n      group: ledger\n      cancel-in-progress: false\n      queue: max\n"
    ) in jobs
    # No other workflow in the repository may declare the group (callers declare none).
    for workflow in sorted(WORKFLOWS.glob("*.yml")):
        if workflow.name == "lock.yml":
            continue
        text = workflow.read_text(encoding="utf-8")
        # `ledger-proofs` (watchdog.yml, Plan 02-11) is a different group: whole word only.
        assert not re.search(r"group: ledger(?![\w-])", text), workflow.name


def test_job_level_if_gates_schedule_on_the_switch_or_an_explicit_rehearsal() -> None:
    match = re.search(r"(?m)^    if: \$\{\{ (.*) \}\}$", TEXT)
    assert match, "the lock job needs a job-level if"
    assert match.group(1) == (
        "github.event_name != 'schedule' || vars.LOCKS_ENABLED == 'true' "
        "|| inputs.mode == 'rehearsal'"
    )


def test_guard_validates_every_input_and_keeps_the_live_checks() -> None:
    guard = _run_block(_step("Guard"))
    assert '"$CONFIRM_LIVE" != "LIVE"' in guard and '"$GIT_REF" != "refs/heads/main"' in guard
    assert 'LOCKS_ENABLED" != "true"' in guard
    assert "mode must be rehearsal or live" in guard
    assert 'if [ "$MODE" != "rehearsal" ] && [ "$MODE" != "live" ]' in guard
    for needle in ("rules|predict|stamp|upgrade", "dispatch|weekly|final", "Q[1-4]FY[0-9]{2}"):
        assert needle in guard, needle
    assert '[ "$KIND" = "final" ] && [ -z "$TICKER" ]' in guard
    assert guard.rstrip().splitlines()[-1].startswith('echo "resolved: event=$EVENT ')
    assert "DATABASE_URL" not in guard and "${{" not in guard


def test_verify_runs_before_the_append_and_again_after_the_export() -> None:
    names = [re.search(r"name: (.*)", s).group(1) for s in _steps() if "name: " in s]  # type: ignore[union-attr]
    before = _step("Verify the ledger before appending")
    record = _step("Append the record")
    assert names.index("Verify the ledger before appending") < names.index(
        next(n for n in names if n.startswith("Append the record"))
    )
    for block in (before, record):
        assert "python3 scripts/verify_ledger.py" in block
        assert "--check-rules-files PREREGISTRATION.md config/universe.toml" in block
        assert 'if [ "$ACTION" = "predict" ]' in block
        assert "continue-on-error" not in block
    # In the append step the second verify sits after the export and before any git add.
    assert (
        record.index("ledger export")
        < record.index("python3 scripts/verify_ledger.py")
        < record.index("git -C")
    )
    # Live mode must have a ledger to verify; it is never skipped there.
    assert "the live ledger file is missing: refusing to append" in before


def test_predict_runs_once_without_retry_and_with_the_right_arguments() -> None:
    assert TEXT.count("nowcast predict") == 1
    record = _step("Append the record")
    assert 'predict_args=(--quarter "$QUARTER" --kind "$KIND")' in record
    assert 'if [ -n "$TICKER" ]; then predict_args+=(--ticker "$TICKER"); fi' in record
    assert 'if [ "$KIND" = "weekly" ]; then predict_args+=(--skip-expired); fi' in record
    assert "continue-on-error" not in TEXT
    loop_text = record.replace("git_push_retry.py", "")  # the push script is allowed
    for banned in ("retry", "while ", "until ", "for attempt", "sleep"):
        assert banned not in loop_text, banned


def test_every_push_goes_through_the_retry_script_and_commits_name_their_paths() -> None:
    assert not re.search(r"(?m)^[^#\n]*\bgit\b[^\n]*\bpush\b", TEXT)
    pushes = [line for line in TEXT.splitlines() if "git_push_retry.py" in line]
    assert len(pushes) == 3, pushes
    for line in pushes:
        assert line.strip() == (
            'python3 scripts/git_push_retry.py --repo-dir "$COMMIT_DIR" --branch "$PUSH_REF"'
        ), line
    assert "git add -A" not in TEXT and "add -A" not in TEXT
    record = _step("Append the record")
    adds = re.findall(r"git -C \"\$COMMIT_DIR\" add -- (\S+)", record)
    assert adds == ['"$rel/ledger.jsonl"', '"$rel/snapshots"'], adds
    stamp = _step("Stamp the head")
    assert re.findall(r"git -C \"\$COMMIT_DIR\" add -- (\S+)", stamp) == ['"$rel/proofs/$seq.ots"']
    upgrade = _step("Upgrade proofs and cross-check")
    assert re.findall(r"git -C \"\$COMMIT_DIR\" add -- (\S+)", upgrade) == ['"$rel/proofs"']
    assert "Upgrade pending proofs before a new record" not in TEXT


def test_the_record_commit_skips_cleanly_when_nothing_changed() -> None:
    record = _step("Append the record")
    assert "diff --cached --quiet" in record
    assert record.index("diff --cached --quiet") < record.index("commit -m")


# --- D-19 guardrail 1: rehearsal can reach only scratch targets (structure and Guard run) ------

_PREPARE_ENV_RE = re.compile(r'echo "([A-Z_]+=[^"]*)" >> "\$GITHUB_ENV"')


def _prepare_branches() -> tuple[str, str]:
    lines = _run_block(_step("Prepare ledger directory")).splitlines()
    top_if = 'if [ "$MODE" = "live" ]; then'
    assert lines.count(top_if) == 1
    start = lines.index(top_if)
    else_at = next(i for i in range(start, len(lines)) if lines[i] == "else")
    fi_at = next(i for i in range(else_at, len(lines)) if lines[i] == "fi")
    return "\n".join(lines[start + 1 : else_at]), "\n".join(lines[else_at + 1 : fi_at])


def test_rehearsal_isolation_prepare_step_routes_only_exact_live_to_live_targets() -> None:
    live, scratch = _prepare_branches()
    assert sorted(_PREPARE_ENV_RE.findall(live)) == sorted(
        ["CALLEDIT_ENV=live", "LOCK_LEDGER=ledger", "COMMIT_DIR=.", "PUSH_REF=main"]
    )
    assert sorted(_PREPARE_ENV_RE.findall(scratch)) == sorted(
        [
            "CALLEDIT_ENV=rehearsal",
            "CALLEDIT_LEDGER_DIR=rehearsal/ledger",
            "LOCK_LEDGER=rehearsal/ledger",
            "COMMIT_DIR=rehearsal",
            "PUSH_REF=rehearsal-ledger",
        ]
    )
    for live_value in ("CALLEDIT_ENV=live", 'LOCK_LEDGER=ledger"', "PUSH_REF=main", "COMMIT_DIR=."):
        assert live_value not in scratch, live_value
    assert "origin main" not in scratch and "refs/heads/main" not in scratch
    # CALLEDIT_ENV is assigned nowhere else: no env block, no other step.
    assert len(re.findall(r"CALLEDIT_ENV[=:]", TEXT)) == 2
    for name in ("LOCK_LEDGER", "COMMIT_DIR", "PUSH_REF", "CALLEDIT_LEDGER_DIR"):
        outside = TEXT.replace(_step("Prepare ledger directory"), "")
        assert not re.search(rf"\b{name}[=:]", outside), name
    # Every push takes its branch only from PUSH_REF and its directory only from COMMIT_DIR.
    for line in TEXT.splitlines():
        if "git_push_retry.py" in line:
            assert '--branch "$PUSH_REF"' in line and '--repo-dir "$COMMIT_DIR"' in line
            assert "main" not in line and "ledger/" not in line


def _working_bash() -> str | None:
    candidates = [shutil.which("bash")]
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")):
        if root:
            candidates.append(str(Path(root) / "Git" / "bin" / "bash.exe"))
    for candidate in candidates:
        if not candidate or not Path(candidate).exists():
            continue
        env = {**os.environ, "GSD_PROBE": "probe-ok"}
        try:
            result = subprocess.run(
                [candidate, "-c", 'printf "%s" "$GSD_PROBE"'],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0 and result.stdout == "probe-ok":
            return candidate
    return None


_BASH = _working_bash()
SENTINEL_URL = "postgresql://sentinel-user:sentinel-pass-9f3@example.invalid:5432/postgres"
_GUARD_BASE = {
    "ACTION": "predict",
    "MODE": "live",
    "KIND": "weekly",
    "QUARTER": "Q3FY27",
    "TICKER": "",
    "CONFIRM_LIVE": "",
    "EVENT": "schedule",
    "LOCKS_ENABLED": "true",
    "GIT_REF": "refs/heads/main",
}


def _run_guard(**overrides: str) -> subprocess.CompletedProcess[str]:
    if _BASH is None:
        if os.environ.get("CI"):
            pytest.fail("no working POSIX bash on a CI machine: the Guard run cannot be skipped")
        pytest.skip("no working POSIX bash on this machine; the Guard cases run in CI")
    env = {k: v for k, v in os.environ.items() if k not in _GUARD_BASE}
    env.update({**_GUARD_BASE, **overrides, "DATABASE_URL": SENTINEL_URL})
    script = _run_block(_step("Guard"))
    return subprocess.run(
        [_BASH, "-eo", "pipefail", "-c", script],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize(
    "mode",
    ["", "LIVE", "Live", "REHEARSAL", "Rehearsal", "rehearsal ", " live", "live\n", "preview"],
)
def test_rehearsal_isolation_guard_refuses_any_mode_but_the_two_exact_strings(mode: str) -> None:
    result = _run_guard(MODE=mode)
    assert result.returncode == 1, (mode, result.stdout, result.stderr)
    assert "mode must be rehearsal or live" in result.stdout
    assert "sentinel-pass" not in result.stdout + result.stderr


def test_rehearsal_isolation_guard_accepts_rehearsal_on_a_schedule_without_the_switch() -> None:
    for switch in ("", "false", "TRUE", "1", "true"):
        result = _run_guard(MODE="rehearsal", LOCKS_ENABLED=switch, GIT_REF="refs/heads/feature")
        assert result.returncode == 0, (switch, result.stdout, result.stderr)
        assert (
            "resolved: event=schedule action=predict mode=rehearsal kind=weekly ticker= "
            "quarter=Q3FY27" in result.stdout
        )
        assert "sentinel" not in result.stdout + result.stderr


@pytest.mark.parametrize("switch", ["", "false", "TRUE", "True", "1", "yes"])
def test_rehearsal_isolation_guard_refuses_live_on_a_schedule_unless_exactly_true(
    switch: str,
) -> None:
    result = _run_guard(MODE="live", EVENT="schedule", LOCKS_ENABLED=switch)
    assert result.returncode == 1, (switch, result.stdout, result.stderr)
    assert "LOCKS_ENABLED" in result.stdout


def test_guard_live_cases_and_the_resolved_line() -> None:
    ok = _run_guard()
    assert ok.returncode == 0, (ok.stdout, ok.stderr)
    assert (
        "resolved: event=schedule action=predict mode=live kind=weekly ticker= quarter=Q3FY27"
        in ok.stdout
    )
    assert "sentinel" not in ok.stdout + ok.stderr
    assert _run_guard(GIT_REF="refs/heads/other").returncode == 1
    assert _run_guard(EVENT="workflow_dispatch", LOCKS_ENABLED="true").returncode == 1
    assert _run_guard(EVENT="workflow_dispatch", CONFIRM_LIVE="LIVE").returncode == 0
    assert _run_guard(EVENT="workflow_dispatch", CONFIRM_LIVE="live").returncode == 1


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"KIND": "final", "TICKER": ""}, 1),
        ({"KIND": "final", "TICKER": "DMART"}, 0),
        ({"TICKER": "dmart"}, 1),
        ({"TICKER": "DMART;rm"}, 1),
        ({"TICKER": "DMART\nTITAN"}, 1),
        ({"TICKER": "A" * 13}, 1),
        ({"TICKER": "A" * 12}, 0),
        ({"QUARTER": "Q5FY27"}, 1),
        ({"QUARTER": "Q3FY27\nQ4FY27"}, 1),
        ({"ACTION": "drop"}, 1),
        ({"KIND": "monthly"}, 1),
    ],
)
def test_guard_shape_validation(overrides: dict[str, str], code: int) -> None:
    result = _run_guard(**overrides)
    assert result.returncode == code, (overrides, result.stdout, result.stderr)
