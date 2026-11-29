"""Forward collection: run each source, write its rows and its run log, one transaction per source.

``run_forward`` is the only place that writes collector output. A source runner (``run_apple``,
``run_play`` and ``run_careers``, all registered in :func:`registry`) fetches and parses, then returns
one :class:`SubjectResult` per run-log subject. ``run_forward`` then, for each source in its own
transaction:

1. creates the series the successful subjects need,
2. inserts their forward-collected observations, with ``ingested_at`` read from the injected clock
   after the fetch (so ``available_at <= ingested_at``, Pitfall 3),
3. appends one ``collector_runs`` row per subject, ``started_at`` before the fetch and
   ``finished_at`` after every insert.

A failed or unavailable subject carries no observations, so it writes only its run row (D-13:
nothing carried forward, nothing synthetic). One source failing never stops another. The wall clock
is never read here: ``clock`` is injected (the CLI passes ``nowcaster.clock.now_utc``).

A database failure is not a source failure: it propagates to the caller.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

import httpx
import sqlalchemy as sa
from tenacity.wait import wait_base

from calledit_data.collectors.http import (
    CollectorError,
    FetchPolicy,
    make_client,
    make_policy,
)
from calledit_data.collectors.robots import RobotsGate
from calledit_data.collectors.sources import SourcesConfig
from calledit_data.store.runs import CollectorRunIn, insert_collector_run
from calledit_data.store.writer import (
    FORWARD_COLLECTED,
    ObservationIn,
    StoreError,
    ensure_series,
    insert_observations,
)

Clock = Callable[[], datetime]


@dataclass(frozen=True)
class SeriesSpec:
    """Metadata for one forward series (``collection_mode`` is always forward_collected)."""

    key: str
    source: str
    metric: str
    entity: str
    unit: str
    frequency: str = "daily"


@dataclass(frozen=True)
class SubjectResult:
    """What a runner learned about one run-log subject. Only ``ok`` may carry observations."""

    run_source: str
    subject: str
    status: str
    error: str | None = None
    series: tuple[SeriesSpec, ...] = ()
    observations: tuple[ObservationIn, ...] = ()

    @classmethod
    def ok(
        cls,
        run_source: str,
        subject: str,
        series: Sequence[SeriesSpec],
        observations: Sequence[ObservationIn],
    ) -> SubjectResult:
        return cls(run_source, subject, "ok", None, tuple(series), tuple(observations))

    @classmethod
    def from_error(cls, run_source: str, subject: str, error: CollectorError) -> SubjectResult:
        return cls(run_source, subject, error.status, error.code)


@dataclass(frozen=True)
class ForwardPlan:
    """What to collect: the configuration plus the Apple app ids of the enabled companies."""

    sources: SourcesConfig
    apple_apps: tuple[tuple[str, str], ...]  # (ticker, app_id)

    @property
    def apple_app_ids(self) -> tuple[str, ...]:
        """Each distinct app id once, in configuration order."""
        return tuple(dict.fromkeys(app_id for _, app_id in self.apple_apps))

    def tickers(self) -> frozenset[str]:
        """Every ticker the configuration names (to be checked against the enabled companies)."""
        return frozenset(
            [t for t, _ in self.apple_apps]
            + [app.ticker for app in self.sources.play_apps]
            + [entry.ticker for entry in self.sources.careers]
        )


@dataclass(frozen=True)
class RunResult:
    """One line of the run log as written."""

    source: str
    subject: str
    status: str
    rows_written: int
    error: str | None


@dataclass(frozen=True)
class SourceContext:
    """Everything a runner may use. The clock is read by the runner right after each body."""

    plan: ForwardPlan
    client: httpx.Client
    policy: FetchPolicy
    clock: Clock
    gate: RobotsGate
    sleep: Callable[[float], None] = field(default=time.sleep)


Runner = Callable[[SourceContext], list[SubjectResult]]


def registry() -> dict[str, Runner]:
    """Source name to runner: ``apple``, ``play`` (DATA-06) and ``careers`` (DATA-07)."""
    # Local imports: the runners import this module's result types.
    from calledit_data.collectors.apple import run_apple
    from calledit_data.collectors.careers import run_careers
    from calledit_data.collectors.play import run_play

    return {"apple": run_apple, "play": run_play, "careers": run_careers}


def source_names() -> tuple[str, ...]:
    return tuple(registry())


def expected_runs(plan: ForwardPlan) -> tuple[tuple[str, str], ...]:
    """The ``(source, subject)`` pairs a healthy day of ``run_forward`` (every source) must write.

    The watchdog (Plan 02-10) and the collectors share this one definition: ``apple_rss`` with
    subject ``*`` and ``apple_lookup`` per distinct app id (only when an app id is configured),
    ``play_details`` per configured package, and ``careers`` per careers entry. A test pins that a
    mocked healthy run writes exactly these pairs, so the two can never drift apart.
    """
    # Local imports: the source modules import this module's result types (as in ``registry``).
    from calledit_data.collectors.apple import LOOKUP_SOURCE, RSS_SOURCE
    from calledit_data.collectors.careers import CAREERS_SOURCE
    from calledit_data.collectors.play import PLAY_SOURCE

    pairs: list[tuple[str, str]] = []
    app_ids = plan.apple_app_ids
    if app_ids:
        pairs.append((RSS_SOURCE, "*"))
        pairs.extend((LOOKUP_SOURCE, app_id) for app_id in app_ids)
    config = plan.sources
    if config.play is not None:
        pairs.extend((PLAY_SOURCE, app.package_id) for app in config.play_apps)
    pairs.extend((CAREERS_SOURCE, entry.ticker) for entry in config.careers)
    return tuple(pairs)


def _write(
    engine: sa.Engine,
    subjects: Sequence[SubjectResult],
    started: datetime,
    ingested_at: datetime,
    clock: Clock,
    github_run_id: str | None,
    code_git_sha: str | None,
) -> list[RunResult]:
    written: list[RunResult] = []
    with engine.begin() as conn:
        counts: list[int] = []
        for subject in subjects:
            count = 0
            if subject.status == "ok":
                for spec in subject.series:
                    ensure_series(
                        conn,
                        spec.key,
                        source=spec.source,
                        metric=spec.metric,
                        entity=spec.entity,
                        unit=spec.unit,
                        frequency=spec.frequency,
                        collection_mode=FORWARD_COLLECTED,
                    )
                count = insert_observations(conn, subject.observations, ingested_at)
            counts.append(count)
        finished = clock()
        for subject, count in zip(subjects, counts, strict=True):
            insert_collector_run(
                conn,
                CollectorRunIn(
                    source=subject.run_source,
                    subject=subject.subject,
                    status=subject.status,
                    rows_written=count,
                    started_at=started,
                    finished_at=finished,
                    error=subject.error,
                    github_run_id=github_run_id,
                    code_git_sha=code_git_sha,
                ),
            )
            written.append(
                RunResult(subject.run_source, subject.subject, subject.status, count, subject.error)
            )
    return written


def _persist(
    engine: sa.Engine,
    subjects: Sequence[SubjectResult],
    started: datetime,
    clock: Clock,
    github_run_id: str | None,
    code_git_sha: str | None,
) -> list[RunResult]:
    ingested_at = clock()
    try:
        return _write(engine, subjects, started, ingested_at, clock, github_run_id, code_git_sha)
    except StoreError:
        # The store refused a row (for example an ingest lag beyond the bound). Nothing was
        # written (one transaction); record the refusal plainly and write no observation.
        refused = [
            SubjectResult(s.run_source, s.subject, "failed", "store_rejected")
            if s.status == "ok"
            else SubjectResult(s.run_source, s.subject, s.status, s.error)
            for s in subjects
        ]
        return _write(engine, refused, started, ingested_at, clock, github_run_id, code_git_sha)


def run_forward(
    engine: sa.Engine,
    plan: ForwardPlan,
    clock: Clock,
    only: Sequence[str] | None = None,
    transport: httpx.BaseTransport | None = None,
    *,
    on_result: Callable[[RunResult], None] | None = None,
    github_run_id: str | None = None,
    code_git_sha: str | None = None,
    sleep: Callable[[float], None] = time.sleep,
    wait: wait_base | None = None,
) -> list[RunResult]:
    """Run the selected sources (all by default) and return every run-log line written."""
    runners = registry()
    names = list(dict.fromkeys(runners if only is None else only))
    unknown = [name for name in names if name not in runners]
    if unknown:
        raise ValueError(f"unknown source: {', '.join(unknown)}")
    config = plan.sources
    policy = make_policy(config.http, config.allowed_hosts, wait)
    results: list[RunResult] = []
    with make_client(config.http, transport) as client:
        gate = RobotsGate(client, policy, config.http.user_agent)
        context = SourceContext(
            plan=plan, client=client, policy=policy, clock=clock, gate=gate, sleep=sleep
        )
        for name in names:
            started = clock()
            try:
                subjects = runners[name](context)
            except CollectorError as exc:
                subjects = [SubjectResult.from_error(name, "*", exc)]
            except Exception:  # noqa: BLE001 - a parser bug must not stop the other sources
                subjects = [SubjectResult(name, "*", "failed", "internal_error")]
            for line in _persist(engine, subjects, started, clock, github_run_id, code_git_sha):
                results.append(line)
                if on_result is not None:
                    on_result(line)
    return results


__all__ = [
    "Clock",
    "ForwardPlan",
    "RunResult",
    "Runner",
    "SeriesSpec",
    "SourceContext",
    "SubjectResult",
    "expected_runs",
    "registry",
    "run_forward",
    "source_names",
]
