"""The watchdog's daily instant against the final-lock schedule (D-05, D-06, OPS-02).

The watchdog runs once a day at ``WATCHDOG_CRON``. Its final-lock rule alerts from
``FINAL_ALERT_BEFORE`` (112 hours) before a company's earliest plausible reveal when no final lock
exists. GitHub has started scheduled runs on this repository up to 18h38m late, so the timing facts
below allow for that delay. They must hold for every company, computed from the REAL reveals in
``config/universe.toml`` and the REAL crons in ``final-lock-a.yml`` and ``final-lock-b.yml`` (never
from hard-coded dates):

1. Trigger A fires at least the worst observed delay plus 3 hours BEFORE the alert starts, so a
   healthy run of A that GitHub started late is never reported as missing.
2. The first daily watchdog run inside the alert window comes at least 6 hours BEFORE trigger B,
   so a person who reads the alert about a missed A can dispatch B early (or fix the cause).
3. Trigger B fires at least 4 hours BEFORE the 48h deadline (the schedule test separately requires
   24h of margin over the worst observed delay).

The daily instant also stays clear of the 02:00 UTC collection and the Tuesday 06:00 UTC lock.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, time, timedelta

import pytest
from nowcaster.watchdog import FINAL_ALERT_BEFORE, FINAL_DEADLINE_BEFORE

from tests.scripts.test_final_lock_schedule import (
    OBSERVED_MAX_DELAY,
    _earliest_reveals,
    _triggers,
)

WATCHDOG_CRON = "23 4 * * *"
COLLECT_HOUR_UTC = 2  # collect.yml: daily at 02:00 UTC
WEEKLY_LOCK_HOUR_UTC = 6  # lock.yml: Tuesday 06:00 UTC

ALERT_MARGIN = OBSERVED_MAX_DELAY + timedelta(hours=3)  # trigger A to the start of the alert
A_TO_B_MARGIN = timedelta(hours=6)  # first watchdog run after A to trigger B
DEADLINE_MARGIN = timedelta(hours=4)  # trigger B to the 48h deadline
CLEAR_OF_COLLECT = timedelta(hours=2)
CLEAR_OF_WEEKLY = timedelta(hours=1)

_CRON = re.fullmatch(r"([0-9]{1,2}) ([0-9]{1,2}) \* \* \*", WATCHDOG_CRON)
assert _CRON is not None, "the watchdog runs daily: five fields, the last three are stars"
RUN_AT = time(hour=int(_CRON.group(2)), minute=int(_CRON.group(1)))


def first_run_after(instant: datetime) -> datetime:
    """The first daily watchdog run strictly after ``instant`` (UTC)."""
    candidate = datetime.combine(instant.date(), RUN_AT, tzinfo=UTC)
    return candidate if candidate > instant else candidate + timedelta(days=1)


TICKERS = sorted(_triggers("final-lock-a.yml"))


def test_both_triggers_name_the_same_companies() -> None:
    assert sorted(_triggers("final-lock-b.yml")) == TICKERS
    assert TICKERS, "no company has a trigger"


@pytest.mark.parametrize("ticker", TICKERS)
def test_trigger_a_leaves_the_worst_delay_plus_three_hours_before_the_alert(ticker: str) -> None:
    reveal = _earliest_reveals()[ticker]
    a = _triggers("final-lock-a.yml")[ticker]
    lead = reveal - a
    print(f"{ticker}: A fires {a.isoformat()}, lead {lead}")
    assert lead >= FINAL_ALERT_BEFORE + ALERT_MARGIN, (ticker, lead)


@pytest.mark.parametrize("ticker", TICKERS)
def test_the_first_daily_run_inside_the_alert_comes_six_hours_before_trigger_b(
    ticker: str,
) -> None:
    reveal = _earliest_reveals()[ticker]
    a = _triggers("final-lock-a.yml")[ticker]
    b = _triggers("final-lock-b.yml")[ticker]
    run = first_run_after(reveal - FINAL_ALERT_BEFORE - timedelta(seconds=1))
    print(f"{ticker}: A {a.isoformat()} first alerting run {run.isoformat()} B {b.isoformat()}")
    assert reveal - run <= FINAL_ALERT_BEFORE
    assert a + OBSERVED_MAX_DELAY < run, "the alerting run must come after A even if A ran late"
    assert b - run >= A_TO_B_MARGIN, (ticker, b - run)


@pytest.mark.parametrize("ticker", TICKERS)
def test_no_daily_run_before_the_alert_window_flags_a_late_but_healthy_trigger_a(
    ticker: str,
) -> None:
    reveal = _earliest_reveals()[ticker]
    a = _triggers("final-lock-a.yml")[ticker]
    run = first_run_after(a)
    while run <= a + OBSERVED_MAX_DELAY:
        assert reveal - run > FINAL_ALERT_BEFORE, (ticker, run)
        run += timedelta(days=1)


@pytest.mark.parametrize("ticker", TICKERS)
def test_trigger_b_fires_four_hours_before_the_48h_deadline(ticker: str) -> None:
    reveal = _earliest_reveals()[ticker]
    b = _triggers("final-lock-b.yml")[ticker]
    deadline = reveal - FINAL_DEADLINE_BEFORE
    print(f"{ticker}: B {b.isoformat()} deadline {deadline.isoformat()}")
    assert deadline - b >= DEADLINE_MARGIN, (ticker, deadline - b)


def test_the_daily_instant_is_clear_of_the_collection_and_the_weekly_lock() -> None:
    minutes = RUN_AT.hour * 60 + RUN_AT.minute
    assert minutes - COLLECT_HOUR_UTC * 60 >= CLEAR_OF_COLLECT / timedelta(minutes=1)
    assert WEEKLY_LOCK_HOUR_UTC * 60 - minutes >= CLEAR_OF_WEEKLY / timedelta(minutes=1)
    assert RUN_AT.minute not in (0, 30), "avoid the busy :00 and :30 marks"


def test_the_helper_rolls_to_the_next_day_after_the_daily_instant() -> None:
    before = datetime(2026, 12, 28, 17, 47, tzinfo=UTC)
    assert first_run_after(before) == datetime(2026, 12, 29, 4, 23, tzinfo=UTC)
    early = datetime(2026, 12, 29, 1, 0, tzinfo=UTC)
    assert first_run_after(early) == datetime(2026, 12, 29, 4, 23, tzinfo=UTC)
    exactly = datetime(2026, 12, 29, 4, 23, tzinfo=UTC)
    assert first_run_after(exactly) == datetime(2026, 12, 30, 4, 23, tzinfo=UTC)
