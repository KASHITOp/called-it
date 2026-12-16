"""Plan 02-10: ``nowcast watchdog`` and the pure evaluator behind it.

Tracer: the command over a REAL chain in a temp SQLite store with the SYNTHETIC seed: healthy
exits 0, a database ahead of git exits 1, an unreachable database exits 1.

The rule tests call the pure ``evaluate`` with a fixed instant and SYNTHETIC inputs (ledger
records, run rows, proof states, workflow caller texts). The real workflow files are never read
here (Plan 02-11 runs the same guards over them). Every instant is a literal; nothing here reads
the wall clock, touches the network or uses real predictions.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
import respx
import sqlalchemy as sa
from calledit_data.collectors import play
from calledit_data.collectors.forward import expected_runs
from calledit_data.store.runs import CollectorRunIn, insert_collector_run
from nowcaster.exit_codes import EXIT_OK
from nowcaster.official import LedgerRecord
from nowcaster.watchdog import (
    COLLECTOR_FRESHNESS,
    FINAL_ALERT_AFTER,
    FINAL_ALERT_BEFORE,
    FINAL_DEADLINE_BEFORE,
    HEAD_LAG,
    PRODUCTION_LOCK_CALLERS,
    PROOF_MISSING_AFTER,
    PROOF_PENDING_AFTER,
    WEEKLY_DUE_AFTER,
    WEEKLY_WINDOW,
    Evaluation,
    Finding,
    HeadInfo,
    ProofInfo,
    RunInfo,
    WatchdogInput,
    caller_mode,
    check_lock_callers,
    check_rehearsal_callers,
    evaluate,
    fingerprint,
    render_report,
)

from tests.conftest import REPO_ROOT
from tests.data.collector_helpers import (
    fake_parse_dom,
    make_plan,
    mock_apple,
    mock_play,
    run,
)
from tests.ledger.lock_helpers import LOCK_TIME, LockEnv

QUARTER = "Q3FY27"
SOURCES = REPO_ROOT / "config" / "sources.toml"

# --- SYNTHETIC building blocks for the pure rule tests -----------------------------------------

NOW = datetime(2026, 12, 2, 4, 23, 0, tzinfo=UTC)  # Wednesday
TUESDAY = datetime(2026, 12, 1, 6, 0, 0, tzinfo=UTC)
WEEKLY_FROM = date(2026, 12, 1)
REVEALS = {
    "DMART": datetime(2026, 12, 31, 18, 30, 0, tzinfo=UTC),
    "ETERNAL": datetime(2027, 1, 6, 18, 30, 0, tzinfo=UTC),
    "TITAN": datetime(2027, 1, 1, 18, 30, 0, tzinfo=UTC),
}
EXPECTED = (("apple_rss", "*"), ("apple_lookup", "111"), ("careers", "DMART"))


def ts(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def rec(seq: int, **payload: str) -> LedgerRecord:
    return LedgerRecord(seq=seq, hash=f"{seq:064x}", payload=MappingProxyType(payload))


def prediction(
    seq: int, ticker: str, at: datetime, kind: str = "weekly", quarter: str = QUARTER
) -> LedgerRecord:
    return rec(
        seq,
        record_kind="prediction",
        ticker=ticker,
        fiscal_quarter=quarter,
        lock_kind=kind,
        locked_at=ts(at),
    )


def gap(seq: int, ticker: str, at: datetime, kind: str = "weekly") -> LedgerRecord:
    return rec(
        seq,
        record_kind="gap",
        ticker=ticker,
        fiscal_quarter=QUARTER,
        lock_kind=kind,
        attempted_at=ts(at),
    )


RULES = rec(0, record_kind="rules", recorded_at="2026-11-28T03:30:00Z")


def healthy_ledger() -> tuple[LedgerRecord, ...]:
    at = TUESDAY + timedelta(minutes=5)
    return (
        RULES,
        prediction(1, "DMART", at),
        prediction(2, "ETERNAL", at),
        prediction(3, "TITAN", at),
    )


CALLER_TEMPLATE = """\
# Final pre-reveal lock (SYNTHETIC test caller)
name: final-lock-a

on:
  workflow_dispatch:

jobs:
  plan:
    runs-on: ubuntu-24.04
    steps:
      - run: echo plan
@PLAN_EXTRA@
  lock:
    needs: plan
    permissions:
      contents: write
    uses: ./.github/workflows/lock.yml
    with:
      action: predict
@MODE@
      quarter: Q3FY27
      kind: final
      ticker: DMART
@LOCK_EXTRA@
    secrets:
      DATABASE_URL: x
"""


def caller_text(
    mode: str | None = "      mode: live", plan_extra: str = "", lock_extra: str = ""
) -> str:
    """A minimal production-caller text; ``mode`` is the exact mode line (None: no such line)."""
    text = CALLER_TEMPLATE.replace("@PLAN_EXTRA@\n", plan_extra + "\n" if plan_extra else "")
    text = text.replace("@MODE@\n", mode + "\n" if mode is not None else "")
    return text.replace("@LOCK_EXTRA@\n", lock_extra + "\n" if lock_extra else "")


HEALTHY_CALLER = caller_text()
PLAIN_WORKFLOW = "name: x\non:\n  workflow_dispatch:\njobs:\n  a:\n    runs-on: ubuntu-24.04\n"


def healthy_callers() -> dict[str, str | None]:
    return {name: HEALTHY_CALLER for name in PRODUCTION_LOCK_CALLERS}


def healthy_listing() -> dict[str, str | None]:
    """The two production callers plus five workflows that never call lock.yml (site.yml: Phase 4)."""
    files: dict[str, str | None] = dict(healthy_callers())
    for name in ("lock.yml", "watchdog.yml", "collect.yml", "ci-postgres.yml", "site.yml"):
        files[name] = PLAIN_WORKFLOW
    return files


def active_states() -> dict[str, str]:
    states = {name: "active" for name in healthy_listing()}
    return states


def make_input(**over: Any) -> WatchdogInput:
    """A fully healthy input at NOW; each test overrides only what it is about."""
    ledger = over.get("ledger", healthy_ledger())
    head = ledger[-1] if ledger else None
    now = over.get("now", NOW)
    at = now - timedelta(hours=2)
    defaults: dict[str, Any] = {
        "now": now,
        "quarter": QUARTER,
        "reveals": REVEALS,
        "ledger": ledger,
        "lock_callers": healthy_callers(),
        "workflow_files": healthy_listing(),
        "db_head": None if head is None else HeadInfo(head.seq, head.hash, TUESDAY),
        "runs": {
            ("apple_rss", "*"): RunInfo("ok", None, at),
            ("apple_lookup", "111"): RunInfo("ok", None, at),
            ("careers", "DMART"): RunInfo("unavailable", "no_public_feed", at),
        },
        "expected_runs": EXPECTED,
        "proofs": {} if head is None else {head.seq: ProofInfo(0, TUESDAY)},
        "workflow_states": active_states(),
        "locks_enabled": "true",
        "weekly_from": WEEKLY_FROM,
        "verifier_exit": 0,
    }
    defaults.update(over)
    return WatchdogInput(**defaults)


def codes(ev: Evaluation, *, notes: bool = False) -> list[str]:
    return [f.code for f in (ev.notes if notes else ev.alerts)]


def of(ev: Evaluation, code: str) -> list[Finding]:
    return [f for f in ev.alerts if f.code == code]


def assert_clean_text(ev: Evaluation) -> None:
    """No URL, no at sign, no path separator in any finding or in the report."""
    texts = [f"{f.code} {f.subject} {f.message}" for f in (*ev.alerts, *ev.notes)]
    texts.append(render_report(ev))
    for text in texts:
        assert "http" not in text.lower()
        assert "@" not in text
        assert "\\" not in text
        assert "/" not in text


# --- the CLI tracer over a real chain -----------------------------------------------------------


def _lock_and_export(env: LockEnv, tmp_path: Path) -> Path:
    """Rules record and three SYNTHETIC predictions locked at LOCK_TIME, exported to a temp dir."""
    env.load_seed()
    assert env.rules().exit_code == 0
    assert env.predict().exit_code == EXIT_OK
    out = tmp_path / "exported-ledger"
    exported = env.invoke(["ledger", "export", "--out", str(out)], LOCK_TIME)
    assert exported.exit_code == 0, exported.output
    _seed_healthy_runs(env.engine)
    return out


def _seed_healthy_runs(engine: sa.Engine) -> None:
    """One healthy run row per expected collector subject, at LOCK_TIME (SYNTHETIC)."""
    with engine.begin() as conn:
        for source, subject in expected_runs(make_plan()):
            careers = source == "careers"
            insert_collector_run(
                conn,
                CollectorRunIn(
                    source=source,
                    subject=subject,
                    status="unavailable" if careers else "ok",
                    rows_written=0 if careers else 1,
                    started_at=LOCK_TIME,
                    finished_at=LOCK_TIME,
                    error="no_public_feed" if careers else None,
                ),
            )


def _callers_dir(tmp_path: Path, extra: Mapping[str, str] | None = None) -> Path:
    """A temp workflows directory holding the two SYNTHETIC healthy production callers."""
    directory = tmp_path / "workflows"
    directory.mkdir(exist_ok=True)
    for name in PRODUCTION_LOCK_CALLERS:
        (directory / name).write_text(HEALTHY_CALLER, encoding="utf-8")
    for name, text in (extra or {}).items():
        (directory / name).write_text(text, encoding="utf-8")
    return directory


def _states_file(tmp_path: Path) -> Path:
    path = tmp_path / "states.json"
    path.write_text(json.dumps({name: "active" for name in PRODUCTION_LOCK_CALLERS}))
    return path


def _watchdog(
    env: LockEnv,
    ledger_dir: Path,
    at: datetime,
    tmp_path: Path,
    *extra: str,
    workflows: Path | None = None,
):
    report = tmp_path / "report" / "watchdog-report.md"
    args = [
        "watchdog",
        "--quarter",
        QUARTER,
        "--ledger-dir",
        str(ledger_dir),
        "--report",
        str(report),
        "--sources",
        str(SOURCES),
        "--workflows-dir",
        str(workflows if workflows is not None else _callers_dir(tmp_path)),
        "--workflow-states",
        str(_states_file(tmp_path)),
        "--verifier-exit",
        "0",
        *extra,
    ]
    return env.invoke(args, at), report


def test_a_healthy_chain_exits_0_with_no_alert_line(lock_env: LockEnv, tmp_path: Path) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    result, report = _watchdog(lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path)
    assert result.exit_code == 0, result.output
    assert "ALERT" not in result.output
    assert "0 alert(s)" in result.output
    assert report.is_file()


def test_a_database_ahead_of_git_for_more_than_three_hours_exits_1(
    lock_env: LockEnv, tmp_path: Path
) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    # one more lock reaches the database but is never exported (the git witness push failed)
    later = LOCK_TIME + timedelta(hours=1)
    assert lock_env.predict("Q3FY27", later).exit_code == EXIT_OK
    assert lock_env.count() == 7

    result, _ = _watchdog(lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path)
    assert result.exit_code == 1, result.output
    assert "ALERT git_behind_db ledger:" in result.output

    # inside the 3 hour lag the same state is not yet a problem
    result, _ = _watchdog(lock_env, ledger, later + timedelta(hours=3), tmp_path)
    assert result.exit_code == 0, result.output
    result, _ = _watchdog(lock_env, ledger, later + timedelta(hours=3, seconds=1), tmp_path)
    assert result.exit_code == 1, result.output


def test_an_unreachable_database_is_a_loud_alert_never_a_fallback(
    lock_env: LockEnv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    missing = tmp_path / "secret-dir" / "gone.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{missing.as_posix()}")
    result, _ = _watchdog(lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path)
    assert result.exit_code == 1, result.output
    assert "ALERT db_unreachable database:" in result.output
    assert "NOTE not_evaluated collectors:" in result.output
    assert "secret-dir" not in result.output and "gone.db" not in result.output
    assert not missing.exists() and not missing.parent.exists()  # nothing was created either


def test_alert_lines_and_the_report_carry_no_url_at_sign_or_sqlite_path(
    lock_env: LockEnv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'nowhere.db').as_posix()}")
    result, report = _watchdog(lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path)
    assert result.exit_code == 1
    for text in (result.output, report.read_text(encoding="utf-8")):
        assert "http" not in text.lower()
        assert "@" not in text
        assert "sqlite" not in text.lower()
        assert ".db" not in text
        assert str(tmp_path) not in text and tmp_path.as_posix() not in text


def test_help_lists_every_option() -> None:
    from nowcaster.cli import app
    from typer.testing import CliRunner

    result = CliRunner().invoke(app, ["watchdog", "--help"])
    assert result.exit_code == 0
    for option in (
        "--quarter",
        "--ledger-dir",
        "--report",
        "--inject-failure",
        "--sources",
        "--proof-status",
        "--workflow-states",
        "--verifier-exit",
        "--locks-enabled",
        "--weekly-from",
        "--workflows-dir",
    ):
        assert option in result.output


def test_a_bad_weekly_from_is_refused_with_exit_2(lock_env: LockEnv, tmp_path: Path) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    result, _ = _watchdog(lock_env, ledger, LOCK_TIME, tmp_path, "--weekly-from", "next tuesday")
    assert result.exit_code == 2


def test_a_missing_ledger_is_an_alert_not_a_crash(lock_env: LockEnv, tmp_path: Path) -> None:
    _lock_and_export(lock_env, tmp_path)
    result, _ = _watchdog(lock_env, tmp_path / "nowhere", LOCK_TIME + timedelta(hours=5), tmp_path)
    assert result.exit_code == 1
    assert "ALERT ledger_unreadable ledger:" in result.output


def test_an_unreadable_sources_file_is_an_input_alert(lock_env: LockEnv, tmp_path: Path) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    result, _ = _watchdog(
        lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path, "--sources", "none.toml"
    )
    assert result.exit_code == 1
    assert "ALERT input_unreadable sources:" in result.output


def test_a_proof_status_file_feeds_the_proof_rules(lock_env: LockEnv, tmp_path: Path) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    at = LOCK_TIME + timedelta(hours=5)
    status = tmp_path / "proof-status.json"
    stamp = int((at - timedelta(hours=49)).timestamp())
    status.write_text(json.dumps({"proofs": {"3": {"exit": 2, "committed_at": stamp}}}))
    result, _ = _watchdog(lock_env, ledger, at, tmp_path, "--proof-status", str(status))
    assert result.exit_code == 1
    assert "ALERT proof_pending_overdue seq 3:" in result.output
    status.write_text("not json")
    result, _ = _watchdog(lock_env, ledger, at, tmp_path, "--proof-status", str(status))
    assert "ALERT input_unreadable proof_status:" in result.output


def test_without_proof_status_the_proofs_are_a_note_not_a_silent_green(
    lock_env: LockEnv, tmp_path: Path
) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    result, _ = _watchdog(lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path)
    assert "NOTE not_evaluated proofs:" in result.output


# --- Test 1: weekly -----------------------------------------------------------------------------


def test_a_healthy_input_has_no_alert() -> None:
    ev = evaluate(make_input())
    assert ev.ok, ev.alerts
    assert_clean_text(ev)


def test_weekly_missing_for_one_company_names_the_ticker_and_the_date() -> None:
    at = TUESDAY + timedelta(minutes=5)
    ledger = (RULES, prediction(1, "DMART", at), prediction(2, "TITAN", at))
    ev = evaluate(make_input(ledger=ledger))
    assert [(f.code, f.subject) for f in ev.alerts] == [("weekly_missing", "ETERNAL 2026-12-01")]


def test_a_weekly_gap_in_the_window_is_weekly_gap() -> None:
    at = TUESDAY + timedelta(minutes=5)
    ledger = (
        RULES,
        prediction(1, "DMART", at),
        gap(2, "ETERNAL", at),
        prediction(3, "TITAN", at),
    )
    ev = evaluate(make_input(ledger=ledger))
    assert [(f.code, f.subject) for f in ev.alerts] == [("weekly_gap", "ETERNAL 2026-12-01")]


def test_weekly_window_boundaries() -> None:
    def alerts_for(record_at: datetime) -> list[str]:
        ledger = (
            RULES,
            prediction(1, "DMART", record_at),
            prediction(2, "ETERNAL", TUESDAY),
            prediction(3, "TITAN", TUESDAY),
        )
        return codes(evaluate(make_input(ledger=ledger)))

    assert alerts_for(TUESDAY) == []  # the window opens at Tuesday 06:00 inclusive
    assert alerts_for(TUESDAY + WEEKLY_WINDOW) == []  # and closes 36h later, inclusive
    assert alerts_for(TUESDAY - timedelta(seconds=1)) == ["weekly_missing"]
    assert alerts_for(TUESDAY + WEEKLY_WINDOW + timedelta(seconds=1)) == ["weekly_missing"]


def test_weekly_window_is_36h_and_counts_the_late_runs_seen_on_github() -> None:
    assert timedelta(hours=36) == WEEKLY_WINDOW

    def alerts_for(record_at: datetime) -> list[str]:
        ledger = (
            RULES,
            prediction(1, "DMART", record_at),
            prediction(2, "ETERNAL", record_at),
            prediction(3, "TITAN", record_at),
        )
        return codes(evaluate(make_input(ledger=ledger)))

    # 15 Dec 2026: the weekly lock was locked 19h42m43s after Tuesday 06:00 (run 49695071336)
    assert alerts_for(TUESDAY + timedelta(hours=19, minutes=42, seconds=43)) == []
    # the worst delay seen on this repository (watchdog run 49684852377), and well past the old 20h
    assert alerts_for(TUESDAY + timedelta(hours=20, minutes=12)) == []
    assert alerts_for(TUESDAY + timedelta(hours=30)) == []


def test_a_tuesday_is_due_exactly_three_hours_after_0600() -> None:
    ledger = (RULES,)
    inside = TUESDAY + WEEKLY_DUE_AFTER - timedelta(seconds=1)
    due = TUESDAY + WEEKLY_DUE_AFTER
    assert "weekly_missing" not in codes(evaluate(make_input(ledger=ledger, now=inside)))
    ev = evaluate(make_input(ledger=ledger, now=due))
    assert sorted(f.subject for f in of(ev, "weekly_missing")) == [
        "DMART 2026-12-01",
        "ETERNAL 2026-12-01",
        "TITAN 2026-12-01",
    ]


def test_a_weekly_record_of_another_kind_or_quarter_does_not_count() -> None:
    at = TUESDAY + timedelta(minutes=5)
    ledger = (
        RULES,
        prediction(1, "DMART", at, kind="final"),
        prediction(2, "ETERNAL", at, quarter="Q2FY27"),
        prediction(3, "TITAN", at, kind="dispatch"),
    )
    ev = evaluate(make_input(ledger=ledger))
    assert sorted(f.subject for f in of(ev, "weekly_missing")) == [
        "DMART 2026-12-01",
        "ETERNAL 2026-12-01",
        "TITAN 2026-12-01",
    ]


def test_after_a_companys_reveal_it_is_no_longer_expected_weekly() -> None:
    reveals = {**REVEALS, "DMART": TUESDAY}  # the reveal bound is not after the Tuesday lock
    at = TUESDAY + timedelta(minutes=5)
    ledger = (RULES, prediction(1, "ETERNAL", at), prediction(2, "TITAN", at))
    ev = evaluate(make_input(ledger=ledger, reveals=reveals))
    assert of(ev, "weekly_missing") == []
    just_before = {**REVEALS, "DMART": TUESDAY + timedelta(seconds=1)}
    ev = evaluate(make_input(ledger=ledger, reveals=just_before))
    assert [f.subject for f in of(ev, "weekly_missing")] == ["DMART 2026-12-01"]


def test_several_tuesdays_each_need_their_own_record() -> None:
    now = NOW + timedelta(days=7)
    ledger = healthy_ledger()  # only the first Tuesday has records
    ev = evaluate(make_input(ledger=ledger, now=now))
    assert sorted(f.subject for f in of(ev, "weekly_missing")) == [
        "DMART 2026-12-08",
        "ETERNAL 2026-12-08",
        "TITAN 2026-12-08",
    ]


def test_a_weekly_from_that_is_not_a_tuesday_starts_at_the_next_tuesday() -> None:
    ev = evaluate(make_input(ledger=(RULES,), weekly_from=date(2026, 11, 30)))  # a Monday
    assert {f.subject.split()[1] for f in of(ev, "weekly_missing")} == {"2026-12-01"}
    ev = evaluate(make_input(ledger=(RULES,), weekly_from=date(2026, 12, 2)))  # after Tuesday
    assert of(ev, "weekly_missing") == []


# --- Test 2: the switch ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "false", "", "True", " true", "TRUE", "1"])
def test_a_switch_that_is_not_exactly_true_while_a_tuesday_is_due_is_one_alert(
    value: str | None,
) -> None:
    ev = evaluate(make_input(locks_enabled=value))
    alerts = of(ev, "locks_switch_off")
    assert len(alerts) == 1
    assert "weekly 2026-12-01" in alerts[0].message


def test_the_switch_alert_names_a_due_final_window_too() -> None:
    now = REVEALS["DMART"] - FINAL_ALERT_BEFORE
    ev = evaluate(make_input(locks_enabled="false", now=now, weekly_from=None))
    (alert,) = of(ev, "locks_switch_off")
    assert "final DMART" in alert.message
    ev = evaluate(
        make_input(locks_enabled="false", now=now - timedelta(seconds=1), weekly_from=None)
    )
    assert of(ev, "locks_switch_off") == []


def test_a_switch_that_is_off_with_nothing_due_is_not_an_alert() -> None:
    ev = evaluate(make_input(locks_enabled="false", now=TUESDAY, weekly_from=WEEKLY_FROM))
    assert of(ev, "locks_switch_off") == []


def test_with_the_switch_on_and_weekly_from_unset_an_alert_is_raised() -> None:
    ev = evaluate(make_input(locks_enabled="true", weekly_from=None))
    assert [f.code for f in of(ev, "weekly_from_unset")] == ["weekly_from_unset"]
    ev = evaluate(make_input(locks_enabled="false", weekly_from=None))
    assert of(ev, "weekly_from_unset") == []


# --- Test 3: final locks --------------------------------------------------------------------------


def _final_input(hours_before: float, ledger=None, **over: Any) -> WatchdogInput:
    now = REVEALS["DMART"] - timedelta(hours=hours_before)
    return make_input(ledger=ledger or (RULES,), now=now, weekly_from=None, **over)


def test_a_final_lock_is_not_yet_expected_113_hours_before_the_reveal() -> None:
    ev = evaluate(_final_input(113))
    assert [c for c in codes(ev) if c.startswith("final")] == []


def test_final_missing_from_112_hours_with_the_hours_left_to_the_deadline() -> None:
    ev = evaluate(_final_input(111))
    (alert,) = of(ev, "final_missing")
    assert alert.subject == "DMART"
    assert "63 hours remain" in alert.message
    assert of(ev, "final_missing_overdue") == []


def test_final_window_boundaries() -> None:
    reveal = REVEALS["DMART"]

    def final_codes(now: datetime) -> list[str]:
        ev = evaluate(make_input(ledger=(RULES,), now=now, weekly_from=None, locks_enabled="true"))
        return [f.code for f in ev.alerts if f.subject == "DMART" and f.code.startswith("final")]

    assert final_codes(reveal - FINAL_ALERT_BEFORE - timedelta(seconds=1)) == []
    assert final_codes(reveal - FINAL_ALERT_BEFORE) == ["final_missing"]
    assert final_codes(reveal - FINAL_DEADLINE_BEFORE - timedelta(seconds=1)) == ["final_missing"]
    assert final_codes(reveal - FINAL_DEADLINE_BEFORE) == ["final_missing_overdue"]
    assert final_codes(reveal + FINAL_ALERT_AFTER) == ["final_missing_overdue"]
    assert final_codes(reveal + FINAL_ALERT_AFTER + timedelta(seconds=1)) == []


def test_a_final_prediction_for_the_ticker_makes_it_clean() -> None:
    final = prediction(1, "DMART", REVEALS["DMART"] - timedelta(hours=60), kind="final")
    ev = evaluate(_final_input(40, ledger=(RULES, final)))
    assert [f for f in ev.alerts if f.subject == "DMART" and f.code.startswith("final")] == []


def test_a_weekly_lock_or_a_final_gap_does_not_count_as_final() -> None:
    weekly = prediction(1, "DMART", REVEALS["DMART"] - timedelta(hours=60), kind="weekly")
    final_gap = gap(2, "DMART", REVEALS["DMART"] - timedelta(hours=59), kind="final")
    ev = evaluate(_final_input(40, ledger=(RULES, weekly, final_gap)))
    assert [f.code for f in ev.alerts if f.subject == "DMART" and f.code.startswith("final")] == [
        "final_missing_overdue"
    ]


# --- Test 4: collectors ---------------------------------------------------------------------------


def _failed(code: str, hours: int = 1, previous: RunInfo | None = None) -> RunInfo:
    return RunInfo("failed", code, NOW - timedelta(hours=hours), previous)


def test_one_failed_day_is_a_note_not_an_alert() -> None:
    runs = dict(make_input().runs)
    runs[("apple_lookup", "111")] = _failed("http_503")
    ev = evaluate(make_input(runs=runs))
    assert ev.ok
    assert of(ev, "collector_failed") == []
    (note,) = [n for n in ev.notes if n.code == "collector_failed_once"]
    assert note.subject == "apple_lookup 111"
    assert "http_503" in note.message
    assert "collector_failed_once" in render_report(ev)


def test_a_failure_after_a_good_day_is_still_only_a_note() -> None:
    good = RunInfo("ok", None, NOW - timedelta(hours=25))
    runs = dict(make_input().runs)
    runs[("apple_rss", "*")] = _failed("timeout", previous=good)
    assert evaluate(make_input(runs=runs)).ok


def test_two_failed_days_in_a_row_is_collector_failed_with_both_codes() -> None:
    runs = dict(make_input().runs)
    prior = RunInfo("failed", "timeout", NOW - timedelta(hours=25))
    runs[("apple_lookup", "111")] = _failed("http_503", previous=prior)
    ev = evaluate(make_input(runs=runs))
    (alert,) = of(ev, "collector_failed")
    assert alert.subject == "apple_lookup 111"
    assert "timeout" in alert.message and "http_503" in alert.message
    assert not ev.ok


def test_an_unavailable_previous_day_does_not_make_a_streak() -> None:
    runs = dict(make_input().runs)
    prior = RunInfo("unavailable", "no_public_feed", NOW - timedelta(hours=25))
    runs[("apple_rss", "*")] = _failed("timeout", previous=prior)
    assert evaluate(make_input(runs=runs)).ok


def test_a_lock_problem_alerts_immediately_even_beside_a_single_collector_failure() -> None:
    runs = dict(make_input().runs)
    runs[("apple_rss", "*")] = _failed("timeout")
    ev = evaluate(make_input(runs=runs, verifier_exit=1))
    assert "ledger_verifier_failed" in codes(ev)
    assert not ev.ok


def test_stale_and_missing_collectors_still_alert_on_first_occurrence() -> None:
    runs = dict(make_input().runs)
    runs[("apple_rss", "*")] = RunInfo("ok", None, NOW - COLLECTOR_FRESHNESS - timedelta(hours=1))
    del runs[("apple_lookup", "111")]
    assert sorted(codes(evaluate(make_input(runs=runs)))) == [
        "collector_missing",
        "collector_stale",
    ]


def test_the_database_reader_counts_days_not_attempts() -> None:
    from types import SimpleNamespace as NS

    from nowcaster.cli import _newest_runs_with_previous_day

    def row(run_id: int, status: str, when: datetime) -> Any:
        return NS(
            run_id=run_id,
            source="apple_rss",
            subject="*",
            status=status,
            error=status,
            finished_at=when,
        )

    day = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)
    rows = [  # newest first
        row(5, "failed", day + timedelta(hours=3)),  # same-day rerun, latest of the day
        row(4, "failed", day),  # same day: collapses, does not make a streak
        row(3, "ok", day - timedelta(days=1)),
    ]
    run = _newest_runs_with_previous_day(rows)[("apple_rss", "*")]
    assert run.status == "failed"
    assert run.previous is not None and run.previous.status == "ok"
    streak = _newest_runs_with_previous_day([*rows[:2]])[("apple_rss", "*")]
    assert streak.previous is None


def test_collector_freshness_boundary_is_36_hours() -> None:
    def with_age(age: timedelta) -> list[str]:
        runs = dict(make_input().runs)
        runs[("apple_rss", "*")] = RunInfo("ok", None, NOW - age)
        return codes(evaluate(make_input(runs=runs)))

    assert with_age(COLLECTOR_FRESHNESS) == []
    assert with_age(COLLECTOR_FRESHNESS + timedelta(seconds=1)) == ["collector_stale"]


def test_a_missing_run_is_collector_missing_and_unavailable_careers_are_healthy() -> None:
    runs = dict(make_input().runs)
    del runs[("apple_lookup", "111")]
    ev = evaluate(make_input(runs=runs))
    assert [(f.code, f.subject) for f in ev.alerts] == [("collector_missing", "apple_lookup 111")]
    assert ("careers", "DMART") in make_input().runs
    assert evaluate(make_input()).ok


def test_the_three_collector_states_are_separate_codes() -> None:
    runs = {
        ("apple_rss", "*"): RunInfo(
            "failed",
            "internal_error",
            NOW - timedelta(hours=1),
            RunInfo("failed", "internal_error", NOW - timedelta(hours=25)),
        ),
        ("careers", "DMART"): RunInfo("unavailable", "no_public_feed", NOW - timedelta(hours=40)),
    }
    ev = evaluate(make_input(runs=runs))
    assert sorted(codes(ev)) == ["collector_failed", "collector_missing", "collector_stale"]


# --- Head comparison (tracer rule, pure) ----------------------------------------------------------


def test_head_lag_boundary_is_three_hours() -> None:
    ledger = healthy_ledger()
    ahead = HeadInfo(4, "e" * 64, NOW - HEAD_LAG)
    assert of(evaluate(make_input(ledger=ledger, db_head=ahead)), "git_behind_db") == []
    older = HeadInfo(4, "e" * 64, NOW - HEAD_LAG - timedelta(seconds=1))
    assert len(of(evaluate(make_input(ledger=ledger, db_head=older)), "git_behind_db")) == 1


def test_db_behind_git_and_a_hash_mismatch_are_their_own_alerts() -> None:
    ledger = healthy_ledger()
    behind = HeadInfo(2, ledger[2].hash, TUESDAY)
    assert codes(evaluate(make_input(ledger=ledger, db_head=behind))) == ["db_behind_git"]
    empty = None
    assert codes(evaluate(make_input(ledger=ledger, db_head=empty))) == ["db_behind_git"]
    mismatch = HeadInfo(3, "f" * 64, TUESDAY)
    assert codes(evaluate(make_input(ledger=ledger, db_head=mismatch))) == ["head_hash_mismatch"]


# --- Test 5: proofs -------------------------------------------------------------------------------


def _head_age_input(age: timedelta, **over: Any) -> WatchdogInput:
    head = rec(1, record_kind="prediction", ticker="DMART", fiscal_quarter=QUARTER,
               lock_kind="dispatch", locked_at=ts(NOW - age))  # fmt: skip
    return make_input(
        ledger=(RULES, head),
        db_head=HeadInfo(1, head.hash, NOW - age),
        weekly_from=None,
        locks_enabled="false",
        **over,
    )


def test_a_head_without_a_proof_after_24_hours_is_proof_missing() -> None:
    ev = evaluate(_head_age_input(timedelta(hours=25), proofs={}))
    assert [(f.code, f.subject) for f in ev.alerts] == [("proof_missing", "seq 1")]
    assert of(evaluate(_head_age_input(PROOF_MISSING_AFTER, proofs={})), "proof_missing") == []
    just_over = PROOF_MISSING_AFTER + timedelta(seconds=1)
    assert len(of(evaluate(_head_age_input(just_over, proofs={})), "proof_missing")) == 1


def test_a_pending_proof_is_an_alert_only_after_48_hours() -> None:
    def pending(age: timedelta) -> Evaluation:
        proofs = {1: ProofInfo(2, NOW - age)}
        return evaluate(_head_age_input(timedelta(hours=1), proofs=proofs))

    over = pending(timedelta(hours=49))
    assert [f.code for f in of(over, "proof_pending_overdue")] == ["proof_pending_overdue"]
    young = pending(timedelta(hours=47))
    assert young.ok and codes(young, notes=True) == ["proof_pending"]
    assert pending(PROOF_PENDING_AFTER).ok
    assert not pending(PROOF_PENDING_AFTER + timedelta(seconds=1)).ok


def test_an_explorer_failure_is_proof_check_failed() -> None:
    proofs = {1: ProofInfo(1, NOW), 0: ProofInfo(0, NOW)}
    ev = evaluate(_head_age_input(timedelta(hours=1), proofs=proofs))
    assert [(f.code, f.subject) for f in ev.alerts] == [("proof_check_failed", "seq 1")]


def test_a_proof_that_was_not_checked_is_a_note_and_a_pending_one_without_a_commit_alerts() -> None:
    proofs = {1: ProofInfo(None, None)}
    ev = evaluate(_head_age_input(timedelta(hours=1), proofs=proofs))
    assert ev.ok and codes(ev, notes=True) == ["proof_not_checked"]
    ev = evaluate(_head_age_input(timedelta(hours=1), proofs={1: ProofInfo(2, None)}))
    assert codes(ev) == ["proof_commit_unknown"]


# --- Test 6: workflows, verifier, injected failure -----------------------------------------------


def test_a_workflow_that_is_not_active_names_the_file_and_the_state() -> None:
    states = {**active_states(), "collect.yml": "disabled_inactivity"}
    ev = evaluate(make_input(workflow_states=states))
    (alert,) = of(ev, "workflow_not_active")
    assert alert.subject == "collect.yml"
    assert "disabled_inactivity" in alert.message


def test_a_disabled_site_workflow_is_reported_like_any_other_workflow() -> None:
    # The rule covers site.yml whenever its state is supplied; watchdog.yml's state filter feeds it
    # (B-06, closed; tests/scripts/test_watchdog_lock_callers.py pins the wiring).
    states = {**active_states(), "site.yml": "disabled_manually"}
    ev = evaluate(make_input(workflow_states=states))
    (alert,) = of(ev, "workflow_not_active")
    assert alert.subject == "site.yml"
    assert not of(ev, "lock_caller_disabled")


def test_a_disabled_production_caller_yields_exactly_one_finding() -> None:
    states = {**active_states(), "final-lock-a.yml": "disabled_manually"}
    ev = evaluate(make_input(workflow_states=states))
    assert codes(ev) == ["lock_caller_disabled"]


def test_the_verifier_exit_code_and_its_absence() -> None:
    assert codes(evaluate(make_input(verifier_exit=1))) == ["ledger_verifier_failed"]
    assert codes(evaluate(make_input(verifier_exit=None))) == ["verifier_not_run"]
    assert evaluate(make_input(verifier_exit=0)).ok


def test_an_injected_failure_is_an_alert() -> None:
    ev = evaluate(make_input(inject_failure=True))
    assert [f.code for f in ev.alerts] == ["injected_failure"]


def test_an_unreadable_input_is_an_alert() -> None:
    ev = evaluate(make_input(unreadable_inputs=("proof_status",)))
    assert [(f.code, f.subject) for f in ev.alerts] == [("input_unreadable", "proof_status")]


# --- Test 7: partial inputs -----------------------------------------------------------------------


def test_with_the_database_unreachable_the_db_checks_are_notes_and_ledger_checks_still_run() -> (
    None
):
    at = TUESDAY + timedelta(minutes=5)
    ledger = (RULES, prediction(1, "DMART", at))  # ETERNAL and TITAN weekly records are missing
    ev = evaluate(make_input(ledger=ledger, db_error="OperationalError", db_head=None, runs={}))
    assert "db_unreachable" in codes(ev)
    assert sorted(f.subject for f in of(ev, "weekly_missing")) == [
        "ETERNAL 2026-12-01",
        "TITAN 2026-12-01",
    ]
    assert [f.subject for f in ev.notes if f.code == "not_evaluated"] == [
        "database head",
        "collectors",
    ]
    assert not [c for c in codes(ev) if c.startswith("collector")]
    assert "OperationalError" in of(ev, "db_unreachable")[0].message


def test_an_unreadable_ledger_skips_the_ledger_checks_loudly() -> None:
    ev = evaluate(make_input(ledger=None, db_head=None))
    assert "ledger_unreadable" in codes(ev)
    assert [f.subject for f in ev.notes] == ["database head"]


# --- Test 8: report and fingerprint --------------------------------------------------------------


def test_the_report_is_deterministic_and_lists_alerts_then_notes() -> None:
    ev = evaluate(make_input(proofs=None, verifier_exit=1))
    text = render_report(ev)
    assert text == render_report(evaluate(make_input(proofs=None, verifier_exit=1)))
    assert text.index("## Alerts") < text.index("ledger_verifier_failed") < text.index("## Notes")
    assert text.index("## Notes") < text.index("not_evaluated proofs")
    assert f"findings fingerprint: {ev.fingerprint}" in text
    assert_clean_text(ev)


def test_the_fingerprint_uses_codes_and_subjects_only() -> None:
    base = [Finding("a_code", "S1", "one hour"), Finding("b_code", "S2", "x")]
    changed_message = [Finding("a_code", "S1", "nine hours"), Finding("b_code", "S2", "y")]
    assert fingerprint(base) == fingerprint(changed_message)
    assert fingerprint(base) == fingerprint(list(reversed(base)))
    assert fingerprint(base) != fingerprint(base[:1])
    assert fingerprint(base) != fingerprint([*base, Finding("c_code", "S3", "z")])
    assert fingerprint(base) != fingerprint([Finding("a_code", "S9", "one hour"), base[1]])


def test_a_persisting_problem_keeps_its_fingerprint_while_its_hour_count_changes() -> None:
    def at(now: datetime) -> Evaluation:
        return evaluate(
            make_input(ledger=(RULES,), now=now, weekly_from=None, locks_enabled="true")
        )

    first = REVEALS["DMART"] - timedelta(hours=60)
    day_one, later = at(first), at(first + timedelta(hours=5))
    # TITAN's reveal is a day later, so at this instant it is inside its own 112h window too
    assert sorted((f.code, f.subject) for f in day_one.alerts if f.code.startswith("final")) == [
        ("final_missing", "DMART"),
        ("final_missing", "TITAN"),
    ]
    assert sorted({f.code for f in day_one.alerts}) == ["final_missing", "weekly_from_unset"]
    assert [f.message for f in later.alerts] != [f.message for f in day_one.alerts]
    assert day_one.fingerprint == later.fingerprint
    overdue = at(first + timedelta(hours=13))  # past the 48 hour deadline: a stronger code
    assert overdue.fingerprint != day_one.fingerprint


# --- Test 9: the contract with the collectors ----------------------------------------------------


def test_a_mocked_healthy_run_writes_exactly_the_pairs_expected_runs_returns(
    migrated_db: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(play, "parse_dom", fake_parse_dom)
    plan = make_plan()
    with respx.mock(assert_all_called=True) as router:
        mock_apple(router)
        mock_play(router)
        results = run(migrated_db, only=["apple", "play", "careers"], plan=plan)
    written = [(r.source, r.subject) for r in results]
    assert len(written) == len(set(written)) == 16
    assert set(written) == set(expected_runs(plan))
    assert len(expected_runs(plan)) == 16
    assert all(r.status in ("ok", "unavailable") for r in results)


def test_expected_runs_without_apple_apps_has_no_apple_pairs() -> None:
    from calledit_data.collectors.forward import ForwardPlan

    plan = ForwardPlan(sources=make_plan().sources, apple_apps=())
    sources = {source for source, _ in expected_runs(plan)}
    assert sources == {"play_details", "careers"}


# --- Test 10: lock callers (D-19 guardrail 3) ----------------------------------------------------

NOT_LIVE_VARIANTS = {
    "rehearsal": caller_text(mode="      mode: rehearsal"),
    "expression": caller_text(mode="      mode: ${{ inputs.mode }}"),
    "quoted": caller_text(mode='      mode: "live"'),
    "single_quoted": caller_text(mode="      mode: 'live'"),
    "trailing_comment": caller_text(mode="      mode: live # fixed"),
    "uppercase": caller_text(mode="      mode: LIVE"),
    "missing": caller_text(mode=None),
    "twice": caller_text(mode="      mode: live\n      mode: live"),
    "comment_only": caller_text(mode="      # mode: live"),
    "plan_job_only": caller_text(mode=None, plan_extra="    with:\n      mode: live"),
    "env_block_only": caller_text(mode=None, lock_extra="    env:\n      mode: live"),
    "other_workflow": HEALTHY_CALLER.replace("workflows/lock.yml", "workflows/other.yml"),
    "empty": "",
    "no_jobs": "name: x\non: push\n",
    "flow_style_with": HEALTHY_CALLER.replace("    with:\n", "    with: {mode: live}\n#"),
}


def test_lock_caller_healthy_gives_no_finding() -> None:
    assert check_lock_callers(healthy_callers(), active_states()) == ()
    assert caller_mode(HEALTHY_CALLER) == "live"


@pytest.mark.parametrize("variant", sorted(NOT_LIVE_VARIANTS))
def test_lock_caller_not_literally_live_is_one_finding(variant: str) -> None:
    callers = {**healthy_callers(), "final-lock-b.yml": NOT_LIVE_VARIANTS[variant]}
    findings = check_lock_callers(callers, active_states())
    assert [(f.code, f.subject) for f in findings] == [("lock_caller_not_live", "final-lock-b.yml")]
    ev = evaluate(make_input(lock_callers=callers))
    assert [f.code for f in ev.alerts] == ["lock_caller_not_live"]


@pytest.mark.parametrize("text", [None])
def test_lock_caller_missing_or_none_is_one_finding_for_that_file_only(text: None) -> None:
    callers = {"final-lock-a.yml": text, "final-lock-b.yml": HEALTHY_CALLER}
    findings = check_lock_callers(callers, active_states())
    assert [(f.code, f.subject) for f in findings] == [("lock_caller_missing", "final-lock-a.yml")]
    absent = {"final-lock-b.yml": HEALTHY_CALLER}
    findings = check_lock_callers(absent, active_states())
    assert [(f.code, f.subject) for f in findings] == [("lock_caller_missing", "final-lock-a.yml")]
    # a missing file is not also reported as disabled or not live, even if its state is odd
    states = {**active_states(), "final-lock-a.yml": "disabled_manually"}
    assert [f.code for f in check_lock_callers(absent, states)] == ["lock_caller_missing"]


@pytest.mark.parametrize("state", ["disabled_manually", "disabled_inactivity", "deleted", ""])
def test_lock_caller_with_a_state_other_than_active_is_disabled(state: str) -> None:
    states = {**active_states(), "final-lock-a.yml": state}
    (finding,) = check_lock_callers(healthy_callers(), states)
    assert (finding.code, finding.subject) == ("lock_caller_disabled", "final-lock-a.yml")
    assert state in finding.message or state == ""


def test_lock_caller_absent_from_the_supplied_states_counts_as_not_active() -> None:
    states = {k: v for k, v in active_states().items() if k != "final-lock-b.yml"}
    (finding,) = check_lock_callers(healthy_callers(), states)
    assert (finding.code, finding.subject) == ("lock_caller_disabled", "final-lock-b.yml")
    assert "unlisted" in finding.message


def test_lock_caller_both_disabled_and_not_live_gives_two_findings() -> None:
    callers = {**healthy_callers(), "final-lock-a.yml": caller_text(mode="      mode: rehearsal")}
    states = {**active_states(), "final-lock-a.yml": "disabled_manually"}
    findings = check_lock_callers(callers, states)
    assert [(f.code, f.subject) for f in findings] == [
        ("lock_caller_disabled", "final-lock-a.yml"),
        ("lock_caller_not_live", "final-lock-a.yml"),
    ]


@pytest.mark.parametrize("switch", [None, "", "true", "false", "TRUE"])
@pytest.mark.parametrize(
    "now", [NOW, datetime(2020, 1, 1, tzinfo=UTC), datetime(2030, 1, 1, tzinfo=UTC)]
)
def test_lock_caller_findings_do_not_depend_on_the_switch_the_mode_or_the_clock(
    switch: str | None, now: datetime
) -> None:
    callers = {**healthy_callers(), "final-lock-a.yml": caller_text(mode="      mode: rehearsal")}
    ev = evaluate(make_input(lock_callers=callers, locks_enabled=switch, now=now, weekly_from=None))
    assert [(f.code, f.subject) for f in of(ev, "lock_caller_not_live")] == [
        ("lock_caller_not_live", "final-lock-a.yml")
    ]
    healthy = evaluate(make_input(locks_enabled=switch, now=now, weekly_from=None))
    assert not [f for f in healthy.alerts if f.code.startswith("lock_caller")]


def test_lock_caller_states_none_adds_exactly_one_note_and_still_checks_the_files() -> None:
    callers = {**healthy_callers(), "final-lock-b.yml": caller_text(mode="      mode: rehearsal")}
    ev = evaluate(make_input(lock_callers=callers, workflow_states=None))
    assert [f.code for f in ev.alerts] == ["lock_caller_not_live"]
    assert [f.message for f in ev.notes if "caller states were not evaluated" in f.message] == [
        "caller states were not evaluated and scheduled workflows were not checked"
    ]
    assert len(ev.notes) == 1


def test_lock_caller_fingerprint_changes_when_a_caller_stops_being_live_and_is_stable_daily() -> (
    None
):
    healthy = evaluate(make_input())
    broken = {**healthy_callers(), "final-lock-a.yml": caller_text(mode="      mode: rehearsal")}
    day_one = evaluate(make_input(lock_callers=broken))
    day_two = evaluate(make_input(lock_callers=broken, now=NOW + timedelta(days=1)))
    assert healthy.fingerprint != day_one.fingerprint
    assert day_one.fingerprint == day_two.fingerprint


def test_lock_caller_messages_carry_the_file_name_only() -> None:
    callers = {
        "final-lock-a.yml": None,
        "final-lock-b.yml": caller_text(mode="      mode: rehearsal"),
    }
    states = {"final-lock-b.yml": "disabled_manually"}
    ev = evaluate(make_input(lock_callers=callers, workflow_states=states))
    assert sorted(codes(ev)) == [
        "lock_caller_disabled",
        "lock_caller_missing",
        "lock_caller_not_live",
    ]
    assert_clean_text(ev)


def test_lock_caller_mode_reads_a_job_header_comment_and_blank_lines() -> None:
    text = HEALTHY_CALLER.replace("  lock:\n", "  lock:   # the official lock\n\n")
    assert caller_mode(text) == "live"
    assert caller_mode(HEALTHY_CALLER.replace("\n", "\r\n")) == "live"


def test_lock_caller_cli_reads_the_directory_and_alerts_on_a_non_live_caller(
    lock_env: LockEnv, tmp_path: Path
) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    directory = _callers_dir(tmp_path)
    (directory / "final-lock-b.yml").write_text(caller_text(mode="      mode: rehearsal"))
    (directory / "final-lock-a.yml").unlink()
    result, _ = _watchdog(
        lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path, workflows=directory
    )
    assert result.exit_code == 1
    assert "ALERT lock_caller_missing final-lock-a.yml:" in result.output
    assert "ALERT lock_caller_not_live final-lock-b.yml:" in result.output
    assert "ALERT lock_caller_disabled final-lock-a.yml" not in result.output


def test_lock_caller_cli_with_an_unlistable_directory_alerts_both_callers_as_missing(
    lock_env: LockEnv, tmp_path: Path
) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    result, _ = _watchdog(
        lock_env, ledger, LOCK_TIME + timedelta(hours=5), tmp_path, workflows=tmp_path / "nope"
    )
    assert result.exit_code == 1
    assert result.output.count("ALERT lock_caller_missing") == 2


# --- Test 11: rehearsal callers (D-19 deletion backstop) -----------------------------------------

LOCK_CALL = (
    "jobs:\n  go:\n    uses: ./.github/workflows/lock.yml\n    with:\n      mode: rehearsal\n"
)


def test_rehearsal_caller_healthy_listing_with_the_switch_on_gives_no_finding() -> None:
    assert check_rehearsal_callers(healthy_listing(), "true") == ()
    assert evaluate(make_input()).ok


@pytest.mark.parametrize(
    "name",
    [
        "rehearsal-dispatch-caller.yml",
        "rehearsal-sched-caller.yml",
        "final-lock-rehearsal.yml",
        "Scratch-Lock.YAML",
    ],
)
def test_rehearsal_caller_by_file_name_gives_exactly_one_finding_naming_that_file(
    name: str,
) -> None:
    files = {**healthy_listing(), name: LOCK_CALL}
    findings = check_rehearsal_callers(files, "true")
    assert [(f.code, f.subject) for f in findings] == [("rehearsal_caller_present", name)]
    assert name in findings[0].message


def test_rehearsal_caller_two_files_give_two_findings_in_file_name_order() -> None:
    files = {
        **healthy_listing(),
        "rehearsal-sched-caller.yml": LOCK_CALL,
        "rehearsal-dispatch-caller.yml": None,
    }
    findings = check_rehearsal_callers(files, "true")
    assert [f.subject for f in findings] == [
        "rehearsal-dispatch-caller.yml",
        "rehearsal-sched-caller.yml",
    ]


def test_rehearsal_caller_by_content_a_differently_named_caller_of_lock_yml() -> None:
    files = {**healthy_listing(), "extra-caller.yml": LOCK_CALL}
    findings = check_rehearsal_callers(files, "true")
    assert [(f.code, f.subject) for f in findings] == [
        ("rehearsal_caller_present", "extra-caller.yml")
    ]
    in_a_list = {
        **healthy_listing(),
        "x.yml": "jobs:\n  go:\n    steps:\n      - uses: ./.github/workflows/lock.yml\n",
    }
    assert [f.subject for f in check_rehearsal_callers(in_a_list, "true")] == ["x.yml"]


def test_rehearsal_caller_a_call_only_inside_a_comment_is_not_a_caller() -> None:
    commented = "# uses: ./.github/workflows/lock.yml\njobs:\n  a:\n    runs-on: x\n  # uses: ./.github/workflows/lock.yml\n"
    files = {**healthy_listing(), "extra-caller.yml": commented}
    assert check_rehearsal_callers(files, "true") == ()


def test_rehearsal_caller_never_flags_the_production_callers_or_lock_yml_itself() -> None:
    files = {**healthy_listing(), "lock.yml": "name: lock\non:\n  workflow_call:\n"}
    assert check_rehearsal_callers(files, "true") == ()
    # a production caller is excluded by name even though it calls lock.yml
    assert "final-lock-a.yml" in files and caller_mode(files["final-lock-a.yml"] or "") == "live"


@pytest.mark.parametrize("switch", ["false", None, "", "no", "1", "0", "off"])
def test_rehearsal_caller_is_silent_while_the_switch_is_false_or_unset(switch: str | None) -> None:
    files = {**healthy_listing(), "rehearsal-dispatch-caller.yml": LOCK_CALL}
    assert check_rehearsal_callers(files, switch) == ()
    ev = evaluate(make_input(workflow_files=files, locks_enabled=switch, weekly_from=None))
    assert of(ev, "rehearsal_caller_present") == []


@pytest.mark.parametrize("switch", ["true", "True", " TRUE ", "tRuE\n", "TRUE"])
def test_rehearsal_caller_alerts_with_the_switch_true_in_any_casing(switch: str) -> None:
    files = {**healthy_listing(), "rehearsal-dispatch-caller.yml": LOCK_CALL}
    (finding,) = check_rehearsal_callers(files, switch)
    assert finding.subject == "rehearsal-dispatch-caller.yml"


@pytest.mark.parametrize(
    "now", [NOW, datetime(2019, 1, 1, tzinfo=UTC), datetime(2035, 6, 1, tzinfo=UTC)]
)
def test_rehearsal_caller_does_not_depend_on_the_clock(now: datetime) -> None:
    files = {**healthy_listing(), "scratch-a.yml": LOCK_CALL}
    ev = evaluate(make_input(workflow_files=files, now=now, weekly_from=None))
    assert [f.subject for f in of(ev, "rehearsal_caller_present")] == ["scratch-a.yml"]


def test_rehearsal_caller_unlisted_directory_is_one_note_when_the_switch_is_true() -> None:
    ev = evaluate(make_input(workflow_files=None, lock_callers={}))
    assert of(ev, "rehearsal_caller_present") == []
    assert [f.message for f in ev.notes if "workflow files were not evaluated" in f.message] == [
        "workflow files were not evaluated"
    ]
    quiet = evaluate(make_input(workflow_files=None, lock_callers={}, locks_enabled="false"))
    assert not [f for f in quiet.notes if "workflow files" in f.message]
    assert check_rehearsal_callers(None, "true") == ()


def test_rehearsal_caller_unreadable_file_with_a_scratch_name_still_alerts_by_name() -> None:
    files = {**healthy_listing(), "scratch-lock.yml": None}
    assert [f.subject for f in check_rehearsal_callers(files, "true")] == ["scratch-lock.yml"]


def test_rehearsal_caller_fingerprint_changes_when_a_scratch_file_appears_and_is_stable_daily() -> (
    None
):
    healthy = evaluate(make_input())
    files = {**healthy_listing(), "rehearsal-dispatch-caller.yml": LOCK_CALL}
    day_one = evaluate(make_input(workflow_files=files))
    day_two = evaluate(make_input(workflow_files=files, now=NOW + timedelta(days=1)))
    assert healthy.fingerprint != day_one.fingerprint
    assert day_one.fingerprint == day_two.fingerprint


def test_rehearsal_caller_messages_carry_the_file_name_only() -> None:
    files = {**healthy_listing(), "rehearsal-dispatch-caller.yml": LOCK_CALL + "# http://x @y /z\n"}
    ev = evaluate(make_input(workflow_files=files))
    assert [f.code for f in ev.alerts] == ["rehearsal_caller_present"]
    assert_clean_text(ev)


def test_rehearsal_caller_does_not_double_report_through_the_generic_workflow_rule() -> None:
    files = {**healthy_listing(), "rehearsal-dispatch-caller.yml": LOCK_CALL}
    states = {**active_states(), "rehearsal-dispatch-caller.yml": "active"}
    ev = evaluate(make_input(workflow_files=files, workflow_states=states))
    assert codes(ev) == ["rehearsal_caller_present"]


def test_rehearsal_caller_cli_alerts_with_the_switch_true_and_is_silent_with_it_false(
    lock_env: LockEnv, tmp_path: Path
) -> None:
    ledger = _lock_and_export(lock_env, tmp_path)
    directory = _callers_dir(tmp_path, {"rehearsal-dispatch-caller.yml": LOCK_CALL})
    at = LOCK_TIME + timedelta(hours=5)
    on, _ = _watchdog(
        lock_env, ledger, at, tmp_path, "--locks-enabled", "true", workflows=directory
    )
    assert on.exit_code == 1
    assert "ALERT rehearsal_caller_present rehearsal-dispatch-caller.yml" in on.output
    off, _ = _watchdog(
        lock_env, ledger, at, tmp_path, "--locks-enabled", "false", workflows=directory
    )
    assert "rehearsal_caller_present" not in off.output
