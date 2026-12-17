"""The schedule contract of the final pre-reveal lock callers (OPS-02, D-05, D-19 guardrail 2).

``final-lock-a.yml`` and ``final-lock-b.yml`` are thin callers of ``lock.yml``. This module pins:

- when each cron fires, computed against the REAL earliest plausible reveals from
  ``config/universe.toml`` and the fiscal calendar (never hard-coded), so a trigger can never fall
  less than 48 hours before a reveal (T-02-37);
- how the caller talks to lock.yml: the interface, the double gate, the fire window, no concurrency
  key in a caller (T-02-38), no inherited secrets (T-02-40);
- that every production caller hard-codes ``mode: live`` (D-19 guardrail 2, T-02-62).

There is no YAML parser in the project, so the files are read with regular expressions over their
fixed layout. The caller-to-callee composition (``test_composition_*``) evaluates the real
expressions with ``tests/scripts/gha_expr.py`` under GitHub's DOCUMENTED semantics; that GitHub
populates ``github.event_name``, ``inputs`` and ``vars`` in a called workflow the way the docs say
is confirmed on GitHub by the scheduled-caller rehearsal (Plan 02-14, RESEARCH A4).
"""

from __future__ import annotations

import itertools
import os
import re
import subprocess
import textwrap
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.calendar.reveal import earliest_plausible_reveal
from nowcaster.universe import load_universe

from tests.scripts.gha_expr import as_string, evaluate, job_env_expressions, job_if_expression
from tests.scripts.test_lock_workflow import _working_bash

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
UNIVERSE_PATH = REPO_ROOT / "config" / "universe.toml"
LOCK_TEXT = (WORKFLOWS / "lock.yml").read_text(encoding="utf-8")
LOCAL_LOCK = "./.github/workflows/lock.yml"
QUARTER = FiscalQuarter.parse("Q3FY27")

# The production callers that must exist. Trigger A and trigger B (Plan 02-09 Tasks 1 and 2).
EXPECTED_FILES = ["final-lock-a.yml", "final-lock-b.yml"]
FILE_NAMES = sorted(p.name for p in WORKFLOWS.glob("final-lock-*.yml"))

# How far ahead of the earliest plausible reveal each trigger must fall (hours). The hard floor is
# 48; the rest is a margin for GitHub's cron lateness (5 to 60 minutes, sometimes more).
HARD_FLOOR_HOURS = 48
MIN_LEAD_HOURS = {"final-lock-a.yml": 136, "final-lock-b.yml": 94}

# The worst scheduler delay observed on this repository (watchdog.yml run 49684852377: cron due
# Tue 15 Dec 04:23 UTC, run created Wed 16 Dec 00:35 UTC; docs/OPERATIONS.md). Every trigger must
# still leave at least REQUIRED_MARGIN before its 48h deadline if it starts that late.
OBSERVED_MAX_DELAY = timedelta(hours=20, minutes=12)
REQUIRED_MARGIN = timedelta(hours=24)

# The plan job proceeds only inside [FIRE, FIRE + FIRE_WINDOW]; lock.yml's Guard is the hard stop.
FIRE_WINDOW = timedelta(hours=72)

# The 48h deadlines, as written in CONTEXT D-05 (a cross-check on the computed values).
CONTEXT_DEADLINES = {
    "DMART": datetime(2026, 12, 29, 18, 30, tzinfo=UTC),
    "TITAN": datetime(2026, 12, 30, 18, 30, tzinfo=UTC),
    "ETERNAL": datetime(2027, 1, 4, 18, 30, tzinfo=UTC),
}


# --- reading the files ---------------------------------------------------------------------


def _text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def _code(text: str) -> str:
    """The workflow text without full-line comments (the header prose names things it bans)."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def _crons(name: str) -> list[str]:
    return re.findall(r'(?m)^    - cron: "([^"]+)"$', _code(_text(name)))


_CASE_ARM = re.compile(
    r'(?m)^ +"([^"]+)"\) TICKER=([A-Z0-9]+); FIRE=([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:00Z) ;;$'
)


def _case_table(name: str) -> dict[str, tuple[str, datetime]]:
    """``{cron: (ticker, intended fire instant)}`` from the plan job's case statement."""
    arms = _CASE_ARM.findall(_code(_text(name)))
    table = {
        cron: (ticker, datetime.strptime(fire, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC))
        for cron, ticker, fire in arms
    }
    assert len(table) == len(arms), "a cron appears twice in the case table"
    return table


_CRON_FIELDS = re.compile(r"([0-9]{1,2}) ([0-9]{1,2}) ([0-9]{1,2}) (12|1) \*")


def _fire_instant(cron: str) -> datetime:
    """The instant a fixed-date cron fires: December is 2026, January 2027."""
    match = _CRON_FIELDS.fullmatch(cron)
    assert match, f"cron is not five fixed fields with month 12 or 1: {cron!r}"
    minute, hour, day, month = (int(g) for g in match.groups())
    return datetime(2026 if month == 12 else 2027, month, day, hour, minute, tzinfo=UTC)


def _earliest_reveals() -> dict[str, datetime]:
    universe = load_universe(UNIVERSE_PATH)
    return {
        company.ticker: earliest_plausible_reveal(QUARTER, company.reveal_offset_days)
        for company in universe.enabled()
    }


def _triggers(name: str) -> dict[str, datetime]:
    """``{ticker: fire instant}`` for one file, through the case table."""
    table = _case_table(name)
    crons = _crons(name)
    assert sorted(table) == sorted(crons), (name, table, crons)
    return {table[cron][0]: _fire_instant(cron) for cron in crons}


def _jobs(text: str) -> dict[str, str]:
    """``{job id: text}`` for every job (job ids sit at two-space indentation)."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([A-Za-z0-9_-]+):\n", body)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def _caller_job(text: str) -> tuple[str, str]:
    """The job whose ``uses:`` is the local lock.yml, found by that line and not by its name."""
    found = [
        (job_id, block)
        for job_id, block in _jobs(text).items()
        if re.search(rf"(?m)^    uses: {re.escape(LOCAL_LOCK)}$", block)
    ]
    assert len(found) == 1, [job_id for job_id, _ in found]
    return found[0]


def _with_block(block: str) -> dict[str, str]:
    """The caller job's ``with:`` mapping, raw values, in file order."""
    match = re.search(r"(?m)^    with:\n((?:      [A-Za-z_]+: .*\n)+)", block)
    assert match, "the caller job has no with: block"
    pairs = [line.strip().split(": ", 1) for line in match.group(1).splitlines()]
    assert len({key for key, _ in pairs}) == len(pairs), "a with: key appears twice"
    return {key: value for key, value in pairs}


def _on_block(text: str) -> str:
    return text.split("\njobs:\n", 1)[0]


def _plan_script(text: str) -> str:
    plan = _jobs(text)["plan"]
    match = re.search(r"(?ms)^        run: \|\n(.*)\Z", plan)
    assert match, "the plan job has no run block"
    return textwrap.dedent(match.group(1))


def _lock_call_inputs() -> tuple[set[str], set[str], set[str]]:
    """lock.yml's workflow_call (all input names, required input names, required secret names)."""
    on_block = _on_block(LOCK_TEXT)
    call = on_block.split("\n  workflow_call:\n", 1)[1].split("\n  schedule:\n", 1)[0]
    inputs_part, secrets_part = call.split("\n    secrets:\n", 1)
    entries = re.findall(r"(?ms)^      ([a-z_]+):\n(.*?)(?=^      [a-z_]+:\n|\Z)", inputs_part)
    names = {name for name, _ in entries}
    required = {name for name, body in entries if "required: true" in body}
    secrets = set(re.findall(r"(?m)^      ([A-Z_]+):$", secrets_part))
    return names, required, secrets


def _expression_body(value: str) -> str:
    match = re.fullmatch(r"\$\{\{\s*(.*?)\s*\}\}", value.strip())
    assert match, f"not a single expression: {value!r}"
    return match.group(1)


# --- the files exist: the glob is exactly the expected set -----------------------------------


def test_the_production_callers_are_exactly_the_expected_set() -> None:
    assert FILE_NAMES == EXPECTED_FILES, FILE_NAMES


# --- Test 1: leads --------------------------------------------------------------------------


@pytest.mark.parametrize("name", FILE_NAMES)
def test_every_trigger_leads_its_earliest_plausible_reveal_by_the_margin(name: str) -> None:
    reveals = _earliest_reveals()
    for ticker, fired in _triggers(name).items():
        lead = reveals[ticker] - fired
        hours = lead / timedelta(hours=1)
        print(f"{name} {ticker}: fires {fired.isoformat()} lead {lead}")
        assert hours >= HARD_FLOOR_HOURS, (name, ticker, lead)
        assert hours >= MIN_LEAD_HOURS[name], (name, ticker, lead)
        assert fired < reveals[ticker]


# --- Test 2: coverage and cron shape ---------------------------------------------------------


@pytest.mark.parametrize("name", FILE_NAMES)
def test_each_file_names_every_enabled_company_exactly_once_with_fixed_crons(name: str) -> None:
    universe = load_universe(UNIVERSE_PATH)
    expected = sorted(c.ticker for c in universe.enabled())
    assert sorted(ticker for ticker, _ in _case_table(name).values()) == expected
    crons = _crons(name)
    assert len(crons) == len(expected) == len(set(crons))
    for cron in crons:
        match = _CRON_FIELDS.fullmatch(cron)
        assert match, cron
        minute = int(match.group(1))
        assert minute not in (0, 30), f"{cron}: avoid the busy :00 and :30 marks"
    assert "schedule:" in _code(_text(name))


# --- Test 3: fire window -----------------------------------------------------------------------


@pytest.mark.parametrize("name", FILE_NAMES)
def test_each_case_arm_names_the_instant_its_cron_fires_and_the_script_uses_a_72h_window(
    name: str,
) -> None:
    for cron, (_, fire) in _case_table(name).items():
        assert fire == _fire_instant(cron), (cron, fire)
    script = _plan_script(_text(name))
    assert 'fire_s="$(date -u -d "$FIRE" +%s)"' in script
    assert 'now_s="$(date -u +%s)"' in script
    assert '[ "$now_s" -lt "$fire_s" ] || [ "$now_s" -gt "$((fire_s + 72 * 3600))" ]' in script
    assert "this_year" not in script and "YEAR" not in script, "no bare year comparison"


# --- Test 4: the interface with lock.yml -------------------------------------------------------


@pytest.mark.parametrize("name", FILE_NAMES)
def test_the_caller_passes_exactly_what_lock_yml_declares(name: str) -> None:
    text = _text(name)
    _, block = _caller_job(text)
    passed = _with_block(block)
    names, required, secret_names = _lock_call_inputs()
    assert set(passed) <= names, sorted(set(passed) - names)
    assert required <= set(passed), sorted(required - set(passed))
    assert passed["action"] == "predict"
    assert passed["kind"] == "final"
    assert passed["mode"] == "live"
    secrets_match = re.search(r"(?m)^    secrets:\n((?:      [A-Z_]+: .*\n)+)", block)
    assert secrets_match, "the caller passes no secret"
    mapped = dict(line.strip().split(": ", 1) for line in secrets_match.group(1).splitlines())
    assert mapped == {"DATABASE_URL": "${{ secrets.DATABASE_URL }}"}
    assert set(mapped) == secret_names
    code = _code(text)
    assert not re.search(r"(?m)^\s*secrets:\s*inherit\b", code)
    assert "inherit" not in code


# --- Test 5: gating -------------------------------------------------------------------------


@pytest.mark.parametrize("name", FILE_NAMES)
def test_the_plan_job_gates_the_schedule_on_the_switch_and_validates_a_dispatch_ticker(
    name: str,
) -> None:
    script = _plan_script(_text(name))
    assert '[ "$LOCKS_ENABLED" != "true" ]' in script
    assert '[[ ! "$INPUT_TICKER" =~ ^[A-Z0-9]{2,12}$ ]]' in script
    env_block = re.search(r"(?m)^    env:\n((?:      [A-Z_]+: .*\n)+)", _jobs(_text(name))["plan"])
    assert env_block
    env = dict(line.strip().split(": ", 1) for line in env_block.group(1).splitlines())
    assert env["LOCKS_ENABLED"] == "${{ vars.LOCKS_ENABLED }}"
    assert env["INPUT_TICKER"] == "${{ inputs.ticker }}"
    assert env["CRON"] == "${{ github.event.schedule }}"
    _, block = _caller_job(_text(name))
    assert re.search(r"(?m)^    needs: plan$", block)
    assert re.search(r"(?m)^    if: \$\{\{ needs\.plan\.outputs\.proceed == 'true' \}\}$", block)


# --- Test 6: isolation -----------------------------------------------------------------------


@pytest.mark.parametrize("name", FILE_NAMES)
def test_isolation_no_concurrency_read_only_default_and_only_the_local_workflow(
    name: str,
) -> None:
    text = _text(name)
    code = _code(text)
    assert not re.search(r"(?m)^\s*concurrency\b", code), "a caller declares no concurrency"
    assert not re.search(r"(?m)^\s*group:", code)
    assert re.search(r"(?m)^permissions:\n  contents: read\n(?=\n)", code)
    assert len(re.findall(r"(?m)^\s*permissions:", code)) == 2  # workflow level + the lock job
    writes = [m.start() for m in re.finditer(r"contents: write", code)]
    assert len(writes) == 1
    job_id, block = _caller_job(text)
    assert "contents: write" in block, "contents write belongs to the lock job only"
    assert "contents: write" not in _jobs(text)["plan"]
    assert not re.search(r"(?m)^\s+id-token:|write-all", code)
    assert "pull_request" not in code and "workflow_run" not in code and "push:" not in code
    assert re.findall(r"(?m)^\s*-?\s*uses: (\S+)", code) == [LOCAL_LOCK], "no third-party action"
    for run in re.findall(r"(?ms)^        run: \|\n(.*?)(?=^  \S|\Z)", code):
        assert "${{" not in run, run[:80]
    assert "set -x" not in code and "xtrace" not in code
    assert job_id in _jobs(text)


# --- Test 7: one declaration of the ledger group ------------------------------------------------


def test_the_ledger_group_exists_in_exactly_one_place_and_it_is_lock_yml() -> None:
    holders = [
        p.name
        for p in sorted(WORKFLOWS.glob("*.yml"))
        if re.search(r"(?m)^\s*group:\s*ledger\s*$", p.read_text(encoding="utf-8"))
    ]
    assert holders == ["lock.yml"], holders
    # `ledger-proofs` (watchdog.yml's upgrade job, Plan 02-11) is a different group: match the
    # whole word, never the prefix.
    assert (
        sum(
            len(re.findall(r"group: ledger(?![\w-])", p.read_text(encoding="utf-8")))
            for p in WORKFLOWS.glob("*.yml")
        )
        == 1
    )


# --- Test 8: caller to callee composition (the scheduled and the dispatch path) -----------------

_LOCK_ENV = job_env_expressions(LOCK_TEXT)
_LOCK_IF = job_if_expression(LOCK_TEXT)
TICKERS = ("DMART", "TITAN", "ETERNAL")


def _caller_values(name: str, context: dict) -> dict[str, str]:
    _, block = _caller_job(_text(name))
    values: dict[str, str] = {}
    for key, raw in _with_block(block).items():
        if raw.startswith("${{"):
            values[key] = as_string(evaluate(_expression_body(raw), context))
        else:
            values[key] = raw
    return values


def _lock_context(event: str, inputs: dict[str, str], variables: dict[str, str]) -> dict:
    return {
        "github": {"event_name": event, "ref": "refs/heads/main"},
        "inputs": inputs,
        "vars": variables,
    }


def _caller_context(
    event: str, inputs: dict[str, str], variables: dict[str, str], ticker: str
) -> dict:
    return {
        "github": {"event_name": event, "ref": "refs/heads/main"},
        "inputs": inputs,
        "vars": variables,
        "needs": {"plan": {"outputs": {"proceed": "true", "ticker": ticker}}},
    }


@pytest.mark.parametrize("name", FILE_NAMES)
@pytest.mark.parametrize("ticker", TICKERS)
@pytest.mark.parametrize("lock_quarter", [None, "Q4FY27"])
@pytest.mark.parametrize("switch", [None, "false", "true"])
def test_composition_scheduled_path_reaches_lock_yml_as_a_live_final_lock(
    name: str, ticker: str, lock_quarter: str | None, switch: str | None
) -> None:
    variables = {k: v for k, v in (("LOCK_QUARTER", lock_quarter), ("LOCKS_ENABLED", switch)) if v}
    values = _caller_values(name, _caller_context("schedule", {}, variables, ticker))
    env = {
        key: as_string(evaluate(body, _lock_context("schedule", values, variables)))
        for key, body in _LOCK_ENV.items()
    }
    assert env["ACTION"] == "predict"
    assert env["KIND"] == "final", "the schedule default (weekly) must never win"
    assert env["MODE"] == "live", "the caller's literal, never a schedule default or rehearsal"
    assert env["TICKER"] == ticker
    assert env["QUARTER"] == (lock_quarter or "Q3FY27")
    assert env["CONFIRM_LIVE"] == ""
    assert env["EVENT"] == "schedule"
    admitted = evaluate(_LOCK_IF, _lock_context("schedule", values, variables))
    assert bool(admitted) is (switch == "true"), "the rehearsal branch is never taken"


@pytest.mark.parametrize("name", FILE_NAMES)
@pytest.mark.parametrize("ticker", TICKERS)
@pytest.mark.parametrize("confirm", ["", "LIVE"])
@pytest.mark.parametrize("quarter", ["Q3FY27", "Q4FY27"])
def test_composition_dispatch_path_is_always_live_and_passes_confirmation_through(
    name: str, ticker: str, confirm: str, quarter: str
) -> None:
    dispatch_inputs = {"ticker": ticker, "quarter": quarter, "confirm_live": confirm}
    values = _caller_values(
        name,
        _caller_context("workflow_dispatch", dispatch_inputs, {"LOCK_QUARTER": "Q1FY27"}, ticker),
    )
    env = {
        key: as_string(evaluate(body, _lock_context("workflow_dispatch", values, {})))
        for key, body in _LOCK_ENV.items()
    }
    assert (env["ACTION"], env["KIND"], env["MODE"]) == ("predict", "final", "live")
    assert env["TICKER"] == ticker
    assert env["QUARTER"] == quarter, "the input beats the repository variable"
    assert env["CONFIRM_LIVE"] == confirm
    assert env["EVENT"] == "workflow_dispatch"
    assert evaluate(_LOCK_IF, _lock_context("workflow_dispatch", values, {})), (
        "dispatch is admitted"
    )
    # lock.yml's Guard refuses a live dispatch without LIVE: proved by the Guard run in
    # test_lock_workflow.py, which executes the real Guard script.


# --- Test 8b: the plan job's script, run for real under bash -------------------------------------

_BASH = _working_bash()


_DEFAULT_NOW = datetime(2026, 12, 26, 0, 0, tzinfo=UTC)


def _run_plan(
    name: str, tmp_path: Path, env: dict[str, str], now: datetime = _DEFAULT_NOW
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    if _BASH is None:
        if os.environ.get("CI"):
            pytest.fail("no working POSIX bash on a CI machine: the plan run cannot be skipped")
        pytest.skip("no working POSIX bash on this machine; the plan cases run in CI")
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir(exist_ok=True)
    stub = stub_dir / "date"
    # `date -u +%s` answers the frozen "now"; every other call (the FIRE parse) is the real date.
    now_s = int(now.timestamp())
    stub.write_text(
        "#!/bin/sh\n"
        f'if [ "$*" = "-u +%s" ]; then echo {now_s}; exit 0; fi\n'
        'for real in /usr/bin/date /bin/date; do [ -x "$real" ] && exec "$real" "$@"; done\n'
        "exit 127\n",
        encoding="utf-8",
        newline="\n",
    )
    stub.chmod(0o755)
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    base = {
        k: v
        for k, v in os.environ.items()
        if k not in {"EVENT", "CRON", "INPUT_TICKER", "LOCKS_ENABLED"}
    }
    base["PATH"] = f"{stub_dir.as_posix()}{os.pathsep}{base.get('PATH', '')}"
    base["GITHUB_OUTPUT"] = output.as_posix()
    base.update(env)
    result = subprocess.run(
        [_BASH, "-eo", "pipefail", "-c", _plan_script(_text(name))],
        env=base,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    written = dict(
        line.split("=", 1)
        for line in output.read_text(encoding="utf-8").splitlines()
        if "=" in line
    )
    return result, written


_ON = {"EVENT": "schedule", "LOCKS_ENABLED": "true"}
_PROCEEDS = (
    timedelta(0),
    timedelta(minutes=13),
    timedelta(hours=20),
    timedelta(hours=36),
    timedelta(hours=71),
    FIRE_WINDOW,  # the window is inclusive at both ends
)
_SKIPS = (
    -timedelta(seconds=1),
    FIRE_WINDOW + timedelta(seconds=1),
    timedelta(hours=73),
    timedelta(days=365),  # the same fixed-date cron, one year later
    timedelta(days=366),
)


@pytest.mark.parametrize("name", FILE_NAMES)
@pytest.mark.parametrize("delay", _PROCEEDS, ids=str)
def test_plan_script_proceeds_when_started_up_to_72h_after_its_fire_instant(
    name: str, delay: timedelta, tmp_path: Path
) -> None:
    for cron, (ticker, fire) in _case_table(name).items():
        result, out = _run_plan(name, tmp_path, {**_ON, "CRON": cron}, now=fire + delay)
        assert result.returncode == 0, (cron, delay, result.stdout, result.stderr)
        assert out == {"proceed": "true", "ticker": ticker}, (cron, delay, out, result.stdout)


@pytest.mark.parametrize("name", FILE_NAMES)
@pytest.mark.parametrize("delay", _SKIPS, ids=str)
def test_plan_script_skips_cleanly_outside_the_window(
    name: str, delay: timedelta, tmp_path: Path
) -> None:
    for cron, (_, fire) in _case_table(name).items():
        result, out = _run_plan(name, tmp_path, {**_ON, "CRON": cron}, now=fire + delay)
        assert result.returncode == 0, (cron, delay, result.stderr)
        assert out == {"proceed": "false", "ticker": ""}, (cron, delay, out)
        assert "clean skip" in result.stdout


def test_eternal_trigger_a_started_after_new_year_still_locks(tmp_path: Path) -> None:
    """The 15 Dec diagnosis: 31 Dec 23:47 UTC started at 1 Jan 00:13 UTC must not skip."""
    started = datetime(2027, 1, 1, 0, 13, tzinfo=UTC)
    result, out = _run_plan(
        "final-lock-a.yml", tmp_path, {**_ON, "CRON": "47 23 31 12 *"}, now=started
    )
    assert result.returncode == 0, result.stderr
    assert out == {"proceed": "true", "ticker": "ETERNAL"}, (out, result.stdout)


@pytest.mark.parametrize("name", FILE_NAMES)
def test_plan_script_skips_cleanly_without_the_switch(name: str, tmp_path: Path) -> None:
    for cron, (_, fire) in _case_table(name).items():
        for switch in ("", "false", "TRUE", "1", "yes"):
            env = {"EVENT": "schedule", "CRON": cron, "LOCKS_ENABLED": switch}
            result, out = _run_plan(name, tmp_path, env, now=fire)
            assert result.returncode == 0, (cron, switch)
            assert out == {"proceed": "false", "ticker": ""}, (cron, switch, out)


@pytest.mark.parametrize("name", FILE_NAMES)
def test_plan_script_fails_loudly_on_an_unknown_cron_event_or_dispatch_ticker(
    name: str, tmp_path: Path
) -> None:
    unknown = {"EVENT": "schedule", "CRON": "0 0 1 1 *", "LOCKS_ENABLED": "true"}
    assert _run_plan(name, tmp_path, unknown)[0].returncode == 1
    assert _run_plan(name, tmp_path, {"EVENT": "push"})[0].returncode == 1
    for bad in ("", "d", "dmart", "DMART TITAN", "DMART\nTITAN", "ABCDEFGHIJKLM", "DMART;ls"):
        result, out = _run_plan(name, tmp_path, {"EVENT": "workflow_dispatch", "INPUT_TICKER": bad})
        assert result.returncode == 1, repr(bad)
        assert out == {}, repr(bad)
    good, out = _run_plan(name, tmp_path, {"EVENT": "workflow_dispatch", "INPUT_TICKER": "TITAN"})
    assert good.returncode == 0 and out == {"proceed": "true", "ticker": "TITAN"}


# --- Test 9: hard-coded live (D-19 guardrail 2, T-02-62) ------------------------------------------


@pytest.mark.parametrize("name", FILE_NAMES)
def test_hard_coded_live_mode_in_every_production_caller(name: str) -> None:
    text = _text(name)
    code = _code(text)
    _, block = _caller_job(text)
    # exactly one mode key in the with block, and its whole line is the bare token
    with_text = re.search(r"(?m)^    with:\n((?:      [A-Za-z_]+: .*\n)+)", block)
    assert with_text
    mode_lines = [ln for ln in with_text.group(1).splitlines() if re.match(r"^      mode:", ln)]
    assert mode_lines == ["      mode: live"], mode_lines
    # no with value anywhere is the string rehearsal, and no line of code mentions it at all
    assert all(value.strip().strip("'\"") != "rehearsal" for value in _with_block(block).values())
    assert "rehearsal" not in code.lower()
    # the dispatch inputs have no mode key (a manual dispatch is therefore always a live lock)
    on_code = _on_block(code)
    assert not re.search(r"(?m)^\s+mode:", on_code), "no mode dispatch input"
    # nothing reads a mode input
    assert not re.search(r"\binputs\.mode\b|\binputs\[.mode.\]", code)
    assert "mode" not in {line.strip().split(":", 1)[0] for line in on_code.splitlines()}, (
        "no mode key in the triggers"
    )


def test_hard_coded_live_glob_covers_every_production_caller_and_a_third_is_held_to_it() -> None:
    assert [p.name for p in sorted(WORKFLOWS.glob("final-lock-*.yml"))] == EXPECTED_FILES


# --- Task 2: the pair contract (B leads, separation, collisions, independence, deadlines) --------


def _weekly_lock_instants() -> list[datetime]:
    """Every Tuesday 06:00 UTC lock between 1 Dec 2026 and 31 Jan 2027, from lock.yml's cron."""
    assert re.search(r'(?m)^    - cron: "0 6 \* \* 2"$', LOCK_TEXT)
    day = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
    end = datetime(2027, 1, 31, 6, 0, tzinfo=UTC)
    instants = []
    while day <= end:
        if day.weekday() == 1:  # Tuesday
            instants.append(day)
        day += timedelta(days=1)
    return instants


def test_every_b_trigger_is_later_than_the_a_trigger_of_the_same_company() -> None:
    first, second = _triggers("final-lock-a.yml"), _triggers("final-lock-b.yml")
    assert first.keys() == second.keys()
    for ticker in first:
        assert second[ticker] > first[ticker], ticker


def test_the_two_triggers_of_a_company_are_at_least_twelve_hours_apart() -> None:
    first, second = _triggers("final-lock-a.yml"), _triggers("final-lock-b.yml")
    reveals = _earliest_reveals()
    for ticker in sorted(first):
        gap = second[ticker] - first[ticker]
        print(
            f"{ticker}: A {first[ticker]:%Y-%m-%d %H:%M}Z (lead {reveals[ticker] - first[ticker]}) "
            f"B {second[ticker]:%Y-%m-%d %H:%M}Z (lead {reveals[ticker] - second[ticker]}) "
            f"apart {gap}"
        )
        assert gap >= timedelta(hours=12), (ticker, gap)


def test_no_collisions_between_final_triggers_or_with_a_weekly_lock() -> None:
    instants = sorted(instant for name in EXPECTED_FILES for instant in _triggers(name).values())
    assert len(instants) == 6 and len(set(instants)) == 6, "six distinct trigger instants"
    for earlier, later in itertools.pairwise(instants):
        assert later - earlier >= timedelta(minutes=60), (earlier, later)
    for instant, weekly in itertools.product(instants, _weekly_lock_instants()):
        assert abs(instant - weekly) >= timedelta(minutes=60), (instant, weekly)


def test_the_two_files_are_independent_and_each_is_a_complete_caller() -> None:
    texts = {name: _text(name) for name in EXPECTED_FILES}
    assert len(set(texts.values())) == 2
    universe = load_universe(UNIVERSE_PATH)
    tickers = sorted(c.ticker for c in universe.enabled())
    for name, text in texts.items():
        other = next(n for n in EXPECTED_FILES if n != name)
        assert other not in text and other.removesuffix(".yml") not in text, (name, other)
        assert sorted(t for t, _ in _case_table(name).values()) == tickers
        job_id, _ = _caller_job(text)
        assert job_id == "lock"
        assert "needs: plan" in text and "workflow_dispatch:" in text
    # each is a complete caller on its own: same jobs, same interface into lock.yml
    first, second = (_jobs(t) for t in texts.values())
    assert list(first) == list(second)
    assert _with_block(_caller_job(texts[EXPECTED_FILES[0]])[1]) == _with_block(
        _caller_job(texts[EXPECTED_FILES[1]])[1]
    )


def test_the_latest_trigger_of_each_company_is_at_or_before_its_48h_deadline() -> None:
    reveals = _earliest_reveals()
    for ticker, reveal in reveals.items():
        deadline = reveal - timedelta(hours=HARD_FLOOR_HOURS)
        assert deadline == CONTEXT_DEADLINES[ticker], (ticker, deadline)
        latest = max(_triggers(name)[ticker] for name in EXPECTED_FILES)
        assert latest <= deadline, (ticker, latest, deadline)
        print(
            f"{ticker}: latest trigger {latest:%Y-%m-%d %H:%M}Z, deadline {deadline:%Y-%m-%d %H:%M}Z"
        )


def test_every_trigger_survives_the_worst_observed_delay_with_24h_to_spare() -> None:
    reveals = _earliest_reveals()
    for name in EXPECTED_FILES:
        for ticker, fired in _triggers(name).items():
            deadline = reveals[ticker] - timedelta(hours=HARD_FLOOR_HOURS)
            spare = deadline - (fired + OBSERVED_MAX_DELAY)
            print(
                f"{name} {ticker}: fires {fired:%Y-%m-%d %H:%M}Z, spare after worst delay {spare}"
            )
            assert spare >= REQUIRED_MARGIN, (name, ticker, spare)


def test_a_missing_final_lock_is_alerted_well_before_each_48h_deadline() -> None:
    """The first watchdog run inside the final_missing window, started as late as the worst delay
    observed, still reports before the 48h deadline with REQUIRED_MARGIN to spare."""
    from nowcaster.watchdog import FINAL_ALERT_BEFORE, FINAL_DEADLINE_BEFORE

    watchdog_text = (WORKFLOWS / "watchdog.yml").read_text(encoding="utf-8")
    assert re.search(r'(?m)^    - cron: "23 4 \* \* \*"$', watchdog_text)
    reveals = _earliest_reveals()
    for ticker, reveal in sorted(reveals.items()):
        opens = reveal - FINAL_ALERT_BEFORE
        deadline = reveal - FINAL_DEADLINE_BEFORE
        first = opens.replace(hour=4, minute=23, second=0, microsecond=0)
        if first < opens:
            first += timedelta(days=1)
        late = first + OBSERVED_MAX_DELAY
        print(
            f"{ticker}: window opens {opens:%d %b %H:%M}Z, first watchdog {first:%d %b %H:%M}Z, "
            f"worst start {late:%d %b %H:%M}Z, deadline {deadline:%d %b %H:%M}Z, "
            f"spare {deadline - late}"
        )
        assert deadline - late >= REQUIRED_MARGIN, (ticker, deadline - late)
