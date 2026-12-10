"""02-14: the scheduled weekly path of lock.yml, end to end, without a live write.

Composes the pieces the other workflow tests prove one by one, for the one event that matters
at go-live, a direct ``schedule`` event of ``lock.yml``:

- the trigger is exactly Tuesday 06:00 UTC, and its next firings from go-live are listed;
- the job runs in the single ``ledger`` concurrency group with queue max;
- (a) LOCKS_ENABLED unset (or anything but ``true``): the job-level ``if`` skips the job, so no
  step runs and nothing is written; even if it were admitted, the Guard step exits 1 before
  checkout;
- (b) LOCKS_ENABLED=true: inputs resolve to action predict, mode live, kind weekly, quarter
  Q3FY27, no ticker; the Guard passes; and the record step's own argument-building lines,
  executed in bash, produce exactly ``predict --quarter Q3FY27 --kind weekly --skip-expired``.

What that command then does against the real live chain (all three companies, the right
rules_seq and rules_hash, scratch ledger only) is ``tests/ledger/test_weekly_rehearsal.py``.
"""

from __future__ import annotations

import os
import re
import subprocess
from datetime import UTC, datetime, timedelta

import pytest

from tests.scripts.test_lock_input_resolution import LOCK_TEXT, admitted, resolve
from tests.scripts.test_lock_workflow import _BASH, _run_guard, _step


def _cron_tuesdays_0600(start: datetime, count: int) -> list[datetime]:
    """The next ``count`` firings of cron ``0 6 * * 2`` at or after ``start`` (UTC)."""
    day = start.replace(hour=6, minute=0, second=0, microsecond=0)
    if day < start:
        day += timedelta(days=1)
    while day.weekday() != 1:  # Tuesday
        day += timedelta(days=1)
    return [day + timedelta(weeks=i) for i in range(count)]


def test_the_weekly_trigger_is_tuesday_0600_utc_and_its_first_firings() -> None:
    schedule = re.search(r"(?m)^  schedule:\n((?:    - cron: .*\n)+)", LOCK_TEXT)
    assert schedule is not None
    assert re.findall(r'cron: "([^"]+)"', schedule.group(1)) == ["0 6 * * 2"]
    fires = _cron_tuesdays_0600(datetime(2026, 12, 11, 12, 0, tzinfo=UTC), 3)
    assert fires == [
        datetime(2026, 12, 15, 6, 0, tzinfo=UTC),
        datetime(2026, 12, 22, 6, 0, tzinfo=UTC),
        datetime(2026, 12, 29, 6, 0, tzinfo=UTC),
    ]


def test_the_job_is_in_the_ledger_group_with_queue_max() -> None:
    assert (
        "    concurrency:\n      group: ledger\n      cancel-in-progress: false\n      queue: max"
        in (LOCK_TEXT)
    )


@pytest.mark.parametrize("switch", [None, "", "false", "1", "yes"])
def test_a_with_the_switch_unset_or_off_the_scheduled_job_is_skipped(switch: str | None) -> None:
    variables = {} if switch is None else {"LOCKS_ENABLED": switch}
    assert not admitted("schedule", None, variables)
    # Defence in depth: if it were admitted anyway, the Guard stops it before checkout.
    if _BASH is None and not os.environ.get("CI"):
        pytest.skip("no working POSIX bash on this machine; the Guard case runs in CI")
    guard = _run_guard(MODE="live", EVENT="schedule", LOCKS_ENABLED=switch or "")
    assert guard.returncode == 1
    assert "a scheduled live lock requires LOCKS_ENABLED == true" in guard.stdout


def test_b_with_the_switch_on_the_job_resolves_to_the_weekly_live_lock() -> None:
    variables = {"LOCKS_ENABLED": "true"}
    assert admitted("schedule", None, variables)
    env = resolve("schedule", None, variables)
    assert (env["ACTION"], env["MODE"], env["KIND"], env["QUARTER"], env["TICKER"]) == (
        "predict",
        "live",
        "weekly",
        "Q3FY27",
        "",
    )
    guard = _run_guard(**{k: env[k] for k in ("ACTION", "MODE", "KIND", "QUARTER", "TICKER")})
    assert guard.returncode == 0, guard.stdout + guard.stderr
    assert (
        "resolved: event=schedule action=predict mode=live kind=weekly ticker= quarter=Q3FY27"
        in guard.stdout
    )


def test_b_the_record_step_builds_exactly_the_weekly_predict_command() -> None:
    if _BASH is None:
        if os.environ.get("CI"):
            pytest.fail("no working POSIX bash on a CI machine")
        pytest.skip("no working POSIX bash on this machine; this case runs in CI")
    step = _step("Append the record, export, verify and commit it (git witness first)")
    block = re.search(
        r'(?ms)^\s*predict_args=\(.*?^\s*uv run nowcast predict "\$\{predict_args\[@\]\}"$', step
    )
    assert block is not None, "the predict-argument block moved; update this test"
    script = "uv() { printf '%s\\n' \"$*\"; }\n" + block.group(0)
    env = {**os.environ, "QUARTER": "Q3FY27", "KIND": "weekly", "TICKER": ""}
    result = subprocess.run(
        [_BASH, "-eo", "pipefail", "-c", script],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (
        result.stdout.strip() == "run nowcast predict --quarter Q3FY27 --kind weekly --skip-expired"
    )
