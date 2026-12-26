"""Walk-forward backtest at the live final-lock offset, labelled BACKTEST (BACK-01, BACK-02, LEAK-05).

Every call in the backtest is made the way a live final lock would make it:

- **Fold instant (P-07).** A target quarter is predicted at its lock instant,
  ``lock_instant(company, Q) = earliest_plausible_reveal(Q, reveal_offset_days) - FINAL_LOCK_LEAD``
  where ``FINAL_LOCK_LEAD`` is 138h43m, the lead of trigger A in ``final-lock-a.yml`` (a test
  pins the two together for every company). Folds come from
  ``nowcaster.splits.expanding_window_folds`` keyed on these instants.
- **Training rows (P-09).** A (ticker, quarter) may train a fold only if its own lock instant
  and the instant its revenue was FIRST reported are both strictly before the fold instant (the
  splitter's rule). Its features are built at its OWN lock instant, so a training row never
  sees more of its quarter than a live call would have seen. Its label,
  ``rev(q) / rev(q-4) - 1``, is read through a reader at the fold instant. Rows missing either
  revenue value are dropped and counted.
- **Grading (P-08).** The baseline (``compute_baseline`` with a reader at the fold instant)
  and, when a model is given, the model point ``SQLY x (1 + growth)`` are graded by
  PREREGISTRATION section 9 against the FIRST-REPORTED actual (``nowcaster.grading``). The
  model has no 80% interval in this phase, so its hits use the baseline-only rule, and the
  report says so (``MODEL_HIT_RULE``).
- **Breaks (ROADMAP criterion 4).** A target or training row whose YoY pair (Q, Q-4) touches
  an applicable quarter-range break (Eternal's Blinkit inventory switch) is excluded from
  scoring and from every training set, and the break id is recorded. A pair counts as
  touching when a side lies inside the range or the pair straddles it (``breaks_touching``).
- **Audit.** Every graded fold records ``input_max_available_at``: the latest
  ``available_at`` of every observation behind its baseline, training features, training
  labels and target features. ``leakage_violations`` lists each fold where that is not
  strictly before the fold instant.

Isolation: this module reads only through readers made by the injected ``reader_factory``
(no engine, no SQL), never reads the clock, and never imports the ledger writer, the lock, the
official-call or the rules modules. Nothing here writes anywhere: results are returned as a
``BacktestReport`` labelled ``BACKTEST``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Final, NamedTuple, Protocol

from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.calendar.reveal import earliest_plausible_reveal
from calledit_data.pit.reader import Observation, PointInTimeReader, TiedVintageError

from nowcaster.baseline import BaselineRefusal, BaselineResult, compute_baseline
from nowcaster.features import FeatureRow, breaks_touching, build_features
from nowcaster.grading import Grade, grade
from nowcaster.splits import Fold, expanding_window_folds
from nowcaster.universe import Break, Company

LABEL: Final = "BACKTEST"

# Trigger A of the final pre-reveal lock fires 138h43m before each company's earliest plausible
# reveal (docs/OPERATIONS.md, .github/workflows/final-lock-a.yml). The backtest builds every
# fold at the same offset, so a backtest call sees exactly as much of the quarter as the live
# official call will (P-07, LEAK-05). tests/backtest/test_harness.py pins the equality.
FINAL_LOCK_LEAD: Final = timedelta(hours=138, minutes=43)
# Trigger B (final-lock-b.yml) fires 96h13m before the earliest plausible reveal; the official
# call is the last valid lock, usually this one. Used only for the side-by-side report variant.
TRIGGER_B_LEAD: Final = timedelta(hours=96, minutes=13)

DATA_KINDS: tuple[str, ...] = ("SYNTHETIC", "REAL")
MODEL_HIT_RULE: Final = (
    "baseline-only rule: CALLED IT when |error| <= 3% against the first-reported actual; "
    "the model has no 80% interval in this phase (P-08)"
)
BASELINE_DIRECTIONAL: Final = "N/A"

REASON_NO_ACTUAL: Final = "no_actual_at_horizon"
REASON_ACTUAL_BEFORE_LOCK: Final = "actual_public_before_lock"
REASON_NO_FOLD: Final = "fewer_than_min_train_rows"
REASON_INSUFFICIENT_TRAINING: Final = "insufficient_training_rows"
EXCLUDED_PREFIX: Final = "excluded:"

_CENT = Decimal("0.01")
_JOIN = "|"


class BacktestError(ValueError):
    """The harness was configured wrongly or a reader broke its contract."""


def lock_instant(
    company: Company, quarter: FiscalQuarter, lead: timedelta = FINAL_LOCK_LEAD
) -> datetime:
    """The live final-lock instant for ``quarter``: earliest plausible reveal - 138h43m (UTC).

    ``lead`` defaults to trigger A (138h43m). The report's side-by-side variant passes the
    trigger-B lead (96h13m, ``TRIGGER_B_LEAD``); nothing else does.
    """
    return earliest_plausible_reveal(quarter, company.reveal_offset_days) - lead


def _revenue_key(ticker: str) -> str:
    return f"rev.consolidated.{ticker}"


@dataclass(frozen=True)
class TrainingRow:
    """One training row of a fold: features at its own lock, label read at the fold instant."""

    ticker: str
    fiscal_quarter: FiscalQuarter
    features_as_of: datetime
    features: FeatureRow
    growth: Decimal
    label_obs: tuple[Observation, Observation]  # rev(q), rev(q-4) as known at the fold instant


class GrowthPrediction(NamedTuple):
    growth: Decimal
    metadata: Mapping[str, str]


class GrowthModel(Protocol):
    """A model that predicts YoY revenue growth for one target from a fold's training rows.

    ``fit_predict`` must fit on ``train_rows`` only, inside the call, and return the predicted
    growth as a ``Decimal`` plus a metadata mapping (hyperparameters, notes).
    """

    name: str

    def fit_predict(
        self, train_rows: Sequence[TrainingRow], target_features: FeatureRow
    ) -> GrowthPrediction: ...


@dataclass(frozen=True)
class ModelResult:
    name: str
    growth: Decimal
    point: Decimal
    grade: Grade
    beat_baseline: bool
    direction_correct: bool | None
    metadata: Mapping[str, str]


@dataclass(frozen=True)
class BacktestRow:
    """One graded target. ``label`` is always ``BACKTEST``; this is never a ledger record."""

    label: str
    data_kind: str
    ticker: str
    fiscal_quarter: str
    as_of: datetime
    actual: Decimal
    actual_obs_id: int
    actual_available_at: datetime
    baseline_point: Decimal
    baseline_method: str
    baseline_grade: Grade
    model: ModelResult | None
    model_reason: str | None
    n_train: int


@dataclass(frozen=True)
class SkippedTarget:
    """A target that was not graded, with the reason. Never counted in any metric."""

    label: str
    data_kind: str
    ticker: str
    fiscal_quarter: str
    as_of: datetime
    reason: str
    detail: str


@dataclass(frozen=True)
class FoldAudit:
    """What fed one graded fold, for the leakage check."""

    ticker: str
    fiscal_quarter: str
    as_of: datetime
    train: tuple[tuple[str, str], ...]
    training: tuple[TrainingRow, ...]
    dropped_missing_label: int
    excluded: tuple[tuple[str, str, str], ...]  # (ticker, quarter, break ids)
    input_max_available_at: datetime | None

    @property
    def n_train(self) -> int:
        return len(self.training)


@dataclass(frozen=True)
class Metrics:
    """``hit_rate`` and ``mape`` are exact Decimal fractions (0.0123 is 1.23%); None when n=0."""

    n: int
    hits: int
    hit_rate: Decimal | None
    mape: Decimal | None


@dataclass(frozen=True)
class Summary:
    baseline: Metrics
    model: Metrics | None
    head_to_head_folds: int
    head_to_head_beats: int
    directional_defined: int
    directional_correct: int
    directional_accuracy: Decimal | None
    baseline_directional: str = BASELINE_DIRECTIONAL


@dataclass(frozen=True)
class BacktestReport:
    label: str
    data_kind: str
    horizon: datetime
    min_train: int
    model_name: str | None
    model_hit_rule: str
    rows: tuple[BacktestRow, ...]
    skipped: tuple[SkippedTarget, ...]
    folds: tuple[FoldAudit, ...]
    by_company: Mapping[str, Summary]
    overall: Summary


def _ratio(numerator: int | Decimal, denominator: int) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_EVEN
        return Decimal(numerator) / Decimal(denominator)


def metrics_for(grades: Sequence[Grade]) -> Metrics:
    """n, hits, hit rate and mean absolute percentage error (as a fraction) over ``grades``."""
    n = len(grades)
    hits = sum(1 for g in grades if g.called_it)
    if n == 0:
        return Metrics(n=0, hits=0, hit_rate=None, mape=None)
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_EVEN
        total = sum((g.abs_error for g in grades), Decimal(0))
    return Metrics(n=n, hits=hits, hit_rate=_ratio(hits, n), mape=_ratio(total, n))


def summarise(rows: Sequence[BacktestRow], with_model: bool) -> Summary:
    """Baseline and model metrics, head-to-head and directional accuracy over ``rows``."""
    modelled = [r.model for r in rows if r.model is not None]
    defined = [m.direction_correct for m in modelled if m.direction_correct is not None]
    correct = sum(1 for d in defined if d)
    return Summary(
        baseline=metrics_for([r.baseline_grade for r in rows]),
        model=metrics_for([m.grade for m in modelled]) if with_model else None,
        head_to_head_folds=len(modelled),
        head_to_head_beats=sum(1 for m in modelled if m.beat_baseline),
        directional_defined=len(defined),
        directional_correct=correct,
        directional_accuracy=_ratio(correct, len(defined)) if defined else None,
    )


def leakage_violations(report: BacktestReport) -> tuple[FoldAudit, ...]:
    """Every fold that used an input not strictly before its fold instant."""
    return tuple(
        fold
        for fold in report.folds
        if fold.input_max_available_at is not None and not fold.input_max_available_at < fold.as_of
    )


def _sign(value: Decimal) -> int:
    return (value > 0) - (value < 0)


def _direction_correct(model: Decimal, baseline: Decimal, actual: Decimal) -> bool | None:
    """Sign of (model - baseline) equals sign of (actual - baseline); None if either is zero."""
    predicted, realised = _sign(model - baseline), _sign(actual - baseline)
    if predicted == 0 or realised == 0:
        return None
    return predicted == realised


def _require_utc(value: object, name: str) -> datetime:
    if not isinstance(value, datetime):
        raise BacktestError(f"{name} must be a datetime (got {type(value).__name__})")
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise BacktestError(f"{name} must be tz-aware UTC")
    return value


def _decimal_series(rows: tuple[Observation, ...]) -> dict[date, Observation]:
    for obs in rows:
        if type(obs.value) is not Decimal:
            raise TypeError(
                f"{obs.series_key} {obs.period_date.isoformat()}: value must be a Decimal "
                f"(got {type(obs.value).__name__})"
            )
    return {obs.period_date: obs for obs in rows}


def _max(instants: list[datetime]) -> datetime | None:
    return max(instants) if instants else None


class WalkForward:
    """The walk-forward harness. ``run()`` returns a ``BacktestReport`` labelled BACKTEST.

    ``reader_factory(as_of)`` must return a backtest-mode ``PointInTimeReader`` at exactly
    ``as_of``. ``horizon`` is the instant the backtest is evaluated at: targets are the
    quarters whose revenue is known then, plus every quarter whose lock instant has passed by
    then (those without an actual are listed as skipped). The harness never takes an engine
    and never reads the clock.

    Reads go through two hooks, ``_reader(as_of)`` for baseline inputs, features and actuals,
    and ``_label_reader(as_of)`` for training labels; both are ``reader_factory(as_of)`` here.
    """

    def __init__(
        self,
        companies: Sequence[Company],
        breaks: Sequence[Break],
        reader_factory: Callable[[datetime], PointInTimeReader],
        horizon: datetime,
        data_kind: str,
        model: GrowthModel | None = None,
        min_train: int = 4,
        lead: timedelta = FINAL_LOCK_LEAD,
    ) -> None:
        if data_kind not in DATA_KINDS:
            raise BacktestError(f"data_kind must be one of {', '.join(DATA_KINDS)}")
        if type(min_train) is not int or min_train < 1:
            raise BacktestError(f"min_train must be an int >= 1 (got {min_train!r})")
        tickers = [c.ticker for c in companies]
        if not tickers or len(set(tickers)) != len(tickers):
            raise BacktestError("companies must be a non-empty list of distinct tickers")
        self.companies: tuple[Company, ...] = tuple(companies)
        self.breaks: tuple[Break, ...] = tuple(breaks)
        self.reader_factory = reader_factory
        self.horizon = _require_utc(horizon, "horizon")
        self.data_kind = data_kind
        self.model = model
        self.min_train = min_train
        self.lead = lead
        self._by_ticker = {c.ticker: c for c in self.companies}
        self._ranges = tuple(b for b in self.breaks if b.kind == "quarter_range")
        self._feature_cache: dict[tuple[str, FiscalQuarter, datetime], FeatureRow] = {}

    # --- read hooks ----------------------------------------------------------------------

    def _open(self, as_of: datetime) -> PointInTimeReader:
        reader = self.reader_factory(as_of)
        if not isinstance(reader, PointInTimeReader):
            raise BacktestError("reader_factory must return a PointInTimeReader")
        if reader.mode != "backtest":
            raise BacktestError(f"reader_factory must return backtest-mode readers ({reader.mode})")
        if reader.as_of != as_of:
            raise BacktestError("reader_factory returned a reader at a different as_of")
        return reader

    def _reader(self, as_of: datetime) -> PointInTimeReader:
        return self._open(as_of)

    def _label_reader(self, as_of: datetime) -> PointInTimeReader:
        return self._open(as_of)

    # --- pieces --------------------------------------------------------------------------

    def _excluded_by(self, ticker: str, quarter: FiscalQuarter) -> tuple[str, ...]:
        return breaks_touching(ticker, quarter, self._ranges)

    def _features(self, company: Company, quarter: FiscalQuarter, as_of: datetime) -> FeatureRow:
        key = (company.ticker, quarter, as_of)
        cached = self._feature_cache.get(key)
        if cached is None:
            cached = build_features(company, quarter, self._reader(as_of), self.breaks)
            self._feature_cache[key] = cached
        return cached

    def _first_reports(self) -> dict[tuple[str, FiscalQuarter], Observation]:
        """The first-reported revenue of every quarter known at the horizon.

        Read the period at the horizon, then re-read it at that row's ``available_at`` until
        no strictly older vintage remains.
        """
        found: dict[tuple[str, FiscalQuarter], Observation] = {}
        for company in self.companies:
            key = _revenue_key(company.ticker)
            reads: dict[datetime, dict[date, Observation]] = {}

            def at(as_of: datetime, key: str = key, reads: dict = reads) -> dict:
                if as_of not in reads:
                    reads[as_of] = _decimal_series(self._reader(as_of).series(key))
                return reads[as_of]

            for period, latest in sorted(at(self.horizon).items()):
                quarter = FiscalQuarter.containing(period)
                if quarter.end != period:
                    continue  # not a quarter-end row; never a revenue target
                current = latest
                while True:
                    older = at(current.available_at).get(period)
                    if older is None or not older.available_at < current.available_at:
                        break
                    current = older
                found[(company.ticker, quarter)] = current
        return found

    def _targets(
        self, first: Mapping[tuple[str, FiscalQuarter], Observation]
    ) -> set[tuple[str, FiscalQuarter]]:
        targets = set(first)
        for company in self.companies:
            known = sorted(q for t, q in first if t == company.ticker)
            if not known:
                continue
            quarter = known[0]
            while lock_instant(company, quarter, self.lead) < self.horizon:
                targets.add((company.ticker, quarter))
                quarter = quarter.shift(1)
        return targets

    def _training_rows(
        self, fold: Fold
    ) -> tuple[list[TrainingRow], int, list[tuple[str, str, str]], list[datetime]]:
        labels: dict[str, dict[date, Observation] | None] = {}
        for ticker in sorted({t for t, _ in fold.train}):
            try:
                labels[ticker] = _decimal_series(
                    self._label_reader(fold.as_of).series(_revenue_key(ticker))
                )
            except TiedVintageError:
                labels[ticker] = None
        rows: list[TrainingRow] = []
        dropped = 0
        excluded: list[tuple[str, str, str]] = []
        used: list[datetime] = []
        for ticker, quarter in fold.train:
            ids = self._excluded_by(ticker, quarter)
            if ids:
                excluded.append((ticker, quarter.label, _JOIN.join(ids)))
                continue
            series = labels[ticker] or {}
            current = series.get(quarter.end)
            base = series.get(quarter.shift(-4).end)
            if current is None or base is None or base.value <= 0:
                dropped += 1
                continue
            with localcontext() as ctx:
                ctx.prec = 28
                ctx.rounding = ROUND_HALF_EVEN
                growth = current.value / base.value - 1
            company = self._by_ticker[ticker]
            own = lock_instant(company, quarter, self.lead)
            features = self._features(company, quarter, own)
            rows.append(
                TrainingRow(
                    ticker=ticker,
                    fiscal_quarter=quarter,
                    features_as_of=own,
                    features=features,
                    growth=growth,
                    label_obs=(current, base),
                )
            )
            used += [current.available_at, base.available_at]
            if features.max_input_available_at is not None:
                used.append(features.max_input_available_at)
        return rows, dropped, excluded, used

    # --- the run -------------------------------------------------------------------------

    def run(self) -> BacktestReport:
        self._feature_cache = {}
        first = self._first_reports()
        targets = self._targets(first)

        def reveal(ticker: str, quarter: FiscalQuarter) -> datetime:
            return lock_instant(self._by_ticker[ticker], quarter, self.lead)

        def label(ticker: str, quarter: FiscalQuarter) -> datetime | None:
            obs = first.get((ticker, quarter))
            return None if obs is None else obs.available_at

        folds = {
            f.target: f for f in expanding_window_folds(targets, reveal, label, self.min_train)
        }
        rows: list[BacktestRow] = []
        skipped: list[SkippedTarget] = []
        audits: list[FoldAudit] = []

        for ticker, quarter in sorted(targets, key=lambda r: (reveal(*r), r[0], r[1])):
            company = self._by_ticker[ticker]
            as_of = reveal(ticker, quarter)

            actual = first.get((ticker, quarter))
            if actual is None:
                skipped.append(
                    self._skipped(
                        ticker,
                        quarter,
                        as_of,
                        REASON_NO_ACTUAL,
                        f"no revenue known at {self.horizon.isoformat()}",
                    )
                )
                continue
            if not as_of < actual.available_at:
                skipped.append(
                    self._skipped(
                        ticker,
                        quarter,
                        as_of,
                        REASON_ACTUAL_BEFORE_LOCK,
                        actual.available_at.isoformat(),
                    )
                )
                continue
            baseline = compute_baseline(company, quarter, self._reader(as_of), self.breaks)
            if isinstance(baseline, BaselineRefusal):
                skipped.append(
                    self._skipped(
                        ticker,
                        quarter,
                        as_of,
                        baseline.reason_code,
                        _JOIN.join(baseline.missing_quarters),
                    )
                )
                continue
            ids = self._excluded_by(ticker, quarter)
            if ids:
                skipped.append(
                    self._skipped(
                        ticker,
                        quarter,
                        as_of,
                        EXCLUDED_PREFIX + _JOIN.join(ids),
                        f"yoy pair {quarter.label}/{quarter.shift(-4).label} touches the break",
                    )
                )
                continue
            fold = folds.get((ticker, quarter))
            if fold is None:
                skipped.append(
                    self._skipped(
                        ticker, quarter, as_of, REASON_NO_FOLD, f"min_train={self.min_train}"
                    )
                )
                continue

            baseline_grade = grade(baseline.point, actual.value)
            used = [obs.available_at for obs in baseline.inputs]
            training: list[TrainingRow] = []
            dropped = 0
            excluded: list[tuple[str, str, str]] = []
            model_result: ModelResult | None = None
            model_reason: str | None = None
            if self.model is not None:
                training, dropped, excluded, train_used = self._training_rows(fold)
                used += train_used
                target_features = self._features(company, quarter, fold.as_of)
                if target_features.max_input_available_at is not None:
                    used.append(target_features.max_input_available_at)
                if len(training) < self.min_train:
                    model_reason = REASON_INSUFFICIENT_TRAINING
                else:
                    model_result = self._model_result(
                        tuple(training), target_features, baseline, actual.value, baseline_grade
                    )
            audits.append(
                FoldAudit(
                    ticker=ticker,
                    fiscal_quarter=quarter.label,
                    as_of=fold.as_of,
                    train=tuple((t, q.label) for t, q in fold.train),
                    training=tuple(training),
                    dropped_missing_label=dropped,
                    excluded=tuple(excluded),
                    input_max_available_at=_max(used),
                )
            )
            rows.append(
                BacktestRow(
                    label=LABEL,
                    data_kind=self.data_kind,
                    ticker=ticker,
                    fiscal_quarter=quarter.label,
                    as_of=fold.as_of,
                    actual=actual.value,
                    actual_obs_id=actual.obs_id,
                    actual_available_at=actual.available_at,
                    baseline_point=baseline.point,
                    baseline_method=baseline.method,
                    baseline_grade=baseline_grade,
                    model=model_result,
                    model_reason=model_reason,
                    n_train=len(training),
                )
            )

        with_model = self.model is not None
        by_company = {
            c.ticker: summarise([r for r in rows if r.ticker == c.ticker], with_model)
            for c in sorted(self.companies, key=lambda c: c.ticker)
        }
        return BacktestReport(
            label=LABEL,
            data_kind=self.data_kind,
            horizon=self.horizon,
            min_train=self.min_train,
            model_name=None if self.model is None else self.model.name,
            model_hit_rule=MODEL_HIT_RULE,
            rows=tuple(rows),
            skipped=tuple(skipped),
            folds=tuple(audits),
            by_company=by_company,
            overall=summarise(rows, with_model),
        )

    def _skipped(
        self, ticker: str, quarter: FiscalQuarter, as_of: datetime, reason: str, detail: str
    ) -> SkippedTarget:
        return SkippedTarget(
            label=LABEL,
            data_kind=self.data_kind,
            ticker=ticker,
            fiscal_quarter=quarter.label,
            as_of=as_of,
            reason=reason,
            detail=detail,
        )

    def _model_result(
        self,
        training: tuple[TrainingRow, ...],
        target_features: FeatureRow,
        baseline: BaselineResult,
        actual: Decimal,
        baseline_grade: Grade,
    ) -> ModelResult:
        assert self.model is not None
        prediction = self.model.fit_predict(training, target_features)
        growth = prediction.growth
        if type(growth) is not Decimal or not growth.is_finite():
            raise TypeError(f"{self.model.name}: predicted growth must be a finite Decimal")
        sqly_end = FiscalQuarter.parse(baseline.sqly_quarter).end
        sqly = next(obs.value for obs in baseline.inputs if obs.period_date == sqly_end)
        with localcontext() as ctx:
            ctx.prec = 28
            ctx.rounding = ROUND_HALF_EVEN
            point = (sqly * (1 + growth)).quantize(_CENT, rounding=ROUND_HALF_EVEN)
        model_grade = grade(point, actual)
        return ModelResult(
            name=self.model.name,
            growth=growth,
            point=point,
            grade=model_grade,
            beat_baseline=model_grade.abs_error < baseline_grade.abs_error,
            direction_correct=_direction_correct(point, baseline.point, actual),
            metadata=dict(prediction.metadata),
        )


__all__ = [
    "BASELINE_DIRECTIONAL",
    "DATA_KINDS",
    "EXCLUDED_PREFIX",
    "FINAL_LOCK_LEAD",
    "LABEL",
    "MODEL_HIT_RULE",
    "REASON_ACTUAL_BEFORE_LOCK",
    "REASON_INSUFFICIENT_TRAINING",
    "REASON_NO_ACTUAL",
    "REASON_NO_FOLD",
    "TRIGGER_B_LEAD",
    "BacktestError",
    "BacktestReport",
    "BacktestRow",
    "FoldAudit",
    "GrowthModel",
    "GrowthPrediction",
    "Metrics",
    "ModelResult",
    "SkippedTarget",
    "Summary",
    "TrainingRow",
    "WalkForward",
    "leakage_violations",
    "lock_instant",
    "metrics_for",
    "summarise",
]
