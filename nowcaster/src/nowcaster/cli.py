"""``nowcast``: the CALLED IT. command line.

Research and educational use only; nothing here is a buy or sell recommendation.
Every failure exits non-zero with a fixed message that never contains the DATABASE_URL.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, cast

import sqlalchemy as sa
import typer
from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.calendar.reveal import (
    RevealCalendar,
    earliest_plausible_reveal,
    reveal_calendar,
)
from calledit_data.calendar.tz import date_start_ist_utc, ist_date, to_ist
from calledit_data.collectors.forward import (
    ForwardPlan,
    RunResult,
    expected_runs,
    run_forward,
    source_names,
)
from calledit_data.collectors.gst import GstFileResult, run_gst
from calledit_data.collectors.sources import SourcesConfig, SourcesError, load_sources
from calledit_data.collectors.trends import TrendsFileResult, load_trends
from calledit_data.db.check import env_file_lines, run_db_check
from calledit_data.db.engine import make_engine
from calledit_data.db.schema import collector_runs, predictions
from calledit_data.db.scratch import ScratchGuardError, drop_scratch_schema
from calledit_data.db.settings import (
    LiveContextError,
    Settings,
    get_settings,
    require_live_write_context,
)
from calledit_data.pit.reader import Mode, PointInTimeReader
from calledit_data.seed.loader import (
    CANONICAL_SEED_PATH,
    SeedCompanyRules,
    SeedError,
    load_seed,
)
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from nowcaster.baseline import (
    MODEL_VERSION,
    REASON_MISSING,
    BaselineRefusal,
    BaselineResult,
    compute_baseline,
    window_for,
)
from nowcaster.clock import now_utc
from nowcaster.exit_codes import EXIT_CODE_HELP, EXIT_ENV, EXIT_PARTIAL
from nowcaster.features import FEATURE_SCHEME, MISSING, build_features
from nowcaster.ledger.canonical import CanonicalError, format_money, format_ratio, format_ts
from nowcaster.ledger.chain import ForkError, RecordError
from nowcaster.ledger.export import ExportError, export_ledger
from nowcaster.ledger.head import HeadError, read_head_line, write_head_bytes
from nowcaster.lock import LockKind, run_lock
from nowcaster.official import LEDGER_FILE, OfficialCall, OfficialError, derive, load_ledger
from nowcaster.rules import RulesError, append_rules_record
from nowcaster.universe import Break, Company, Universe, UniverseError, load_universe
from nowcaster.watchdog import (
    PRODUCTION_LOCK_CALLERS,
    HeadInfo,
    ProofInfo,
    RunInfo,
    WatchdogInput,
    evaluate,
    render_report,
)

app = typer.Typer(
    name="nowcast",
    help="CALLED IT. earnings nowcaster (research and educational use only).",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)
db_app = typer.Typer(help="Database checks.", no_args_is_help=True)
ledger_app = typer.Typer(help="The hash-chained ledger.", no_args_is_help=True)
seed_app = typer.Typer(help="Hand-curated seed data.", no_args_is_help=True)
app.add_typer(db_app, name="db")
app.add_typer(ledger_app, name="ledger")
app.add_typer(seed_app, name="seed")


def _settings_or_exit(*, report_env: bool = False) -> Settings:
    try:
        return get_settings()
    except ValidationError as exc:
        if report_env:
            for line in env_file_lines():
                typer.echo(line)
        for error in exc.errors():
            typer.echo(f"settings error: {error['msg']}", err=True)
        if report_env:
            typer.echo("result: FAIL")
        raise typer.Exit(2) from None


@db_app.command("check")
def db_check(
    connect_only: Annotated[
        bool, typer.Option("--connect-only", help="Only test the connection.")
    ] = False,
) -> None:
    """Report backend, .env presence, schema, connectivity and ledger triggers."""
    settings = _settings_or_exit(report_env=True)
    report = run_db_check(settings, connect_only=connect_only)
    for line in report.lines:
        typer.echo(line)
    if not report.ok:
        raise typer.Exit(1)


@db_app.command("drop-scratch")
def db_drop_scratch(
    schema: Annotated[
        str, typer.Option("--schema", help="calledit_rehearsal or calledit_test_<hex> only.")
    ],
) -> None:
    """Drop a rehearsal/test schema (never the live one, never in a live environment)."""
    settings = _settings_or_exit()
    if settings.calledit_env == "live":
        typer.echo("db drop-scratch: refused: not available when CALLEDIT_ENV=live", err=True)
        raise typer.Exit(1)
    engine = None
    try:
        engine = make_engine(settings)
        drop_scratch_schema(engine, schema)
    except ScratchGuardError as exc:
        typer.echo(f"db drop-scratch: refused: {exc}", err=True)
        raise typer.Exit(1) from None
    except Exception as exc:  # noqa: BLE001 - DB errors: class name only, never the URL
        typer.echo(f"db drop-scratch: failed ({type(exc).__name__})", err=True)
        raise typer.Exit(1) from None
    finally:
        if engine is not None:
            engine.dispose()
    typer.echo(f"dropped schema {schema}")


@app.command("rules")
def rules(
    document: Annotated[
        Path | None, typer.Option("--document", help="Preregistration file (non-live only).")
    ] = None,
    universe: Annotated[
        Path | None, typer.Option("--universe", help="Universe config (non-live only).")
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Print the payload; append nothing.")
    ] = False,
) -> None:
    """Append a rules record (SHA-256 of the preregistration and the universe config)."""
    settings = _settings_or_exit()
    try:
        result = append_rules_record(settings, document, universe, now_utc(), dry_run)
    except (RulesError, LiveContextError, ForkError, RecordError, CanonicalError) as exc:
        typer.echo(f"rules: refused: {exc}", err=True)
        raise typer.Exit(1) from None
    if result.dry_run:
        typer.echo("dry run: nothing appended")
        typer.echo(result.payload_canonical)
        return
    assert result.appended is not None
    typer.echo(f"RULES seq={result.appended.seq} hash={result.appended.hash}")


def _universe_or_exit(settings: Settings, command: str) -> Universe:
    try:
        return load_universe(settings.universe_path)
    except UniverseError as exc:
        typer.echo(f"{command}: refused: {exc}", err=True)
        raise typer.Exit(1) from None


def _show(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, tuple):
        return ", ".join(_show(v) for v in value) if value else "none"
    if value is None:
        return "none"
    return str(value)


def _company_lines(company: Company) -> list[str]:
    state = "enabled" if company.enabled else "disabled"
    history = tuple(f"{h.symbol} until {h.until.isoformat()}" for h in company.symbol_history)
    return [
        f"company {company.ticker} ({state})",
        f"  name: {company.name}",
        f"  isin: {company.isin}",
        f"  isin_confirmed: {_show(company.isin_confirmed)}",
        f"  enabled: {_show(company.enabled)}",
        f"  revenue_basis: {company.revenue_basis}",
        f"  reveal_offset_days: {company.reveal_offset_days}",
        f"  has_business_update: {_show(company.has_business_update)}",
        f"  gst_states: {_show(company.gst_states)}",
        f"  gst_states_basis: {company.gst_states_basis}",
        f"  trends_terms: {_show(company.trends_terms)}",
        f"  apple_app_ids: {_show(company.apple_app_ids)}",
        f"  play_package_ids: {_show(company.play_package_ids)}",
        f"  labels: {_show(company.labels)}",
        f"  symbol_history: {_show(history)}",
        f"  break_ids: {_show(company.break_ids)}",
    ]


def _break_lines(brk: Break) -> list[str]:
    lines = [f"break {brk.id}", f"  kind: {brk.kind}", f"  applies_to: {_show(brk.applies_to)}"]
    if brk.kind == "quarter_range":
        lines += [f"  start_q: {brk.start_q}", f"  end_q: {brk.end_q}"]
    else:
        lines.append(f"  effective: {_show(brk.effective and brk.effective.isoformat())}")
    lines += [
        f"  source_url: {brk.source_url}",
        f"  source_note: {brk.source_note}",
        f"  confirmed: {_show(brk.confirmed)}",
    ]
    return lines


@app.command("universe")
def universe() -> None:
    """List every company in the universe config (disabled ones marked), breaks and hash."""
    settings = _settings_or_exit()
    loaded = _universe_or_exit(settings, "universe")
    typer.echo(f"universe: {settings.universe_path.as_posix()}")
    typer.echo(f"schema_version: {loaded.schema_version}")
    typer.echo(f"basis_note: {loaded.basis_note}")
    for company in loaded.companies:
        for line in _company_lines(company):
            typer.echo(line)
    for brk in loaded.breaks:
        for line in _break_lines(brk):
            typer.echo(line)
    typer.echo(f"universe_sha256: {loaded.universe_sha256}")


@app.command("calendar")
def calendar(
    quarter: Annotated[str, typer.Option("--quarter", help="Fiscal quarter, e.g. Q3FY27.")],
) -> None:
    """Show each enabled company's reveal calendar for a quarter (no as-of override)."""
    try:
        fq = FiscalQuarter.parse(quarter)
    except ValueError as exc:
        typer.echo(f"calendar: refused: {exc}", err=True)
        raise typer.Exit(2) from None
    settings = _settings_or_exit()
    loaded = _universe_or_exit(settings, "calendar")
    as_of = now_utc()
    engine, note = _open_store(settings)
    typer.echo(f"quarter: {fq.label} ({fq.start.isoformat()}..{fq.end.isoformat()})")
    typer.echo(f"as_of: {format_ts(as_of)} (live reader)")
    if note is not None:
        typer.echo(f"note: {note}; showing the earliest plausible reveal only")
    try:
        reader = None if engine is None else PointInTimeReader(engine, as_of, "live")
        for company in loaded.enabled():
            offset = company.reveal_offset_days
            if reader is None:
                cal = RevealCalendar(
                    None, None, None, "expected", earliest_plausible_reveal(fq, offset)
                )
            else:
                cal = reveal_calendar(reader, company.ticker, fq, offset)
            epr = cal.earliest_plausible_reveal
            ist = to_ist(epr).strftime("%Y-%m-%d %H:%M:%S IST")
            typer.echo(f"company {company.ticker}")
            typer.echo(f"  business_update_at: {_ts_or_none(cal.business_update_at)}")
            typer.echo(f"  results_at: {_ts_or_none(cal.results_at)}")
            typer.echo(f"  reveal_at: {_ts_or_none(cal.reveal_at)} (early bound, D-27)")
            typer.echo(f"  status: {cal.status}")
            typer.echo(
                f"  earliest_plausible_reveal: {format_ts(epr)} ({ist}; "
                f"quarter end + {offset}d at 00:00 IST)"
            )
    except Exception as exc:  # noqa: BLE001 - DB errors: class name only, never the URL
        typer.echo(f"calendar: failed reading reveal events ({type(exc).__name__})", err=True)
        raise typer.Exit(1) from None
    finally:
        if engine is not None:
            engine.dispose()
    typer.echo(f"universe_sha256: {loaded.universe_sha256}")


def _ts_or_none(value: datetime | None) -> str:
    return "none" if value is None else format_ts(value)


def _open_store(settings: Settings) -> tuple[sa.Engine | None, str | None]:
    """An engine on the store, or ``(None, reason)`` when there is no store to read.

    A missing SQLite file is never created here: the calendar is read-only.
    """
    if settings.backend == "sqlite":
        database = make_url(settings.database_url.get_secret_value()).database or ""
        if database in ("", ":memory:") or not Path(database).is_file():
            return None, "no reveal events stored (no local database)"
    engine = make_engine(settings)
    try:
        with engine.connect() as conn:
            present = sa.inspect(conn).has_table("reveal_events", schema=settings.effective_schema)
    except Exception as exc:  # noqa: BLE001 - fixed message, class name only
        engine.dispose()
        return None, f"no reveal events stored (store unavailable: {type(exc).__name__})"
    if not present:
        engine.dispose()
        return None, "no reveal events stored (run: uv run alembic upgrade head)"
    return engine, None


def _baseline_lines(outcome: BaselineResult | BaselineRefusal) -> list[str]:
    lines = [f"company {outcome.ticker}"]
    if isinstance(outcome, BaselineRefusal):
        lines.append(
            f"  REFUSED {outcome.reason_code}: {', '.join(outcome.missing_quarters) or 'none'}"
        )
        return lines
    pair = "none" if outcome.pair is None else f"({outcome.pair[0]}, {outcome.pair[1]})"
    lines += [
        f"  method: {outcome.method}",
        f"  window: {outcome.window_quarters[0]}..{outcome.window_quarters[-1]}",
        f"  pair: {pair}",
        f"  pair_status: {outcome.pair_status}",
        f"  sqly: {outcome.sqly_quarter}",
        f"  point_inr_cr: {format_money(outcome.point)}",
        f"  growth: {outcome.growth_str}",
        f"  labels: {_show(outcome.labels)}",
        f"  breaks_in_window: {_show(outcome.breaks_in_window)}",
        f"  snapshot_sha256: {outcome.snapshot_sha256}",
    ]
    return lines


@app.command("baseline")
def baseline(
    quarter: Annotated[str, typer.Option("--quarter", help="Fiscal quarter, e.g. Q3FY27.")],
) -> None:
    """Preview each enabled company's baseline for a quarter (read-only; never locks)."""
    try:
        fq = FiscalQuarter.parse(quarter)
    except ValueError as exc:
        typer.echo(f"baseline: refused: {exc}", err=True)
        raise typer.Exit(2) from None
    settings = _settings_or_exit()
    loaded = _universe_or_exit(settings, "baseline")
    as_of = now_utc()
    engine, note = _open_store(settings)
    typer.echo(f"quarter: {fq.label} ({fq.start.isoformat()}..{fq.end.isoformat()})")
    typer.echo(f"as_of: {format_ts(as_of)} (live reader)")
    typer.echo(f"model_version: {MODEL_VERSION}")
    if note is not None:
        typer.echo(f"note: {note}; no observation can be read, every company is refused")
    try:
        reader = None if engine is None else PointInTimeReader(engine, as_of, "live")
        for company in loaded.enabled():
            outcome: BaselineResult | BaselineRefusal
            if reader is None:
                outcome = BaselineRefusal(
                    company.ticker,
                    fq.label,
                    as_of,
                    REASON_MISSING,
                    tuple(q.label for q in window_for(fq)),
                )
            else:
                outcome = compute_baseline(company, fq, reader, loaded.breaks_for(company.ticker))
            for line in _baseline_lines(outcome):
                typer.echo(line)
    except Exception as exc:  # noqa: BLE001 - DB errors: class name only, never the URL
        typer.echo(f"baseline: failed reading observations ({type(exc).__name__})", err=True)
        raise typer.Exit(1) from None
    finally:
        if engine is not None:
            engine.dispose()
    typer.echo(f"universe_sha256: {loaded.universe_sha256}")


class FeatureModeOption(StrEnum):
    backtest = "backtest"
    live = "live"


_AS_OF_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _parse_as_of(text: str) -> datetime:
    """``YYYY-MM-DD`` (00:00:00 IST of that date) or an ISO-8601 instant with an offset, as UTC.

    A naive instant or one with a sub-second part raises ``ValueError``.
    """
    if _AS_OF_DATE.fullmatch(text):
        return date_start_ist_utc(date.fromisoformat(text))
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("--as-of needs a UTC offset (naive instants are refused)")
    if parsed.microsecond != 0:
        raise ValueError("--as-of must be a whole second")
    return parsed.astimezone(UTC)


@app.command("features")
def features(
    ticker: Annotated[str, typer.Option("--ticker", help="An enabled company, e.g. DMART.")],
    as_of: Annotated[
        str,
        typer.Option(
            "--as-of",
            help="YYYY-MM-DD (00:00 IST of that date) or an ISO-8601 instant with an offset.",
        ),
    ],
    quarter: Annotated[
        str | None,
        typer.Option("--quarter", help="Fiscal quarter (default: the one containing as_of)."),
    ] = None,
    mode: Annotated[
        FeatureModeOption,
        typer.Option("--mode", help="backtest: available_at < as_of; live: also ingested_at."),
    ] = FeatureModeOption.backtest,
) -> None:
    """Print the point-in-time features of one company-quarter (read-only; never locks)."""
    try:
        instant = _parse_as_of(as_of)
        fq = (
            FiscalQuarter.containing(ist_date(instant))
            if quarter is None
            else FiscalQuarter.parse(quarter)
        )
    except ValueError as exc:
        typer.echo(f"features: refused: {exc}", err=True)
        raise typer.Exit(2) from None
    settings = _settings_or_exit()
    loaded = _universe_or_exit(settings, "features")
    company = next((c for c in loaded.enabled() if c.ticker == ticker), None)
    if company is None:
        typer.echo("features: refused: unknown or disabled ticker", err=True)
        raise typer.Exit(2)
    engine, _ = _open_store(settings)
    if engine is None:
        typer.echo("features: no store to read (nothing was created)", err=True)
        raise typer.Exit(1)
    try:
        reader = PointInTimeReader(engine, instant, cast(Mode, mode.value))
        row = build_features(company, fq, reader, loaded.breaks_for(company.ticker))
    except Exception as exc:  # noqa: BLE001 - DB errors: class name only, never the URL
        typer.echo(f"features: failed reading observations ({type(exc).__name__})", err=True)
        raise typer.Exit(1) from None
    finally:
        engine.dispose()
    ist = to_ist(instant).strftime("%Y-%m-%d %H:%M:%S IST")
    typer.echo(f"scheme: {FEATURE_SCHEME}")
    typer.echo(f"ticker: {row.ticker}")
    typer.echo(f"quarter: {fq.label} ({fq.start.isoformat()}..{fq.end.isoformat()})")
    typer.echo(f"as_of: {format_ts(instant)} ({ist})")
    typer.echo(f"mode: {row.mode}")
    for item in row.values:
        value = MISSING if item.value is None else format_ratio(item.value)
        ids = "|".join(str(i) for i in item.obs_ids) if item.obs_ids else "none"
        typer.echo(f"{item.name} value={value} obs={ids} note={item.note}")
    typer.echo(f"max_input_available_at: {_ts_or_none(row.max_input_available_at)}")
    typer.echo(f"features_sha256: {row.sha256}")


class LockKindOption(StrEnum):
    dispatch = "dispatch"
    weekly = "weekly"
    final = "final"


@app.command("predict", epilog=EXIT_CODE_HELP)
def predict(
    quarter: Annotated[str, typer.Option("--quarter", help="Fiscal quarter, e.g. Q3FY27.")],
    kind: Annotated[
        LockKindOption, typer.Option("--kind", help="Lock kind recorded in the payload.")
    ] = LockKindOption.dispatch,
    ticker: Annotated[
        list[str] | None,
        typer.Option("--ticker", help="Lock only this enabled company (repeatable)."),
    ] = None,
    skip_expired: Annotated[
        bool,
        typer.Option(
            "--skip-expired",
            help="Report a company past its earliest plausible reveal as SKIPPED, not refused.",
        ),
    ] = False,
) -> None:
    """Lock the baseline for every enabled company, now (no other lock time exists).

    Appends a prediction (or a gap) per company. Refuses quarters that are
    not live, companies past their deadline, and any run whose rules or
    universe changed since the latest rules record. With --skip-expired a
    company past its deadline is reported SKIPPED (exit 0 when nothing else
    is wrong); every other refusal and every gap still counts.
    """
    try:
        fq = FiscalQuarter.parse(quarter)
    except ValueError as exc:
        typer.echo(f"predict: refused: {exc}", err=True)
        raise typer.Exit(2) from None
    settings = _settings_or_exit()
    now = now_utc()
    report = run_lock(
        settings,
        fq,
        cast(LockKind, kind.value),
        now=now,
        tickers=ticker,
        skip_expired=skip_expired,
    )
    typer.echo(f"quarter: {fq.label}")
    typer.echo(f"locked_at: {format_ts(now)}")
    typer.echo(f"kind: {kind.value}")
    for outcome in report.outcomes:
        typer.echo(outcome.line())
    if report.message:
        typer.echo(f"predict: {report.message}", err=True)
    raise typer.Exit(report.exit_code)


def _official_line(call: OfficialCall) -> str:
    if call.official is None:
        return f"{call.ticker} {call.quarter} NO OFFICIAL CALL (counts as a published miss)"
    p = call.official.payload
    return (
        f"{call.ticker} {call.quarter} OFFICIAL seq={call.official.seq} "
        f"locked_at={p['locked_at']} point_inr_cr={p['point_inr_cr']} "
        f"model_version={p['model_version']} lock_kind={p['lock_kind']} rules_seq={p['rules_seq']}"
    )


@app.command("official")
def official(
    quarter: Annotated[str, typer.Option("--quarter", help="Fiscal quarter, e.g. Q3FY27.")],
    ledger_dir: Annotated[
        Path, typer.Option("--ledger-dir", help="Directory holding ledger.jsonl.")
    ] = Path("ledger"),
) -> None:
    """Derive each enabled company's official call from the public ledger (never stored)."""
    try:
        fq = FiscalQuarter.parse(quarter)
    except ValueError as exc:
        typer.echo(f"official: refused: {exc}", err=True)
        raise typer.Exit(2) from None
    settings = _settings_or_exit()
    loaded = _universe_or_exit(settings, "official")
    try:
        records = load_ledger(ledger_dir / LEDGER_FILE)
    except OfficialError as exc:
        typer.echo(f"official: refused: {exc}", err=True)
        raise typer.Exit(1) from None
    companies = loaded.enabled()
    engine, note = _open_store(settings)
    reveal_at: dict[str, datetime | None] = {}
    try:
        if engine is not None:
            reader = PointInTimeReader(engine, now_utc(), "live")
            for company in companies:
                cal = reveal_calendar(reader, company.ticker, fq, company.reveal_offset_days)
                reveal_at[company.ticker] = cal.reveal_at
    except Exception as exc:  # noqa: BLE001 - DB errors: class name only, never the URL
        typer.echo(f"official: failed reading reveal events ({type(exc).__name__})", err=True)
        raise typer.Exit(1) from None
    finally:
        if engine is not None:
            engine.dispose()
    head = records[-1]
    typer.echo(f"quarter: {fq.label}")
    typer.echo(f"ledger: {len(records)} record(s), head seq {head.seq} hash {head.hash} (chain ok)")
    if engine is None:
        typer.echo("reveal events consulted: none")
        typer.echo(f"note: {note}; only the earliest plausible reveal applies")
    else:
        known = sum(1 for value in reveal_at.values() if value is not None)
        typer.echo(f"reveal events consulted: {known} of {len(companies)} company(ies) have one")
    for call in derive(records, [c.ticker for c in companies], fq, reveal_at):
        typer.echo(_official_line(call))
        if len(call.per_model) > 1:
            models = ", ".join(f"{m}=seq {r.seq}" for m, r in sorted(call.per_model.items()))
            typer.echo(f"  per_model: {models} (headline is the overall last valid lock)")
        for text in call.notes:
            typer.echo(f"  note: {text}")


COLLECT_EXIT_HELP = (
    "Exit codes: 0 every run ok or unavailable; 3 at least one run failed (the others are "
    "still written); 5 database failure; 2 bad arguments; 1 refused (a live write outside "
    "GitHub Actions on main, or an unreadable configuration)."
)
_YAML_SUFFIXES = (".yml", ".yaml")
_RUN_ID_RE = re.compile(r"[0-9]{1,20}")
_GIT_SHA_RE = re.compile(r"[0-9a-f]{40}")


def _github_run_meta() -> tuple[str | None, str | None]:
    """GitHub run id and commit sha for the run log; anything malformed is simply left out."""
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    sha = os.environ.get("GITHUB_SHA", "")
    return (
        run_id if _RUN_ID_RE.fullmatch(run_id) else None,
        sha if _GIT_SHA_RE.fullmatch(sha) else None,
    )


def _run_line(result: RunResult) -> str:
    error = "none" if result.error is None else result.error
    return (
        f"{result.source} {result.subject} {result.status} rows={result.rows_written} error={error}"
    )


COLLECT_KINDS = ("gst", "trends")


def _refuse_collect(message: str, code: int = 2) -> typer.Exit:
    typer.echo(f"collect: refused: {message}", err=True)
    return typer.Exit(code)


def _check_collect_args(kind: str | None, forward: bool, given: dict[str, bool]) -> str:
    """The collection mode (``forward``, ``gst`` or ``trends``), or exit 2 with a fixed message."""
    if kind is not None and kind not in COLLECT_KINDS:
        raise _refuse_collect(f"unknown KIND; known kinds: {', '.join(COLLECT_KINDS)}")
    if forward and kind is not None:
        raise _refuse_collect("--forward does not take a KIND")
    if kind is None and not forward:
        raise _refuse_collect(f"pass --forward or a KIND ({', '.join(COLLECT_KINDS)})")
    mode = "forward" if kind is None else kind
    allowed = {
        "forward": {"--source"},
        "gst": {"--from-dir", "--backfill"},
        "trends": {"--seed-dir"},
    }
    for option, present in given.items():
        if present and option not in allowed[mode]:
            raise _refuse_collect(f"{option} does not apply to {mode}")
    return mode


@app.command("collect", epilog=COLLECT_EXIT_HELP)
def collect(
    kind: Annotated[
        str | None,
        typer.Argument(
            metavar="KIND",
            help="gst or trends (file-based signals); omit it and pass --forward instead.",
        ),
    ] = None,
    forward: Annotated[
        bool, typer.Option("--forward", help="Collect the forward-only signals now.")
    ] = False,
    source: Annotated[
        list[str] | None,
        typer.Option("--source", help="Collect only this source (repeatable); default all."),
    ] = None,
    sources: Annotated[
        Path, typer.Option("--sources", help="Collector configuration (unhashed).")
    ] = Path("config/sources.toml"),
    from_dir: Annotated[
        Path | None,
        typer.Option(
            "--from-dir",
            help="gst: read the workbooks listed in DIR/MANIFEST.toml instead of fetching them.",
        ),
    ] = None,
    backfill: Annotated[
        bool,
        typer.Option(
            "--backfill",
            help="gst: a first report of month M is available at M+1-01 23:59:59 IST.",
        ),
    ] = False,
    seed_dir: Annotated[
        Path | None,
        typer.Option(
            "--seed-dir",
            help="trends: the folder with manifest.toml and the CSV exports "
            "[default: data/seed/trends].",
        ),
    ] = None,
) -> None:
    """Collect a signal and append it, with one run-log row per subject or file.

    ``--forward`` fetches the forward-only signals; ``gst`` fetches the GSTN state-wise workbooks;
    ``trends`` loads the manual Google Trends exports listed in the seed manifest (no network).
    """
    mode = _check_collect_args(
        kind,
        forward,
        {
            "--source": bool(source),
            "--from-dir": from_dir is not None,
            "--backfill": backfill,
            "--seed-dir": seed_dir is not None,
        },
    )
    if mode == "gst":
        _collect_gst(sources, from_dir, backfill)
        return
    if mode == "trends":
        _collect_trends(seed_dir or Path("data/seed/trends"))
        return
    _collect_forward(source, sources)


def _collect_forward(source: list[str] | None, sources: Path) -> None:
    known = source_names()
    unknown = [name for name in source or [] if name not in known]
    if unknown:
        raise _refuse_collect(f"unknown source; known sources: {', '.join(known)}")
    settings = _settings_or_exit()
    loaded = _universe_or_exit(settings, "collect")
    try:
        config = load_sources(sources)
    except SourcesError as exc:
        raise _refuse_collect(str(exc), 1) from None
    enabled = loaded.enabled()
    plan = _forward_plan(config, enabled)
    if not plan.tickers() <= {c.ticker for c in enabled}:
        raise _refuse_collect("the sources config names a company that is not enabled")
    try:
        require_live_write_context(settings)
    except LiveContextError as exc:
        raise _refuse_collect(str(exc), 1) from None
    github_run_id, code_git_sha = _github_run_meta()
    engine = None
    results: list[RunResult] = []

    def show(result: RunResult) -> None:
        results.append(result)
        typer.echo(_run_line(result))

    try:
        engine = make_engine(settings)
        run_forward(
            engine,
            plan,
            now_utc,
            only=source or None,
            on_result=show,
            github_run_id=github_run_id,
            code_git_sha=code_git_sha,
        )
    except (sa.exc.SQLAlchemyError, OSError) as exc:
        typer.echo(f"collect: database failure ({type(exc).__name__})", err=True)
        raise typer.Exit(EXIT_ENV) from None
    finally:
        if engine is not None:
            engine.dispose()
    if any(result.status == "failed" for result in results):
        raise typer.Exit(EXIT_PARTIAL)


def _gst_line(result: GstFileResult) -> str:
    return (
        f"gst {result.file} {result.status} rows={result.rows_written} "
        f"sha256={result.sha256 or 'none'} error={result.error or 'none'}"
    )


def _trends_line(result: TrendsFileResult) -> str:
    return (
        f"trends {result.file} {result.status} rows={result.rows_written} gaps={result.gaps} "
        f"sha256={result.sha256 or 'none'} error={result.error or 'none'}"
    )


def _collect_trends(seed_dir: Path) -> None:
    settings = _settings_or_exit()
    loaded = _universe_or_exit(settings, "collect")
    terms = tuple(dict.fromkeys(t for c in loaded.enabled() for t in c.trends_terms))
    try:
        require_live_write_context(settings)
    except LiveContextError as exc:
        raise _refuse_collect(str(exc), 1) from None
    github_run_id, code_git_sha = _github_run_meta()
    engine = None
    results: list[TrendsFileResult] = []

    def show(result: TrendsFileResult) -> None:
        results.append(result)
        typer.echo(_trends_line(result))
        if result.hint is not None:
            typer.echo(f"  hint: {result.hint}")

    try:
        engine = make_engine(settings)
        load_trends(
            engine,
            seed_dir,
            terms,
            now_utc,
            on_result=show,
            github_run_id=github_run_id,
            code_git_sha=code_git_sha,
        )
    except (sa.exc.SQLAlchemyError, OSError) as exc:
        typer.echo(f"collect: database failure ({type(exc).__name__})", err=True)
        raise typer.Exit(EXIT_ENV) from None
    finally:
        if engine is not None:
            engine.dispose()
    if not results:
        typer.echo("trends: no exports in the manifest")
    if any(result.status == "failed" for result in results):
        raise typer.Exit(EXIT_PARTIAL)


def _collect_gst(sources: Path, from_dir: Path | None, backfill: bool) -> None:
    settings = _settings_or_exit()
    try:
        config = load_sources(sources)
    except SourcesError as exc:
        raise _refuse_collect(str(exc), 1) from None
    if config.gst is None:
        raise _refuse_collect("the sources config has no [gst] section", 1)
    try:
        require_live_write_context(settings)
    except LiveContextError as exc:
        raise _refuse_collect(str(exc), 1) from None
    github_run_id, code_git_sha = _github_run_meta()
    engine = None
    results: list[GstFileResult] = []

    def show(result: GstFileResult) -> None:
        results.append(result)
        typer.echo(_gst_line(result))

    try:
        engine = make_engine(settings)
        run_gst(
            engine,
            config,
            now_utc,
            backfill=backfill,
            from_dir=from_dir,
            on_result=show,
            github_run_id=github_run_id,
            code_git_sha=code_git_sha,
        )
    except (sa.exc.SQLAlchemyError, OSError) as exc:
        typer.echo(f"collect: database failure ({type(exc).__name__})", err=True)
        raise typer.Exit(EXIT_ENV) from None
    finally:
        if engine is not None:
            engine.dispose()
    if not results:
        typer.echo("gst: no files in the manifest")
    if any(result.status == "failed" for result in results):
        raise typer.Exit(EXIT_PARTIAL)


@app.command("runs")
def runs(
    limit: Annotated[
        int, typer.Option("--limit", min=1, max=1000, help="How many runs to show.")
    ] = 30,
    source: Annotated[
        str | None, typer.Option("--source", help="Only runs of this run-log source.")
    ] = None,
) -> None:
    """Show the collector run log, newest first (source, subject, status, rows, error)."""
    settings = _settings_or_exit()
    if settings.backend == "sqlite":
        database = make_url(settings.database_url.get_secret_value()).database or ""
        if database in ("", ":memory:") or not Path(database).is_file():
            typer.echo("runs: no run log (no local database; run: uv run alembic upgrade head)")
            raise typer.Exit(1)
    engine = None
    try:
        engine = make_engine(settings)
        with engine.connect() as conn:
            if not sa.inspect(conn).has_table("collector_runs", schema=settings.effective_schema):
                typer.echo("runs: no run log (run: uv run alembic upgrade head)")
                raise typer.Exit(1)
            query = sa.select(collector_runs).order_by(collector_runs.c.run_id.desc()).limit(limit)
            if source is not None:
                query = query.where(collector_runs.c.source == source)
            rows = conn.execute(query).all()
    except (sa.exc.SQLAlchemyError, OSError) as exc:
        typer.echo(f"runs: database failure ({type(exc).__name__})", err=True)
        raise typer.Exit(EXIT_ENV) from None
    finally:
        if engine is not None:
            engine.dispose()
    header = (
        "run_id",
        "finished_at",
        "period_date",
        "source",
        "subject",
        "status",
        "rows",
        "error",
    )
    table = [header] + [
        (
            str(row.run_id),
            format_ts(row.finished_at),
            row.period_date.isoformat(),
            row.source,
            row.subject,
            row.status,
            str(row.rows_written),
            "none" if row.error is None else row.error,
        )
        for row in rows
    ]
    widths = [max(len(line[i]) for line in table) for i in range(len(header))]
    for line in table:
        typer.echo(
            "  ".join(cell.ljust(width) for cell, width in zip(line, widths, strict=True)).rstrip()
        )
    if not rows:
        typer.echo("(no runs recorded)")


def _forward_plan(config: SourcesConfig, enabled: tuple[Company, ...]) -> ForwardPlan:
    """The plan the collectors run: the sources config plus the enabled companies' Apple apps."""
    return ForwardPlan(
        sources=config,
        apple_apps=tuple((c.ticker, app_id) for c in enabled for app_id in c.apple_app_ids),
    )


def _newest_runs_with_previous_day(rows: Sequence[Any]) -> dict[tuple[str, str], RunInfo]:
    """The newest run per ``(source, subject)``, with the latest run of the day before it attached.

    ``rows`` are newest first. Same-day reruns collapse to the latest of that UTC day, so the
    two-day failure rule counts days, not attempts.
    """
    per_day: dict[tuple[str, str], dict[Any, Any]] = {}
    for r in rows:
        days = per_day.setdefault((r.source, r.subject), {})
        days.setdefault(r.finished_at.astimezone(UTC).date(), r)
    runs: dict[tuple[str, str], RunInfo] = {}
    for key, days in per_day.items():
        newest_first = [days[d] for d in sorted(days, reverse=True)]
        latest = newest_first[0]
        prior = None
        if len(newest_first) > 1:
            p = newest_first[1]
            prior = RunInfo(p.status, p.error, p.finished_at)
        runs[key] = RunInfo(latest.status, latest.error, latest.finished_at, prior)
    return runs


def _watchdog_database(
    settings: Settings,
) -> tuple[str | None, HeadInfo | None, dict[tuple[str, str], RunInfo]]:
    """A real read of the live database (D-07): ``(error class name, head, newest runs)``.

    The head is the newest ledger row; the runs are the newest ``collector_runs`` row per
    ``(source, subject)``. Any failure is the exception class name only, never the URL, a host or
    a path, and there is never a fallback to another database (Phase 1 D-17). A missing SQLite
    file is never created.
    """
    if settings.backend == "sqlite":
        database = make_url(settings.database_url.get_secret_value()).database or ""
        if database in ("", ":memory:") or not Path(database).is_file():
            return "FileNotFoundError", None, {}
    engine = None
    try:
        engine = make_engine(settings)
        with engine.connect() as conn:
            row = conn.execute(
                sa.select(predictions.c.seq, predictions.c.hash, predictions.c.created_at)
                .order_by(predictions.c.seq.desc())
                .limit(1)
            ).first()
            # one row per (source, subject): newest two UTC days, latest run of each day. The table
            # gains about sixteen rows a day, so a bounded recent window is enough.
            run_rows = conn.execute(
                sa.select(
                    collector_runs.c.run_id,
                    collector_runs.c.source,
                    collector_runs.c.subject,
                    collector_runs.c.status,
                    collector_runs.c.error,
                    collector_runs.c.finished_at,
                )
                .order_by(collector_runs.c.run_id.desc())
                .limit(5000)
            ).all()
    except Exception as exc:  # noqa: BLE001 - DB errors: class name only, never the URL
        return type(exc).__name__, None, {}
    finally:
        if engine is not None:
            engine.dispose()
    head = None if row is None else HeadInfo(seq=row.seq, hash=row.hash, at=row.created_at)
    return None, head, _newest_runs_with_previous_day(run_rows)


def _read_workflow_files(directory: Path) -> dict[str, str | None] | None:
    """Every ``*.yml`` / ``*.yaml`` in the directory as file name to text (None: unreadable).

    A directory that cannot be listed is ``None``. Never prints an exception or a path.
    """
    try:
        names = sorted(
            p.name
            for p in directory.iterdir()
            if p.is_file() and p.suffix.lower() in _YAML_SUFFIXES
        )
    except OSError:
        return None
    files: dict[str, str | None] = {}
    for name in names:
        try:
            files[name] = (directory / name).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            files[name] = None
    return files


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_workflow_states(path: Path) -> dict[str, str] | None:
    """A JSON object of workflow file name to state, or None when unreadable or malformed."""
    try:
        data = _load_json(path)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in data.items()
    ):
        return None
    return dict(data)


def _read_proof_status(path: Path) -> dict[int, ProofInfo] | None:
    """``scripts/proof_status.py`` output as ``{seq: ProofInfo}``, or None when malformed."""
    try:
        data = _load_json(path)
        proofs = data["proofs"]  # type: ignore[index]
        result: dict[int, ProofInfo] = {}
        for key, entry in proofs.items():
            exit_code = entry["exit"]
            committed = entry["committed_at"]
            if exit_code is not None and (type(exit_code) is not int):
                return None
            if committed is not None and (type(committed) not in (int, float)):
                return None
            result[int(key)] = ProofInfo(
                exit_code, None if committed is None else datetime.fromtimestamp(committed, UTC)
            )
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return None
    return result


@app.command("watchdog")
def watchdog(
    quarter: Annotated[str, typer.Option("--quarter", help="Fiscal quarter, e.g. Q3FY27.")],
    ledger_dir: Annotated[
        Path, typer.Option("--ledger-dir", help="Directory holding the public ledger.jsonl.")
    ] = Path("ledger"),
    report: Annotated[
        Path, typer.Option("--report", help="Where to write the report (markdown).")
    ] = Path("build/watchdog-report.md"),
    inject_failure: Annotated[
        bool, typer.Option("--inject-failure", help="Raise a deliberate alert (rehearsal, D-08).")
    ] = False,
    sources: Annotated[
        Path, typer.Option("--sources", help="Collector configuration (derives the expected runs).")
    ] = Path("config/sources.toml"),
    proof_status: Annotated[
        Path | None,
        typer.Option("--proof-status", help="JSON written by scripts/proof_status.py."),
    ] = None,
    workflow_states: Annotated[
        Path | None,
        typer.Option("--workflow-states", help="JSON object of workflow file name to its state."),
    ] = None,
    verifier_exit: Annotated[
        int | None, typer.Option("--verifier-exit", help="Exit code of scripts/verify_ledger.py.")
    ] = None,
    locks_enabled: Annotated[
        str | None,
        typer.Option(
            "--locks-enabled", help="The LOCKS_ENABLED value (true or false; empty: unset)."
        ),
    ] = None,
    weekly_from: Annotated[
        str | None,
        typer.Option("--weekly-from", help="First expected weekly Tuesday, YYYY-MM-DD."),
    ] = None,
    workflows_dir: Annotated[
        Path, typer.Option("--workflows-dir", help="Directory of the workflow files.")
    ] = Path(".github/workflows"),
) -> None:
    """Check that the record is running itself; print every problem as an ALERT line.

    Exits 0 only when there is no alert and 1 otherwise. Performs a real database query on
    every run (it also keeps the free project awake); an unreachable database is an alert and
    never a fallback to a local one.
    """
    try:
        fq = FiscalQuarter.parse(quarter)
    except ValueError as exc:
        typer.echo(f"watchdog: refused: {exc}", err=True)
        raise typer.Exit(2) from None
    first_week: date | None = None
    if weekly_from is not None and weekly_from.strip():
        try:
            first_week = date.fromisoformat(weekly_from.strip())
        except ValueError:
            typer.echo("watchdog: refused: --weekly-from must be a date, YYYY-MM-DD", err=True)
            raise typer.Exit(2) from None
    settings = _settings_or_exit()
    loaded = _universe_or_exit(settings, "watchdog")
    now = now_utc()
    unreadable: list[str] = []
    try:
        records = load_ledger(ledger_dir / LEDGER_FILE)
    except OfficialError:
        records = None
    enabled = loaded.enabled()
    reveals = {c.ticker: earliest_plausible_reveal(fq, c.reveal_offset_days) for c in enabled}
    try:
        expected = expected_runs(_forward_plan(load_sources(sources), enabled))
    except SourcesError:
        expected = ()
        unreadable.append("sources")
    db_error, db_head, runs_by_subject = _watchdog_database(settings)
    proofs = None
    if proof_status is not None:
        proofs = _read_proof_status(proof_status)
        if proofs is None:
            unreadable.append("proof_status")
    states = None
    if workflow_states is not None:
        states = _read_workflow_states(workflow_states)
        if states is None:
            unreadable.append("workflow_states")
    workflow_files = _read_workflow_files(workflows_dir)
    lock_callers = {name: (workflow_files or {}).get(name) for name in PRODUCTION_LOCK_CALLERS}
    switch = locks_enabled if locks_enabled is not None and locks_enabled != "" else None
    evaluation = evaluate(
        WatchdogInput(
            now=now,
            quarter=fq.label,
            reveals=reveals,
            ledger=records,
            lock_callers=lock_callers,
            workflow_files=workflow_files,
            db_error=db_error,
            db_head=db_head,
            runs=runs_by_subject,
            expected_runs=expected,
            proofs=proofs,
            workflow_states=states,
            locks_enabled=switch,
            weekly_from=first_week,
            verifier_exit=verifier_exit,
            inject_failure=inject_failure,
            unreadable_inputs=tuple(unreadable),
        )
    )
    for finding in evaluation.alerts:
        typer.echo(f"ALERT {finding.code} {finding.subject}: {finding.message}")
    for finding in evaluation.notes:
        typer.echo(f"NOTE {finding.code} {finding.subject}: {finding.message}")
    typer.echo(
        f"watchdog: {len(evaluation.alerts)} alert(s), {len(evaluation.notes)} note(s), "
        f"fingerprint {evaluation.fingerprint}"
    )
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(render_report(evaluation), encoding="utf-8", newline="\n")
    if not evaluation.ok:
        raise typer.Exit(1)


@seed_app.command("load")
def seed_load(
    csv_path: Annotated[
        Path, typer.Option("--csv", help="Seed CSV (rehearsal/live: only the canonical file).")
    ] = CANONICAL_SEED_PATH,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Validate the whole file; insert nothing.")
    ] = False,
    require_verified: Annotated[
        bool, typer.Option("--require-verified", help="Treat any verified = N row as an error.")
    ] = False,
) -> None:
    """Validate the seed CSV and load it into the point-in-time store in one transaction."""
    settings = _settings_or_exit()
    loaded = _universe_or_exit(settings, "seed load")
    rules = {
        c.ticker: SeedCompanyRules(isin=c.isin, has_business_update=c.has_business_update)
        for c in loaded.companies
    }
    if not csv_path.is_file():
        typer.echo(f"seed load: refused: no such file: {csv_path.as_posix()}", err=True)
        raise typer.Exit(1)
    engine = None if dry_run else make_engine(settings)
    try:
        report = load_seed(
            engine,
            csv_path,
            rules,
            settings,
            now=now_utc(),
            dry_run=dry_run,
            require_verified=require_verified,
        )
    except (SeedError, LiveContextError) as exc:
        typer.echo(f"seed load: refused: {exc}", err=True)
        raise typer.Exit(1) from None
    except Exception as exc:  # noqa: BLE001 - DB errors: class name only, never the URL
        typer.echo(
            f"seed load: failed ({type(exc).__name__}); nothing inserted. "
            "Is the store migrated? run: uv run alembic upgrade head",
            err=True,
        )
        raise typer.Exit(1) from None
    finally:
        if engine is not None:
            engine.dispose()
    if report.errors:
        for error in report.errors:
            typer.echo(f"  {error}", err=True)
        typer.echo(
            f"seed load: refused: {len(report.errors)} error(s) in {report.rows_seen} rows; "
            "nothing inserted",
            err=True,
        )
        raise typer.Exit(1)
    mode = " (dry run: nothing inserted)" if report.dry_run else ""
    typer.echo(
        f"seed load{mode}: {report.rows_seen} rows seen, "
        f"{report.observations_inserted} observations inserted, "
        f"{report.events_inserted} reveal events inserted"
    )


@app.command("backtest")
def backtest(
    out: Annotated[
        Path, typer.Option("--out", help="Directory for backtest-phase3.md and .json.")
    ] = Path("reports"),
) -> None:
    """Walk-forward BACKTEST of the baseline and a ridge model (read-only; never locks).

    Runs once on the configured store (REAL) and once on a separate in-memory SYNTHETIC store,
    then writes OUT/backtest-phase3.md and OUT/backtest-phase3.json. Nothing is written to any
    database or ledger. Exit codes: 0 written; 1 no local store, leakage audit failed or the
    output could not be written; 5 the store could not be read.
    """
    # Imported here only, so no other nowcast command (and never the lock) loads scikit-learn.
    from nowcaster import backtest_report
    from nowcaster.backtest import TRIGGER_B_LEAD, WalkForward, leakage_violations
    from nowcaster.ridge import RidgeGrowthModel
    from nowcaster.synthetic import synthetic_store

    settings = _settings_or_exit()
    loaded = _universe_or_exit(settings, "backtest")
    if settings.backend == "sqlite":
        database = make_url(settings.database_url.get_secret_value()).database or ""
        if database in ("", ":memory:") or not Path(database).is_file():
            typer.echo(
                "backtest: no store to read (no local database; nothing was created)", err=True
            )
            raise typer.Exit(1)
    companies = loaded.enabled()
    horizon = now_utc()

    engine = make_engine(settings)
    try:

        def real_reader(as_of: datetime) -> PointInTimeReader:
            return PointInTimeReader(engine, as_of, "backtest")

        real = WalkForward(
            companies, loaded.breaks, real_reader, horizon, "REAL", model=RidgeGrowthModel()
        ).run()
        variant = WalkForward(
            companies,
            loaded.breaks,
            real_reader,
            horizon,
            "REAL",
            model=RidgeGrowthModel(),
            lead=TRIGGER_B_LEAD,
        ).run()
        inventory = backtest_report.read_inventory(companies, real_reader(horizon))
    except sa.exc.SQLAlchemyError as exc:
        typer.echo(f"backtest: failed reading the store ({type(exc).__name__})", err=True)
        raise typer.Exit(EXIT_ENV) from None
    finally:
        engine.dispose()

    synthetic_engine = synthetic_store(backtest_report.SYNTHETIC_INGESTED_AT)
    try:

        def synthetic_reader(as_of: datetime) -> PointInTimeReader:
            return PointInTimeReader(synthetic_engine, as_of, "backtest")

        synthetic = WalkForward(
            companies,
            loaded.breaks,
            synthetic_reader,
            backtest_report.SYNTHETIC_HORIZON,
            "SYNTHETIC",
            model=RidgeGrowthModel(),
        ).run()
    finally:
        synthetic_engine.dispose()

    for report in (real, variant, synthetic):
        bad = leakage_violations(report)
        if bad:
            typer.echo(
                f"backtest: refused: {len(bad)} {report.data_kind} folds used an input at or "
                "after the fold instant; nothing written",
                err=True,
            )
            raise typer.Exit(1)

    markdown = backtest_report.render_markdown(real, synthetic, inventory, variant)
    document = backtest_report.render_json(real, synthetic, inventory, variant)
    md_path = out / f"{backtest_report.REPORT_STEM}.md"
    json_path = out / f"{backtest_report.REPORT_STEM}.json"
    try:
        out.mkdir(parents=True, exist_ok=True)
        md_path.write_bytes(markdown.encode("ascii"))
        json_path.write_bytes(document.encode("ascii"))
    except OSError as exc:
        typer.echo(f"backtest: could not write the report ({type(exc).__name__})", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"label: {backtest_report.LABEL}")
    typer.echo(f"real: {len(real.rows)} graded, {len(real.skipped)} skipped")
    typer.echo(f"synthetic: {len(synthetic.rows)} graded, {len(synthetic.skipped)} skipped")
    typer.echo(f"wrote: {md_path.as_posix()}")
    typer.echo(f"wrote: {json_path.as_posix()}")


@ledger_app.command("export")
def ledger_export(
    out: Annotated[
        Path | None, typer.Option("--out", help="Output directory (default per CALLEDIT_ENV).")
    ] = None,
) -> None:
    """Verify the chain and write ledger.jsonl (append-only: history is a byte-prefix)."""
    settings = _settings_or_exit()
    out_dir = out if out is not None else settings.effective_ledger_dir
    engine = make_engine(settings)
    try:
        report = export_ledger(engine, out_dir)
    except ExportError as exc:
        typer.echo(f"ledger export: refused: {exc}", err=True)
        raise typer.Exit(1) from None
    except Exception as exc:  # noqa: BLE001 - DB errors: class name only
        typer.echo(f"ledger export: failed ({type(exc).__name__})", err=True)
        raise typer.Exit(1) from None
    finally:
        engine.dispose()
    typer.echo(
        f"exported {report.records} record(s) to {report.path.as_posix()} "
        f"(+{report.appended_lines} line(s)); head seq {report.head_seq} hash {report.head_hash}"
    )


@ledger_app.command("head")
def ledger_head(
    ledger_dir: Annotated[
        Path, typer.Option("--ledger-dir", help="Directory holding ledger.jsonl.")
    ],
    write_bytes: Annotated[
        Path | None,
        typer.Option(
            "--write-bytes",
            help="Write the head line's exact bytes (no newline) here, to be timestamped.",
        ),
    ] = None,
) -> None:
    """Print the head's seq and hash; optionally write the exact bytes OTS must stamp."""
    try:
        head = (
            write_head_bytes(ledger_dir, write_bytes)
            if write_bytes is not None
            else read_head_line(ledger_dir)
        )
    except HeadError as exc:
        typer.echo(f"ledger head: refused: {exc}", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"seq={head.seq} hash={head.hash}")


if __name__ == "__main__":
    app()
