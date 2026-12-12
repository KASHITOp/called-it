"""Ridge growth model for the walk-forward backtest ONLY (P-10). Never used by a lock.

This module is imported by ``nowcast backtest`` inside the command function and by tests. It is
not imported by ``nowcaster.lock``, ``nowcaster.official``, the ``predict`` command or any
workflow, so scikit-learn is never loaded on the path that writes the ledger
(tests/backtest/test_isolation.py proves this in a fresh interpreter).

The model, per fold and inside ``fit_predict`` only:

- Columns are ``FEATURE_NAMES`` in that order. A ``Decimal`` value becomes a float only here,
  at the scikit-learn boundary; a missing value becomes NaN.
- A feature with no value in any of the fold's training rows is dropped before the pipeline
  and listed in the metadata. Nothing is ever filled with 0.
- ``Pipeline(SimpleImputer(median, keep_empty_features=False), StandardScaler, Ridge(alpha))``
  is fitted on the training rows only, so the medians, means and scales never see the target.
- alpha is chosen from ``ALPHAS`` by an inner expanding split over the fold's training rows in
  lock order: for k = 2..n-1, fit on rows[:k] and score row k; the alpha with the lowest mean
  absolute error wins, and a tie goes to the larger alpha. With fewer than three training rows
  there is nothing to score, and the largest alpha (the strongest shrinkage) is used.
- The predicted growth comes back as ``Decimal(repr(float))``.

Nothing survives between calls: every fit, including the alpha choice, happens inside
``fit_predict`` on the rows it is given.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Any, Final

from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from nowcaster.backtest import GrowthPrediction, TrainingRow
from nowcaster.features import FEATURE_NAMES, FeatureRow

MODEL_NAME: Final = "ridge"
ALPHAS: tuple[float, ...] = (0.1, 1, 10, 100)
SELECTION_RULE: Final = "inner expanding split, mean absolute error, tie to the larger alpha"
_NONE: Final = "none"
_JOIN: Final = "|"


def alpha_str(alpha: float) -> str:
    """``0.1``, ``1``, ``10``, ``100``: the shortest plain decimal for an alpha."""
    return format(Decimal(repr(float(alpha))).normalize(), "f")


def feature_vector(row: FeatureRow) -> list[float]:
    """One row in ``FEATURE_NAMES`` order; a missing feature is NaN (the float boundary)."""
    out: list[float] = []
    for name in FEATURE_NAMES:
        value = row.get(name).value
        out.append(math.nan if value is None else float(value))
    return out


def empty_features(matrix: Sequence[Sequence[float]]) -> tuple[str, ...]:
    """Features with no non-missing value in ``matrix`` (columns in FEATURE_NAMES order)."""
    return tuple(
        name
        for j, name in enumerate(FEATURE_NAMES)
        if all(math.isnan(vector[j]) for vector in matrix)
    )


def make_pipeline(alpha: float) -> Pipeline:
    return Pipeline(
        [
            ("impute", SimpleImputer(strategy="median", keep_empty_features=False)),
            ("scale", StandardScaler()),
            ("ridge", Ridge(alpha=alpha)),
        ]
    )


def _columns(matrix: Sequence[Sequence[float]], features: Sequence[str]) -> list[list[float]]:
    keep = [FEATURE_NAMES.index(name) for name in features]
    return [[vector[j] for j in keep] for vector in matrix]


@dataclass(frozen=True)
class Prepared:
    """The imputer and scaler fitted on one set of training rows (alpha-independent)."""

    features_used: tuple[str, ...]
    features_dropped: tuple[str, ...]
    imputer: SimpleImputer
    scaler: StandardScaler
    transformed: Any  # the scaled training matrix the ridge step is fitted on


def prepare(matrix: Sequence[Sequence[float]]) -> Prepared:
    """Drop the features empty in ``matrix``, then fit the imputer and scaler on it only.

    These are exactly the first two steps of ``make_pipeline``, fitted the way
    ``Pipeline.fit`` fits them (``fit_transform`` in order), so the inner split can fit the
    preprocessing once per training prefix and reuse it for every candidate alpha.
    """
    if not matrix:
        raise ValueError("prepare needs at least one training row")
    dropped = empty_features(matrix)
    used = tuple(name for name in FEATURE_NAMES if name not in dropped)
    if not used:
        raise ValueError("every feature is missing in the training rows")
    imputer = SimpleImputer(strategy="median", keep_empty_features=False)
    scaler = StandardScaler()
    transformed = scaler.fit_transform(imputer.fit_transform(_columns(matrix, used)))
    return Prepared(used, dropped, imputer, scaler, transformed)


def _ridge_on(prepared: Prepared, labels: Sequence[float], alpha: float) -> Ridge:
    return Ridge(alpha=alpha).fit(prepared.transformed, list(labels))


def _transform(prepared: Prepared, vector: Sequence[float]) -> Any:
    """One row through the fitted imputer and scaler (fitted on the training prefix only)."""
    row = _columns([vector], prepared.features_used)
    return prepared.scaler.transform(prepared.imputer.transform(row))


@dataclass(frozen=True)
class RidgeFit:
    """The full pipeline fitted on one set of training rows, with the columns it uses."""

    alpha: float
    pipeline: Pipeline
    features_used: tuple[str, ...]
    features_dropped: tuple[str, ...]

    def predict(self, vector: Sequence[float]) -> float:
        return float(self.pipeline.predict(_columns([vector], self.features_used))[0])


def fit_ridge(matrix: Sequence[Sequence[float]], labels: Sequence[float], alpha: float) -> RidgeFit:
    """Fit ``make_pipeline(alpha)`` on ``matrix``/``labels`` only, minus the empty features."""
    if not matrix or len(matrix) != len(labels):
        raise ValueError("fit_ridge needs one label per training row and at least one row")
    prepared = prepare(matrix)
    pipeline = make_pipeline(alpha)
    pipeline.fit(_columns(matrix, prepared.features_used), list(labels))
    return RidgeFit(
        alpha=alpha,
        pipeline=pipeline,
        features_used=prepared.features_used,
        features_dropped=prepared.features_dropped,
    )


def _ordered(rows: Sequence[TrainingRow]) -> list[TrainingRow]:
    """Training rows in lock order (their own lock instant, then ticker and quarter)."""
    return sorted(rows, key=lambda r: (r.features_as_of, r.ticker, r.fiscal_quarter))


def _to_decimal(value: float) -> Decimal:
    if not math.isfinite(value):
        raise ValueError("ridge produced a non-finite prediction")
    return Decimal(repr(value))


@dataclass(frozen=True)
class AlphaChoice:
    """The alpha picked for one fold and the inner mean absolute error of every candidate."""

    alpha: float
    inner_mae: Mapping[float, Decimal | None]
    inner_scored: int


def _mean(errors: Sequence[Decimal]) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_EVEN
        return sum(errors, Decimal(0)) / len(errors)


def inner_mae(
    matrix: Sequence[Sequence[float]], growths: Sequence[Decimal], alphas: Sequence[float]
) -> tuple[dict[float, Decimal | None], int]:
    """Per alpha, the mean absolute error of fitting rows[:k] and scoring row k, k = 2..n-1.

    Rows must already be in lock order. The imputer and scaler are fitted on rows[:k] only,
    once per k, and shared by every alpha. Returns the MAE per alpha (None when nothing could
    be scored) and the number of scored rows.
    """
    labels = [float(g) for g in growths]
    errors: dict[float, list[Decimal]] = {alpha: [] for alpha in alphas}
    for k in range(2, len(matrix)):
        prepared = prepare(matrix[:k])
        scored_row = _transform(prepared, matrix[k])
        for alpha in alphas:
            ridge = _ridge_on(prepared, labels[:k], alpha)
            predicted = _to_decimal(float(ridge.predict(scored_row)[0]))
            with localcontext() as ctx:
                ctx.prec = 28
                ctx.rounding = ROUND_HALF_EVEN
                errors[alpha].append(abs(predicted - growths[k]))
    scored = max(0, len(matrix) - 2)
    return {a: (_mean(e) if e else None) for a, e in errors.items()}, scored


def select_alpha(
    matrix: Sequence[Sequence[float]], growths: Sequence[Decimal], alphas: Sequence[float]
) -> AlphaChoice:
    """Lowest inner MAE; an exact tie goes to the larger alpha; nothing scored -> largest alpha."""
    scores, scored = inner_mae(matrix, growths, alphas)
    ranked = [(mae, -alpha) for alpha, mae in scores.items() if mae is not None]
    chosen = max(alphas) if not ranked else -min(ranked)[1]
    return AlphaChoice(alpha=chosen, inner_mae=scores, inner_scored=scored)


class RidgeGrowthModel:
    """``GrowthModel`` for the backtest: ridge on the P-06 features, fitted inside each fold."""

    name = MODEL_NAME

    def __init__(self, alphas: Sequence[float] = ALPHAS) -> None:
        values = tuple(float(a) for a in alphas)
        if not values or any(not math.isfinite(a) or a <= 0 for a in values):
            raise ValueError("alphas must be a non-empty list of positive numbers")
        self.alphas = values

    def fit_predict(
        self, train_rows: Sequence[TrainingRow], target_features: FeatureRow
    ) -> GrowthPrediction:
        rows = _ordered(train_rows)
        matrix = [feature_vector(r.features) for r in rows]
        growths = [r.growth for r in rows]
        choice = select_alpha(matrix, growths, self.alphas)
        fit = fit_ridge(matrix, [float(g) for g in growths], choice.alpha)
        growth = _to_decimal(fit.predict(feature_vector(target_features)))
        metadata = {
            "alpha": alpha_str(fit.alpha),
            "alpha_rule": SELECTION_RULE,
            "n_train": str(len(rows)),
            "inner_scored": str(choice.inner_scored),
            "features_used": _JOIN.join(fit.features_used),
            "features_dropped": _JOIN.join(fit.features_dropped) or _NONE,
        }
        for alpha, mae in choice.inner_mae.items():
            metadata[f"inner_mae_alpha_{alpha_str(alpha)}"] = _NONE if mae is None else str(mae)
        return GrowthPrediction(growth=growth, metadata=metadata)


__all__ = [
    "ALPHAS",
    "MODEL_NAME",
    "SELECTION_RULE",
    "AlphaChoice",
    "Prepared",
    "RidgeFit",
    "RidgeGrowthModel",
    "alpha_str",
    "empty_features",
    "feature_vector",
    "fit_ridge",
    "inner_mae",
    "make_pipeline",
    "prepare",
    "select_alpha",
]
