"""Structural guards on the daily collect workflow (T-02-25 to T-02-28), without a YAML parser.

collect.yml is the unattended writer of the forward-only signals (DATA-08, D-10). The tests pin its
shape: triggers, read-only permissions, its own concurrency group, the secret only in step-level
env, no ``${{ }}`` inside a run block, SHA-pinned actions, the live guard, and the step order.

The ``schedule`` trigger is added only after a rehearsal dispatch has proven the workflow on a real
runner (Plan 02-07, prohibition on enabling it early). Until then the tests accept a workflow with
no schedule; once the schedule is present they require exactly one cron, ``0 2 * * *``.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from tests.scripts.gha_expr import as_string, evaluate, job_env_expressions

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
TEXT = (WORKFLOWS / "collect.yml").read_text(encoding="utf-8")
CRON = "0 2 * * *"

_STEP_SPLIT = re.compile(r"(?m)^      - ")


def _steps() -> list[str]:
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


def _code_lines() -> list[str]:
    """The workflow text without full-line comments (the header prose names things it bans)."""
    return [line for line in TEXT.splitlines() if not line.lstrip().startswith("#")]


CODE = "\n".join(_code_lines())


def test_triggers_dispatch_present_and_no_pull_request_or_workflow_run() -> None:
    assert re.search(r"(?m)^on:\n(?:  schedule:\n    - cron: .*\n)?  workflow_dispatch:\n", CODE)
    for banned in ("pull_request", "workflow_run", "push:", "workflow_call", "repository_dispatch"):
        assert banned not in CODE, banned
    assert re.search(r"(?m)^      mode:$", CODE) and re.search(r"(?m)^      confirm_live:$", CODE)
    assert "options: [rehearsal, live]\n        default: rehearsal" in CODE


def test_the_only_schedule_is_one_daily_cron_at_0200_utc() -> None:
    crons = re.findall(r"(?m)^\s*-?\s*cron:\s*(.*)$", CODE)
    assert len(crons) <= 1, crons
    if crons:
        assert crons == [f'"{CRON}"'], crons
        assert re.search(r'(?m)^  schedule:\n    - cron: "0 2 \* \* \*"$', CODE)
    else:
        assert "schedule:" not in CODE


def test_permissions_are_exactly_contents_read_and_nothing_can_write() -> None:
    assert re.search(r"(?m)^permissions:\n  contents: read\n(?=\n)", CODE)
    assert len(re.findall(r"(?m)^\s*permissions:", CODE)) == 1
    assert not re.search(r":\s*write\b", CODE)
    assert "contents: write" not in CODE and "write-all" not in CODE


def test_concurrency_group_is_collect_and_never_the_ledger_group() -> None:
    assert (
        re.search(r"(?m)^concurrency:\n  group: collect\n  cancel-in-progress: false\n", CODE)
        is not None
    )
    assert len(re.findall(r"(?m)^\s*group:", CODE)) == 1
    # The ledger group belongs to lock.yml alone; collect never joins its queue.
    assert "ledger" not in CODE
    assert "group: ledger" in (WORKFLOWS / "lock.yml").read_text(encoding="utf-8")


def test_the_secret_is_only_in_step_level_env_of_the_two_database_steps() -> None:
    lines = TEXT.splitlines()
    uses = [i for i, line in enumerate(lines) if "DATABASE_URL" in line]
    assert uses
    for index in uses:
        if lines[index].lstrip().startswith("#"):
            continue
        assert lines[index - 1].strip() == "env:", index
        assert lines[index].strip() == "DATABASE_URL: ${{ secrets.DATABASE_URL }}", index
        assert lines[index].startswith("          DATABASE_URL: "), index
    holders = [s for s in _steps() if "secrets.DATABASE_URL" in s]
    assert [h.splitlines()[0] for h in holders] == [
        "      - name: Migrate and self-check the database",
        "      - name: Collect the forward signals and GST, and show the run log",
    ]
    assert "secrets." not in re.sub(r"secrets\.DATABASE_URL", "", CODE)
    assert "DATABASE_URL" not in "\n".join(_code_lines()[: _code_lines().index("jobs:")])
    guard = _run_block(_step("Guard"))
    assert "DATABASE_URL" not in guard


def test_no_expression_inside_any_run_block() -> None:
    blocks = re.findall(r"(?ms)^        run: \|\n(.*?)(?=^      - |\Z)", TEXT)
    assert len(blocks) == 3
    for block in blocks:
        assert "${{" not in block, block[:80]
    for line in TEXT.splitlines():
        if re.match(r"^        run: ", line) and not line.endswith("|"):
            assert "${{" not in line, line


def test_no_shell_tracing_and_every_action_is_sha_pinned() -> None:
    assert "set -x" not in TEXT and "xtrace" not in TEXT and "-o verbose" not in TEXT
    refs = re.findall(r"(?m)^\s*(?:-\s+)?uses: (\S+)", TEXT)
    assert len(refs) == 2, refs
    for ref in refs:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", ref), ref
    # The same pins as lock.yml, so a bump is one reviewed change across both workflows.
    lock = (WORKFLOWS / "lock.yml").read_text(encoding="utf-8")
    lock_refs = set(re.findall(r"uses: (\S+)", lock))
    assert set(refs) <= lock_refs


def test_checkout_does_not_persist_credentials() -> None:
    checkout = next(s for s in _steps() if "actions/checkout@" in s)
    assert "persist-credentials: false" in checkout


def test_live_requires_confirmation_for_a_person_and_always_the_main_ref() -> None:
    guard = _run_block(_step("Guard"))
    assert 'if [ "$MODE" != "rehearsal" ] && [ "$MODE" != "live" ]' in guard
    assert "mode must be rehearsal or live" in guard
    assert '"$GIT_REF" != "refs/heads/main"' in guard
    assert 'if [ "$EVENT" != "schedule" ] && [ "$CONFIRM_LIVE" != "LIVE" ]' in guard
    assert _steps()[0].startswith("      - name: Guard"), "the Guard is the first step"


def test_database_steps_run_in_order_and_collect_is_forward_only_and_unretried() -> None:
    migrate = _run_block(_step("Migrate and self-check the database"))
    assert migrate.index("alembic upgrade head") < migrate.index("nowcast db check")
    collect = _run_block(_step("Collect the forward signals"))
    # Order: forward first, then GST (Phase 3, P-01), then the run log.
    assert (
        collect.index("nowcast collect --forward")
        < collect.index("nowcast collect gst")
        < collect.index("nowcast runs --limit 30")
    )
    assert TEXT.count("nowcast collect --forward") == 1
    assert CODE.count("nowcast collect gst") == 1
    # D-13: nothing catches up, retries or carries a value forward at workflow level.
    for banned in ("retry", "while ", "until ", "for attempt", "sleep", "continue-on-error"):
        assert banned not in CODE, banned
    # The run's exit status is the collector's (3 when a source failed), never swallowed.
    assert 'if [ "$code" -ne 0 ]; then exit "$code"; fi' in collect
    assert 'if [ "$gst_code" -ne 0 ]; then exit "$gst_code"; fi' in collect
    assert collect.index('exit "$code"') < collect.index('exit "$gst_code"') < collect.index(
        'exit "$runs_code"'
    )
    names = [re.search(r"name: (.*)", s).group(1) for s in _steps() if "name: " in s]  # type: ignore[union-attr]
    assert names.index("Migrate and self-check the database") < names.index(
        "Collect the forward signals and GST, and show the run log"
    )


def test_the_workflow_never_writes_the_repository_or_an_issue() -> None:
    assert not re.search(r"\bgit\b[^\n]*\b(push|commit|add)\b", CODE)
    assert not re.search(r"\bgh\s+(issue|pr|api|release)\b", CODE)
    assert "git_push_retry" not in CODE
    assert "ledger export" not in CODE and "nowcast predict" not in CODE


def test_the_job_has_a_timeout_and_a_pinned_runner() -> None:
    assert "    runs-on: ubuntu-24.04\n" in CODE
    assert "    timeout-minutes: 15\n" in CODE
    assert "defaults:\n  run:\n    shell: bash\n" in CODE


# --- input resolution: a schedule event carries no inputs, so it must resolve to live ----------


def _resolve(event: str, inputs: dict[str, str] | None = None) -> dict[str, str]:
    context = {
        "github": {"event_name": event, "ref": "refs/heads/main"},
        "inputs": inputs or {},
        "vars": {},
    }
    expressions = job_env_expressions(TEXT, "collect")
    return {name: as_string(evaluate(body, context)) for name, body in expressions.items()}


def test_env_expressions_resolve_schedule_to_live_and_dispatch_to_rehearsal_by_default() -> None:
    assert set(job_env_expressions(TEXT, "collect")) == {"MODE", "CONFIRM_LIVE", "EVENT", "GIT_REF"}
    scheduled = _resolve("schedule")
    assert scheduled["MODE"] == "live" and scheduled["EVENT"] == "schedule"
    assert scheduled["GIT_REF"] == "refs/heads/main" and scheduled["CONFIRM_LIVE"] == ""
    default = _resolve("workflow_dispatch", {"mode": "rehearsal", "confirm_live": ""})
    assert default["MODE"] == "rehearsal"
    explicit = _resolve("workflow_dispatch", {"mode": "live", "confirm_live": "LIVE"})
    assert explicit["MODE"] == "live" and explicit["CONFIRM_LIVE"] == "LIVE"
    # An event that is neither a schedule nor carries inputs can never resolve to live.
    assert _resolve("workflow_dispatch")["MODE"] == "rehearsal"


def test_the_target_schema_comes_only_from_the_guarded_mode() -> None:
    select = _step("Select the target schema")
    assert 'run: echo "CALLEDIT_ENV=$MODE" >> "$GITHUB_ENV"' in select
    assert "${{" not in select
    assert len(re.findall(r"CALLEDIT_ENV[=:]", CODE)) == 1
    guard_at = TEXT.index("- name: Guard")
    assert guard_at < TEXT.index("- name: Select the target schema")


# --- the Guard, run under bash ----------------------------------------------------------------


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
    "MODE": "live",
    "CONFIRM_LIVE": "",
    "EVENT": "schedule",
    "GIT_REF": "refs/heads/main",
}


def _run_guard(**overrides: str) -> subprocess.CompletedProcess[str]:
    if _BASH is None:
        if os.environ.get("CI"):
            pytest.fail("no working POSIX bash on a CI machine: the Guard run cannot be skipped")
        pytest.skip("no working POSIX bash on this machine; the Guard cases run in CI")
    env = {k: v for k, v in os.environ.items() if k not in _GUARD_BASE}
    env.update({**_GUARD_BASE, **overrides, "DATABASE_URL": SENTINEL_URL})
    return subprocess.run(
        [_BASH, "-eo", "pipefail", "-c", _run_block(_step("Guard"))],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize(
    "mode", ["", "LIVE", "Live", "REHEARSAL", "Rehearsal", "rehearsal ", " live", "live\n", "x"]
)
def test_guard_refuses_any_mode_but_the_two_exact_strings(mode: str) -> None:
    result = _run_guard(MODE=mode)
    assert result.returncode == 1, (mode, result.stdout, result.stderr)
    assert "mode must be rehearsal or live" in result.stdout
    assert "sentinel" not in result.stdout + result.stderr


def test_guard_live_cases() -> None:
    scheduled = _run_guard()
    assert scheduled.returncode == 0, (scheduled.stdout, scheduled.stderr)
    assert "resolved: event=schedule mode=live" in scheduled.stdout
    assert "sentinel" not in scheduled.stdout + scheduled.stderr
    assert _run_guard(GIT_REF="refs/heads/other").returncode == 1
    assert _run_guard(GIT_REF="refs/pull/1/merge").returncode == 1
    assert _run_guard(EVENT="workflow_dispatch").returncode == 1
    assert _run_guard(EVENT="workflow_dispatch", CONFIRM_LIVE="live").returncode == 1
    assert _run_guard(EVENT="workflow_dispatch", CONFIRM_LIVE="LIVE").returncode == 0
    assert (
        _run_guard(
            EVENT="workflow_dispatch", CONFIRM_LIVE="LIVE", GIT_REF="refs/heads/x"
        ).returncode
        == 1
    )


def test_guard_accepts_rehearsal_from_any_ref() -> None:
    for ref in ("refs/heads/main", "refs/heads/feature"):
        result = _run_guard(MODE="rehearsal", EVENT="workflow_dispatch", GIT_REF=ref)
        assert result.returncode == 0, (ref, result.stdout, result.stderr)
        assert "resolved: event=workflow_dispatch mode=rehearsal" in result.stdout
