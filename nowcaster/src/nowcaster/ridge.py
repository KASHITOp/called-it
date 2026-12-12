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
- The predicted growth comes back as ``Decimal(repr(float))``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from nowcaster.backtest import GrowthPrediction, TrainingRow
from nowcaster.features import FEATURE_NAMES, FeatureRow

MODEL_NAME: Final = "ridge"
ALPHAS: tuple[float, ...] = (0.1, 1, 10, 100)
TRACER_ALPHA: Final = 1.0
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


@dataclass(frozen=True)
class RidgeFit:
    """A pipeline fitted on one set of training rows, with the columns it uses."""

    alpha: float
    pipeline: Pipeline
    features_used: tuple[str, ...]
    features_dropped: tuple[str, ...]

    def _columns(self, matrix: Sequence[Sequence[float]]) -> list[list[float]]:
        keep = [FEATURE_NAMES.index(name) for name in self.features_used]
        return [[vector[j] for j in keep] for vector in matrix]

    def predict(self, vector: Sequence[float]) -> float:
        return float(self.pipeline.predict(self._columns([vector]))[0])


def fit_ridge(matrix: Sequence[Sequence[float]], labels: Sequence[float], alpha: float) -> RidgeFit:
    """Fit on ``matrix``/``labels`` only, after dropping the features empty in ``matrix``."""
    if not matrix or len(matrix) != len(labels):
        raise ValueError("fit_ridge needs one label per training row and at least one row")
    dropped = empty_features(matrix)
    used = tuple(name for name in FEATURE_NAMES if name not in dropped)
    if not used:
        raise ValueError("every feature is missing in the training rows")
    pipeline = make_pipeline(alpha)
    fit = RidgeFit(alpha=alpha, pipeline=pipeline, features_used=used, features_dropped=dropped)
    pipeline.fit(fit._columns(matrix), list(labels))
    return fit


def _ordered(rows: Sequence[TrainingRow]) -> list[TrainingRow]:
    """Training rows in lock order (their own lock instant, then ticker and quarter)."""
    return sorted(rows, key=lambda r: (r.features_as_of, r.ticker, r.fiscal_quarter))


def _to_decimal(value: float) -> Decimal:
    if not math.isfinite(value):
        raise ValueError("ridge produced a non-finite prediction")
    return Decimal(repr(value))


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
        labels = [float(r.growth) for r in rows]
        fit = fit_ridge(matrix, labels, TRACER_ALPHA)
        growth = _to_decimal(fit.predict(feature_vector(target_features)))
        metadata = {
            "alpha": alpha_str(fit.alpha),
            "n_train": str(len(rows)),
            "features_used": _JOIN.join(fit.features_used),
            "features_dropped": _JOIN.join(fit.features_dropped) or _NONE,
        }
        return GrowthPrediction(growth=growth, metadata=metadata)


__all__ = [
    "ALPHAS",
    "MODEL_NAME",
    "RidgeFit",
    "RidgeGrowthModel",
    "alpha_str",
    "empty_features",
    "feature_vector",
    "fit_ridge",
    "make_pipeline",
]
