"""How lock.yml resolves its inputs, the job-level gate, and the rehearsal-isolation property.

The lock job's env expressions and its job-level ``if`` are pulled out of lock.yml and evaluated
with ``tests/scripts/gha_expr.py`` under GitHub's DOCUMENTED expression semantics. That proves
what the expressions mean for four ways of reaching the workflow (direct schedule, called from
a scheduled caller, direct dispatch, called from a dispatch caller). It does not prove how
GitHub populates ``github.event_name``, ``inputs`` and ``vars`` inside a called workflow
(RESEARCH assumption A4): only the scheduled-caller rehearsal on GitHub (Plan 02-14) confirms it.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import pytest

from tests.scripts.gha_expr import (
    UnsupportedExpression,
    as_string,
    evaluate,
    job_env_expressions,
    job_if_expression,
    truthy,
)

LOCK_TEXT = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "lock.yml").read_text(
    encoding="utf-8"
)
ENV_EXPRESSIONS = job_env_expressions(LOCK_TEXT)
IF_EXPRESSION = job_if_expression(LOCK_TEXT)

DISPATCH_DEFAULTS = {
    "action": "predict",
    "mode": "rehearsal",
    "quarter": "Q3FY27",
    "confirm_live": "",
    "kind": "dispatch",
    "ticker": "",
}


def _context(
    event: str, inputs: dict[str, str] | None = None, variables: dict[str, str] | None = None
) -> dict[str, Any]:
    return {
        "github": {"event_name": event, "ref": "refs/heads/main"},
        "inputs": inputs or {},
        "vars": variables or {},
    }


def resolve(
    event: str, inputs: dict[str, str] | None = None, variables: dict[str, str] | None = None
) -> dict[str, str]:
    context = _context(event, inputs, variables)
    return {name: as_string(evaluate(body, context)) for name, body in ENV_EXPRESSIONS.items()}


def admitted(
    event: str, inputs: dict[str, str] | None = None, variables: dict[str, str] | None = None
) -> bool:
    return truthy(evaluate(IF_EXPRESSION, _context(event, inputs, variables)))


# --- Test 9: the resolution matrix --------------------------------------------------------


def test_direct_schedule_resolves_to_the_weekly_live_defaults() -> None:
    env = resolve("schedule", None, {"LOCKS_ENABLED": "true"})
    assert env["ACTION"] == "predict"
    assert env["MODE"] == "live"
    assert env["KIND"] == "weekly"
    assert env["TICKER"] == ""
    assert env["CONFIRM_LIVE"] == ""
    assert env["EVENT"] == "schedule"
    assert env["LOCKS_ENABLED"] == "true"
    assert env["QUARTER"] == "Q3FY27"  # fallback when LOCK_QUARTER is unset
    named = resolve("schedule", None, {"LOCKS_ENABLED": "true", "LOCK_QUARTER": "Q4FY27"})
    assert named["QUARTER"] == "Q4FY27"  # from the repo variable, never from the clock


FINAL_CALL = {
    "action": "predict",
    "mode": "live",
    "quarter": "Q3FY27",
    "kind": "final",
    "ticker": "DMART",
    "confirm_live": "",
}


def test_called_from_a_scheduled_caller_explicit_inputs_beat_the_schedule_defaults() -> None:
    env = resolve("schedule", FINAL_CALL, {"LOCKS_ENABLED": "true"})
    assert env["KIND"] == "final"
    assert env["TICKER"] == "DMART"
    assert env["MODE"] == "live"
    assert env["ACTION"] == "predict"
    assert env["EVENT"] == "schedule"
    rehearsal = resolve("schedule", {**FINAL_CALL, "mode": "rehearsal"})
    assert rehearsal["MODE"] == "rehearsal"
    assert rehearsal["KIND"] == "final"
    later = resolve("schedule", {**FINAL_CALL, "quarter": "Q4FY27"}, {"LOCK_QUARTER": "Q3FY27"})
    assert later["QUARTER"] == "Q4FY27"  # explicit input over the repo variable


def test_direct_dispatch_values_are_exactly_the_inputs() -> None:
    env = resolve("workflow_dispatch", DISPATCH_DEFAULTS)
    assert (env["MODE"], env["KIND"], env["QUARTER"], env["ACTION"]) == (
        "rehearsal",
        "dispatch",
        "Q3FY27",
        "predict",
    )
    assert env["EVENT"] == "workflow_dispatch"
    weekly_live = resolve(
        "workflow_dispatch",
        {**DISPATCH_DEFAULTS, "mode": "live", "kind": "weekly", "confirm_live": "LIVE"},
        {"LOCK_QUARTER": "Q2FY27"},
    )
    assert (weekly_live["MODE"], weekly_live["KIND"], weekly_live["CONFIRM_LIVE"]) == (
        "live",
        "weekly",
        "LIVE",
    )
    assert weekly_live["QUARTER"] == "Q3FY27"  # the dispatch input default, not the variable
    for kind in ("dispatch", "weekly", "final"):
        got = resolve("workflow_dispatch", {**DISPATCH_DEFAULTS, "kind": kind})
        assert got["MODE"] == "rehearsal", "a dispatch is live only when the input says live"


def test_called_from_a_dispatch_caller_explicit_inputs_win() -> None:
    env = resolve(
        "workflow_dispatch",
        {**DISPATCH_DEFAULTS, "kind": "final", "ticker": "TITAN", "mode": "rehearsal"},
    )
    assert (env["KIND"], env["TICKER"], env["MODE"]) == ("final", "TITAN", "rehearsal")
    assert env["EVENT"] == "workflow_dispatch"


# --- Test 10: the job-level gate -----------------------------------------------------------


def test_gate_cases() -> None:
    assert not admitted("schedule", None, {})
    assert admitted("schedule", None, {"LOCKS_ENABLED": "true"})
    assert not admitted("schedule", FINAL_CALL, {})
    assert admitted("schedule", FINAL_CALL, {"LOCKS_ENABLED": "true"})
    assert admitted("schedule", {**FINAL_CALL, "mode": "rehearsal"}, {})  # the D-19 carve-out
    for variables in ({}, {"LOCKS_ENABLED": "true"}, {"LOCKS_ENABLED": "false"}):
        assert admitted("workflow_dispatch", DISPATCH_DEFAULTS, variables)
        assert admitted("workflow_dispatch", {**DISPATCH_DEFAULTS, "mode": "live"}, variables)


@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch"])
@pytest.mark.parametrize("mode_input", ["", "rehearsal", "live", "REHEARSAL", "Live", "preview"])
@pytest.mark.parametrize("switch", [None, "true", "false", "TRUE", "1"])
def test_rehearsal_isolation_no_live_schedule_event_is_admitted_without_the_exact_switch(
    event: str, mode_input: str, switch: str | None
) -> None:
    variables = {} if switch is None else {"LOCKS_ENABLED": switch}
    inputs = {"mode": mode_input} if mode_input else {}
    if admitted(event, inputs, variables) and event == "schedule":
        mode = resolve(event, inputs, variables)["MODE"]
        if mode == "live":
            # GitHub's == is case-insensitive, so the if may admit TRUE; the Guard then refuses
            # it. What must never happen is an admitted live schedule with the switch unset,
            # false or 1.
            assert (switch or "").lower() == "true", (mode_input, switch)


# --- Test 11: evaluator discipline and observability ---------------------------------------


def test_every_expression_in_the_lock_job_is_inside_the_evaluator_subset() -> None:
    assert set(ENV_EXPRESSIONS) >= {
        "ACTION",
        "MODE",
        "KIND",
        "QUARTER",
        "TICKER",
        "CONFIRM_LIVE",
        "EVENT",
        "LOCKS_ENABLED",
        "GIT_REF",
    }
    for name, body in {**ENV_EXPRESSIONS, "if": IF_EXPRESSION}.items():
        try:
            evaluate(body, _context("schedule"))
        except UnsupportedExpression as exc:
            pytest.fail(f"{name}: {body!r} is outside the evaluator subset: {exc}")


def test_the_evaluator_rejects_what_it_does_not_support() -> None:
    for expression in ("contains(github.ref, 'x')", "1 < 2", "github['ref']", "a ? b : c"):
        with pytest.raises(UnsupportedExpression):
            evaluate(expression, _context("schedule"))


def test_the_evaluator_follows_the_documented_semantics() -> None:
    ctx = {"a": "x", "e": "", "n": None}
    assert evaluate("a && 'y'", ctx) == "y"
    assert evaluate("e && 'y'", ctx) == ""
    assert evaluate("e || 'z'", ctx) == "z"
    assert evaluate("missing.prop || 'z'", ctx) == "z"
    assert evaluate("a == 'X'", ctx) is True  # case-insensitive
    assert evaluate("missing == ''", ctx) is True  # null coerces like ''
    assert evaluate("!e", ctx) is True
    assert evaluate("(a == 'x') && !(e != '')", ctx) is True
    assert evaluate("'it''s'", ctx) == "it's"


# --- Test 12: rehearsal isolation, expression matrix (D-19 guardrail 1) ---------------------

EVENTS = ("schedule", "workflow_dispatch")
MODES = ("", "rehearsal", "live", "REHEARSAL", "Live", "preview")
SWITCHES: tuple[str | None, ...] = (None, "true", "false", "TRUE", "1")


def _guard_accepts(env: dict[str, str]) -> bool:
    """The Guard's decision about MODE, as the shell step makes it (exact strings only)."""
    if env["MODE"] not in ("rehearsal", "live"):
        return False
    if env["MODE"] == "live":
        if env["EVENT"] == "schedule":
            return env["LOCKS_ENABLED"] == "true"
        return env["CONFIRM_LIVE"] == "LIVE"
    return True


def _targets_live(env: dict[str, str]) -> bool:
    """The Prepare step: live targets only when MODE is exactly live, scratch otherwise."""
    return env["MODE"] == "live"


def _cases() -> list[tuple[str, str, str | None]]:
    return list(itertools.product(EVENTS, MODES, SWITCHES))


@pytest.mark.parametrize(("event", "mode_input", "switch"), _cases())
def test_rehearsal_isolation_matrix(event: str, mode_input: str, switch: str | None) -> None:
    variables = {} if switch is None else {"LOCKS_ENABLED": switch}
    # An empty mode input models a direct trigger with no inputs; a confirmed live dispatch is
    # the best case for a live write, which is exactly the case the property must still bound.
    inputs = {"action": "predict", "mode": mode_input, "confirm_live": "LIVE"} if mode_input else {}
    if not admitted(event, inputs, variables):
        # (d) a direct schedule (mode input empty) without the switch is not admitted at all.
        return
    env = resolve(event, inputs, variables)
    accepted = _guard_accepts(env)
    if event == "schedule" and env["LOCKS_ENABLED"] != "true":
        # (a) never a live target: MODE is rehearsal (or garbage) and the Guard says so.
        assert not (accepted and _targets_live(env)), (event, mode_input, switch, env)
    if accepted and env["MODE"] != "live":
        # (b) every accepted non-live mode goes to the scratch schema and the scratch branch.
        assert not _targets_live(env)
        assert env["MODE"] == "rehearsal"
    assert env["EVENT"] == event


@pytest.mark.parametrize("switch", [None, "true", "false"])
def test_rehearsal_isolation_carve_out_is_admitted_and_scratch_only(switch: str | None) -> None:
    variables = {} if switch is None else {"LOCKS_ENABLED": switch}
    caller = {**FINAL_CALL, "mode": "rehearsal"}  # the shape of Plan 02-14's temporary caller
    assert admitted("schedule", caller, variables)
    env = resolve("schedule", caller, variables)
    assert env["MODE"] == "rehearsal"
    assert _guard_accepts(env)
    assert not _targets_live(env)


@pytest.mark.parametrize("switch", [None, "false", "1", "yes"])
def test_rehearsal_isolation_direct_schedule_without_the_switch_is_not_admitted(
    switch: str | None,
) -> None:
    variables = {} if switch is None else {"LOCKS_ENABLED": switch}
    assert not admitted("schedule", None, variables)
    # A caller that passes anything but the explicit rehearsal mode does not get the carve-out.
    for mode in ("", "live", "preview", "dispatch"):
        inputs = {**FINAL_CALL, "mode": mode}
        assert not admitted("schedule", inputs, variables), mode
