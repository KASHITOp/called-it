"""Structural guards on the daily watchdog workflow (D-06, D-09, user condition b), no YAML parser.

watchdog.yml has two jobs. ``upgrade`` upgrades pending OpenTimestamps proofs and commits only
``ledger/proofs/<n>.ots``; it is the only job with ``contents: write`` and it has its OWN
concurrency group ``ledger-proofs``. ``check`` is read-only on the ledger (plus ``issues: write``
to file the alert issue). The tests pin the shape, and run the proofs-only commit step in bash
against throw-away git repositories, so the "only proofs" rule is proven by behaviour and not
only by reading the text.

The ``schedule`` trigger is added only after rehearsal dispatches proved the alert path (Plan
02-11 prohibition on enabling it early). Until the block is present the cron test skips with that
reason; once it is, exactly one cron equal to the coupling test's ``WATCHDOG_CRON`` is required.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import textwrap
from pathlib import Path

import pytest

from tests.scripts.gha_expr import as_string, evaluate, job_env_expressions
from tests.scripts.test_lock_workflow import _working_bash
from tests.scripts.test_watchdog_schedule_coupling import WATCHDOG_CRON

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
TEXT = (WORKFLOWS / "watchdog.yml").read_text(encoding="utf-8")
LOCK_TEXT = (WORKFLOWS / "lock.yml").read_text(encoding="utf-8")


def _code(text: str) -> str:
    """The workflow text without full-line comments (the header prose names things it bans)."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


CODE = _code(TEXT)


def _jobs(text: str) -> dict[str, str]:
    """``{job id: text}``; job ids sit at two-space indentation."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([A-Za-z0-9_-]+):\n", body)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


JOBS = _jobs(CODE)
UPGRADE = JOBS["upgrade"]
CHECK = JOBS["check"]

_STEP_SPLIT = re.compile(r"(?m)^      - ")


def _steps(job: str) -> list[str]:
    return [("      - " + chunk) for chunk in _STEP_SPLIT.split(job)[1:]]


def _step(job: str, name_prefix: str) -> str:
    found = [s for s in _steps(job) if s.startswith(f"      - name: {name_prefix}")]
    assert len(found) == 1, (name_prefix, len(found))
    return found[0]


def _run_block(step: str) -> str:
    match = re.search(r"(?ms)^        run: \|\n(.*)\Z", step)
    assert match, step[:80]
    return textwrap.dedent(match.group(1))


def _all_run_text(text: str) -> list[str]:
    """Every run body (block scalars and single-line runs) of the workflow text."""
    bodies: list[str] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        match = re.match(r"^(\s*)(?:- )?run: (.*)$", lines[i])
        if match:
            indent = len(match.group(1))
            if match.group(2).strip() == "|":
                block: list[str] = []
                i += 1
                while i < len(lines) and (
                    lines[i].strip() == "" or len(lines[i]) - len(lines[i].lstrip()) > indent
                ):
                    block.append(lines[i])
                    i += 1
                bodies.append("\n".join(block))
                continue
            bodies.append(match.group(2))
        i += 1
    return bodies


# --- triggers, permissions, secrets, pins -----------------------------------------------------


def test_the_dispatch_inputs_are_mode_inject_failure_and_confirm_live() -> None:
    assert re.search(
        r"(?m)^on:\n(?:  schedule:\n    - cron: .*\n)?  workflow_dispatch:\n    inputs:\n", CODE
    )
    inputs = re.findall(r"(?m)^      ([a-z_]+):$", CODE.split("\npermissions:", 1)[0])
    assert inputs == ["mode", "inject_failure", "confirm_live"]
    assert "options: [rehearsal, live]\n        default: rehearsal" in CODE
    assert "type: boolean\n        default: false" in CODE


def test_no_dangerous_trigger_and_no_other_event() -> None:
    on_block = CODE.split("\npermissions:", 1)[0]
    for banned in (
        "pull_request",
        "pull_request_target",
        "workflow_run",
        "push:",
        "workflow_call",
        "repository_dispatch",
    ):
        assert banned not in on_block, banned


def test_top_level_permissions_are_contents_read_and_only_the_upgrade_job_writes() -> None:
    assert re.search(r"(?m)^permissions:\n  contents: read\n(?=\n)", CODE)
    assert CODE.count("contents: write") == 1
    assert "contents: write" in UPGRADE and "contents: write" not in CHECK
    assert re.search(r"(?m)^    permissions:\n      contents: write\n(?=    \S)", UPGRADE)
    assert "issues: write" not in UPGRADE


def test_the_check_job_has_exactly_contents_read_issues_write_and_actions_read() -> None:
    match = re.search(r"(?m)^    permissions:\n((?:      [a-z-]+: [a-z]+\n)+)", CHECK)
    assert match
    granted = dict(line.strip().split(": ") for line in match.group(1).splitlines())
    assert granted == {"contents": "read", "issues": "write", "actions": "read"}
    assert len(re.findall(r"(?m)^\s*permissions:", CHECK)) == 1
    assert not re.search(r"write-all|id-token|pull-requests|checks:|statuses:", CODE)


def test_the_database_secret_appears_once_in_step_level_env_of_the_watchdog_step() -> None:
    assert CODE.count("secrets.DATABASE_URL") == 1
    assert CODE.count("DATABASE_URL:") == 1
    step = _step(CHECK, "Run the watchdog")
    assert re.search(
        r"(?m)^        env:\n          DATABASE_URL: \$\{\{ secrets\.DATABASE_URL \}\}$", step
    )
    assert "DATABASE_URL" not in UPGRADE
    assert not re.search(r"(?m)^    env:\n(?:      .*\n)*      DATABASE_URL", CHECK)
    assert "secrets: inherit" not in CODE and "inherit" not in CODE


def test_the_github_token_is_set_only_in_step_level_env_of_the_two_gh_steps() -> None:
    holders = [
        name
        for name in ("Workflow states", "Open, update or close the alert issue")
        if "GH_TOKEN: ${{ github.token }}" in _step(CHECK, name)
    ]
    assert len(holders) == 2
    assert CODE.count("github.token") == 2
    assert "GH_TOKEN" not in UPGRADE


def test_no_expression_inside_any_run_block_and_no_shell_tracing() -> None:
    for run in _all_run_text(CODE):
        assert "${{" not in run, run[:80]
    assert "set -x" not in CODE and "xtrace" not in CODE
    assert "ACTIONS_STEP_DEBUG" not in CODE and "ACTIONS_RUNNER_DEBUG" not in CODE
    assert "set -v" not in CODE


def test_every_uses_is_pinned_to_a_full_sha() -> None:
    uses = re.findall(r"(?m)^\s*-?\s*uses: (\S+)", CODE)
    assert len(uses) == 4  # checkout and setup-uv, in both jobs
    for item in uses:
        assert re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+@[0-9a-f]{40}", item), item


def test_no_job_cancels_in_progress_and_nothing_tolerates_a_failure_silently() -> None:
    assert "cancel-in-progress: true" not in CODE
    assert "continue-on-error" not in CODE
    assert CODE.count("cancel-in-progress: false") == 1


# --- the two jobs and their order ---------------------------------------------------------------


def test_the_check_job_needs_the_upgrade_job_and_runs_even_when_it_fails() -> None:
    assert re.search(r"(?m)^    needs: upgrade$", CHECK)
    assert re.search(r"(?m)^    if: \$\{\{ always\(\) \}\}$", CHECK)
    assert list(JOBS) == ["upgrade", "check"]
    assert "needs:" not in UPGRADE


def test_the_upgrade_job_has_the_ledger_proofs_group_and_never_the_ledger_group() -> None:
    assert re.search(
        r"(?m)^    concurrency:\n      group: ledger-proofs\n      cancel-in-progress: false\n",
        UPGRADE,
    )
    assert not re.search(r"(?m)^\s*group:\s*ledger\s*$", CODE)
    assert "concurrency" not in CHECK
    assert len(re.findall(r"(?m)^\s*concurrency:", CODE)) == 1


def test_the_step_order_of_the_check_job() -> None:
    names = [m for m in re.findall(r"(?m)^      - name: (.+)$", CHECK)]
    assert names == [
        "Guard",
        "Prepare ledger directory",
        "Verify the public ledger",
        "Proof status",
        "Workflow states",
        "Run the watchdog",
        "Open, update or close the alert issue",
        "Fail the run if the watchdog raised an alert",
    ]
    # the issue step always runs once the watchdog has an exit code; the last step turns it red
    assert "if: always() && env.WATCHDOG_EXIT != ''" in _step(
        CHECK, "Open, update or close the alert issue"
    )
    last = _step(CHECK, "Fail the run if the watchdog raised an alert")
    assert 'exit "$WATCHDOG_EXIT"' in last
    assert "env.WATCHDOG_EXIT != '0'" in last


def test_the_issue_step_passes_only_the_report_file_and_the_owner() -> None:
    run = _run_block(_step(CHECK, "Open, update or close the alert issue"))
    assert "--report build/watchdog-report.md" in run
    assert '--exit-code "$WATCHDOG_EXIT"' in run
    assert '"--assignee=$OWNER"' in run
    assert run.count("--rehearsal") == 1
    assert 'if [ "$MODE" = "rehearsal" ]' in run


def test_the_check_job_never_writes_the_ledger_or_pushes() -> None:
    assert "git push" not in CHECK and "git_push_retry" not in CHECK
    assert "git commit" not in CHECK and "git add" not in CHECK
    assert "ots upgrade" not in CHECK


def test_the_check_job_installs_the_ots_group_the_explorer_check_imports() -> None:
    assert "- run: uv sync --locked --group ots" in CHECK
    assert "- run: uv sync --locked --group ots" in UPGRADE
    assert "uv sync --locked\n" not in CODE.replace("--group ots", "")


def test_the_proof_status_paths_are_absolute_so_the_rehearsal_worktree_resolves() -> None:
    run = _run_block(_step(CHECK, "Proof status"))
    assert '--ledger-dir "$PWD/$LOCK_LEDGER"' in run
    assert '--repo-dir "$COMMIT_DIR"' in run


# --- mode resolution --------------------------------------------------------------------------


@pytest.mark.parametrize("job", ["upgrade", "check"])
def test_mode_resolves_to_rehearsal_by_default_live_on_schedule_and_explicit_otherwise(
    job: str,
) -> None:
    expression = job_env_expressions(CODE, job)["MODE"]

    def mode(event: str, input_mode: str | None) -> str:
        context = {
            "github": {"event_name": event},
            "inputs": {"mode": input_mode} if input_mode is not None else {},
        }
        return as_string(evaluate(expression, context))

    assert mode("workflow_dispatch", "rehearsal") == "rehearsal"
    assert mode("workflow_dispatch", "live") == "live"
    assert mode("schedule", None) == "live"
    assert mode("workflow_dispatch", None) == "rehearsal"


def test_the_check_job_quarter_and_switch_come_from_repository_variables() -> None:
    env = job_env_expressions(CODE, "check")
    assert env["LOCKS_ENABLED"] == "vars.LOCKS_ENABLED"
    assert env["WEEKLY_LOCKS_FROM"] == "vars.WEEKLY_LOCKS_FROM"
    assert env["QUARTER"] == "vars.LOCK_QUARTER || 'Q3FY27'"
    assert env["OWNER"] == "github.repository_owner"


# --- rehearsal parity with lock.yml (Test 6) -----------------------------------------------------


def _lock_prepare() -> str:
    lock_job = _jobs(_code(LOCK_TEXT))["lock"]
    return _run_block(_step(lock_job, "Prepare ledger directory"))


@pytest.mark.parametrize("job", ["upgrade", "check"])
def test_prepare_ledger_directory_equals_the_lock_workflows_logic(job: str) -> None:
    mine = _run_block(_step(JOBS[job], "Prepare ledger directory"))
    assert mine == _lock_prepare()
    assert "rehearsal-ledger" in mine and "git worktree add" in mine
    assert 'echo "LOCK_LEDGER=rehearsal/ledger"' in mine


# --- the Guard ---------------------------------------------------------------------------------


@pytest.mark.parametrize("job", ["upgrade", "check"])
def test_the_guard_refuses_live_off_main_and_live_without_confirmation(job: str) -> None:
    script = _run_block(_step(JOBS[job], "Guard"))
    assert '[ "$MODE" != "rehearsal" ] && [ "$MODE" != "live" ]' in script
    assert '[ "$EVENT" != "schedule" ] && [ "$CONFIRM_LIVE" != "LIVE" ]' in script
    assert '[ "$GIT_REF" != "refs/heads/main" ]' in script


# --- the upgrade job: proofs only (Test 3), by reading and by running ----------------------------


def test_the_upgrade_job_stages_commits_and_pushes_only_proofs_through_the_retry_script() -> None:
    assert "ledger.jsonl" not in UPGRADE and "snapshots" not in UPGRADE
    run = _run_block(_step(UPGRADE, "Commit only proofs"))
    adds = [line.strip() for line in run.splitlines() if "git" in line and " add " in line]
    assert adds == ['git -C "$COMMIT_DIR" add -- "${rels[@]}"']
    assert 'proofs=("$LOCK_LEDGER"/proofs/*.ots)' in run
    assert 'git -C "$COMMIT_DIR" diff --cached --name-only' in run
    assert r"^ledger/proofs/[0-9]+\.ots$" in run
    assert (
        'git -C "$COMMIT_DIR" commit -m "ledger: upgrade proofs (watchdog run $GITHUB_RUN_ID)"'
        in run
    )
    assert 'python3 scripts/git_push_retry.py --repo-dir "$COMMIT_DIR" --branch "$PUSH_REF"' in run
    assert "git push" not in CODE and "add -A" not in CODE and "add ." not in CODE
    assert 'git config user.name "github-actions[bot]"' in UPGRADE


def test_a_failed_upgrade_still_lets_the_check_job_report_but_fails_the_upgrade_job() -> None:
    step = _step(UPGRADE, "Fail the job on unexpected upgrade output")
    assert "if: env.UPGRADE_FAILED == '1'" in step and "exit 1" in step


def _bash() -> str:
    path = _working_bash()
    if path is None:
        if os.environ.get("CI"):
            pytest.fail("no working POSIX bash on a CI machine: the commit step cannot be run")
        pytest.skip("no working POSIX bash on this machine; the commit step runs in CI")
    return path


def _git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
        env=env,
        timeout=60,
    ).stdout


def _build_checkout(base: Path, layout: str) -> tuple[Path, Path, dict[str, str]]:
    """A throw-away checkout. Returns (cwd, git repo of the ledger, step env)."""
    work = base / "work"
    work.mkdir()
    repo = work if layout == "live" else work / "rehearsal"
    repo.mkdir(exist_ok=True)
    _git(repo, "init", "-q", "-b", "main")
    ledger = repo / "ledger"
    (ledger / "proofs").mkdir(parents=True)
    (ledger / "ledger.jsonl").write_bytes(b"line-0\nline-1\n")
    (ledger / "snapshots").mkdir()
    (ledger / "snapshots" / "1.json").write_bytes(b"{}")
    (ledger / "proofs" / "0.ots").write_bytes(b"proof-0-pending")
    (ledger / "proofs" / "1.ots").write_bytes(b"proof-1-pending")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    bin_dir = base / "bin"
    bin_dir.mkdir()
    shim = bin_dir / "python3"
    shim.write_text(
        '#!/bin/sh\necho "$@" >> "$PUSH_LOG"\nexit 0\n',
        encoding="utf-8",
        newline="\n",
    )
    shim.chmod(shim.stat().st_mode | stat.S_IEXEC)
    env = {
        "LOCK_LEDGER": "ledger" if layout == "live" else "rehearsal/ledger",
        "COMMIT_DIR": "." if layout == "live" else "rehearsal",
        "PUSH_REF": "main" if layout == "live" else "rehearsal-ledger",
        "GITHUB_RUN_ID": "4242",
        "PUSH_LOG": str(base / "push.log"),
        "PATH": f"{bin_dir.as_posix()}{os.pathsep}{os.environ['PATH']}",
    }
    return work, repo, env


def _run_commit_step(work: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    script = _run_block(_step(UPGRADE, "Commit only proofs"))
    full = {
        **os.environ,
        **env,
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    return subprocess.run(
        [_bash(), "-eo", "pipefail", "-c", script],
        cwd=work,
        env=full,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.parametrize("layout", ["live", "rehearsal"])
def test_the_commit_step_commits_a_changed_proof_and_nothing_else(
    layout: str, tmp_path: Path
) -> None:
    work, repo, env = _build_checkout(tmp_path, layout)
    (repo / "ledger" / "proofs" / "0.ots").write_bytes(b"proof-0-complete")
    # Work that must never be committed by this job: the ledger itself and a snapshot.
    (repo / "ledger" / "ledger.jsonl").write_bytes(b"line-0\nline-1\nline-2\n")
    (repo / "ledger" / "snapshots" / "1.json").write_bytes(b'{"x": 1}')
    before = _git(repo, "rev-list", "--count", "HEAD").strip()
    result = _run_commit_step(work, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert int(_git(repo, "rev-list", "--count", "HEAD")) == int(before) + 1
    assert _git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["ledger/proofs/0.ots"]
    assert _git(repo, "log", "-1", "--format=%s").strip() == (
        "ledger: upgrade proofs (watchdog run 4242)"
    )
    status = _git(repo, "status", "--porcelain")
    assert "ledger/ledger.jsonl" in status and "ledger/snapshots/1.json" in status
    pushed = (tmp_path / "push.log").read_text(encoding="utf-8").strip()
    assert (
        pushed
        == f"scripts/git_push_retry.py --repo-dir {env['COMMIT_DIR']} --branch {env['PUSH_REF']}"
    )


@pytest.mark.parametrize("layout", ["live", "rehearsal"])
def test_the_commit_step_does_nothing_when_no_proof_changed(layout: str, tmp_path: Path) -> None:
    work, repo, env = _build_checkout(tmp_path, layout)
    (repo / "ledger" / "ledger.jsonl").write_bytes(b"line-0\nline-1\nline-2\n")
    before = _git(repo, "rev-parse", "HEAD").strip()
    result = _run_commit_step(work, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(repo, "rev-parse", "HEAD").strip() == before
    assert not (tmp_path / "push.log").exists()


def test_the_commit_step_refuses_when_a_non_proof_path_is_already_staged(tmp_path: Path) -> None:
    work, repo, env = _build_checkout(tmp_path, "live")
    (repo / "ledger" / "proofs" / "0.ots").write_bytes(b"proof-0-complete")
    (repo / "ledger" / "ledger.jsonl").write_bytes(b"line-0\nline-1\nline-2\n")
    _git(repo, "add", "--", "ledger/ledger.jsonl")
    before = _git(repo, "rev-parse", "HEAD").strip()
    result = _run_commit_step(work, env)
    assert result.returncode != 0
    assert "not a proof file" in result.stdout
    assert _git(repo, "rev-parse", "HEAD").strip() == before
    assert not (tmp_path / "push.log").exists()


def test_the_commit_step_with_no_proof_files_is_a_clean_no_op(tmp_path: Path) -> None:
    work, repo, env = _build_checkout(tmp_path, "live")
    for proof in (repo / "ledger" / "proofs").glob("*.ots"):
        proof.unlink()
    result = _run_commit_step(work, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (tmp_path / "push.log").exists()


# --- the schedule (added only after the rehearsal evidence) and the runbook -----------------------


def test_the_only_schedule_is_one_daily_cron_equal_to_the_coupling_constant() -> None:
    crons = re.findall(r"(?m)^\s*-?\s*cron:\s*(.*)$", CODE)
    if not crons:
        assert "schedule:" not in CODE
        pytest.skip("the schedule is added only after the rehearsal evidence exists (Plan 02-11)")
    assert crons == [f'"{WATCHDOG_CRON}"'], crons
    assert re.search(rf'(?m)^  schedule:\n    - cron: "{re.escape(WATCHDOG_CRON)}"$', CODE)


def test_the_operations_runbook_names_every_code_the_watchdog_can_emit() -> None:
    source = (REPO_ROOT / "nowcaster" / "src" / "nowcaster" / "watchdog.py").read_text(
        encoding="utf-8"
    )
    codes = set(re.findall(r'Finding\(\s*"([a-z_]+)"', source))
    assert {"lock_caller_not_live", "rehearsal_caller_present", "not_evaluated"} <= codes
    runbook = (REPO_ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    missing = sorted(code for code in codes if f"`{code}`" not in runbook)
    assert missing == [], missing
