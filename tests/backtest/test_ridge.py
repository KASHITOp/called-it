"""The ridge model is fitted and tuned strictly inside each fold (P-10, T-03-15; Plan 03-04).

Pure tests use hand-built rows (tests/backtest/ridge_helpers.py) and need no store. The
determinism test of the report runs the harness on the SYNTHETIC in-memory store and the real
verified seed in the temp ``migrated_db`` store.
"""

from __future__ import annotations

import random
import statistics
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal

import pytest
import sqlalchemy as sa
from calledit_data.db.settings import get_settings
from calledit_data.pit.reader import PointInTimeReader
from calledit_data.seed.loader import SeedCompanyRules, load_seed
from nowcaster.backtest import BacktestReport, WalkForward
from nowcaster.backtest_report import (
    read_inventory,
    render_json,
    render_markdown,
)
from nowcaster.ridge import ALPHAS, RidgeGrowthModel

from nowcaster import ridge
from tests.backtest.ridge_helpers import (
    feature_row,
    linear_rows,
    small_synthetic_report,
    training_row,
)
from tests.backtest.synthetic_helpers import universe
from tests.conftest import REPO_ROOT

D = Decimal
REAL_SEED = REPO_ROOT / "data" / "seed" / "quarterly_revenue.csv"
NOW = datetime(2026, 12, 12, 6, 0, 0, tzinfo=UTC)


class _PrepareSpy:
    """Wraps ``ridge.prepare`` and records every training matrix it is fitted on."""

    def __init__(self) -> None:
        self.calls: list[list[list[float]]] = []
        self.results: list[ridge.Prepared] = []
        self._real = ridge.prepare

    def __call__(self, matrix: Sequence[Sequence[float]]) -> ridge.Prepared:
        self.calls.append([list(v) for v in matrix])
        out = self._real(matrix)
        self.results.append(out)
        return out


# --- Test 1: inner expanding split ----------------------------------------------------------


def test_inner_split_walks_lock_order_and_fits_prefixes(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = linear_rows(7)
    shuffled = list(rows)
    random.Random(3).shuffle(shuffled)
    spy = _PrepareSpy()
    monkeypatch.setattr(ridge, "prepare", spy)
    target = feature_row({"gst_nat_yoy": D("0.125"), "q_of_fy_2": D(0)})
    RidgeGrowthModel().fit_predict(shuffled, target)
    in_order = [ridge.feature_vector(r.features) for r in rows]
    # Inner: one preprocessing per prefix rows[:k], k = 2..n-1, shared by every alpha.
    inner = spy.calls[:-1]
    assert [len(m) for m in inner] == [2, 3, 4, 5, 6]
    for k, matrix in zip(range(2, 7), inner, strict=True):
        assert matrix == in_order[:k]
    # Final: fit_ridge prepares the full fold once (to list the features it keeps).
    assert spy.calls[-1] == in_order


def test_lowest_inner_mae_wins() -> None:
    rows = linear_rows(10)
    target = feature_row({"gst_nat_yoy": D("0.125"), "q_of_fy_2": D(0)})
    meta = RidgeGrowthModel().fit_predict(rows, target).metadata
    maes = {a: D(meta[f"inner_mae_alpha_{ridge.alpha_str(a)}"]) for a in ALPHAS}
    assert meta["alpha"] == "0.1"
    assert maes[0.1] == min(maes.values())
    assert maes[0.1] < maes[100]
    assert meta["inner_scored"] == "8"


def test_an_exact_tie_goes_to_the_larger_alpha() -> None:
    # A constant label: every alpha predicts it exactly (coefficients 0, intercept 0.25).
    rows = [
        training_row(i, {"gst_nat_yoy": D(i) / D(8), "q_of_fy_2": D(i % 2)}, D("0.25"))
        for i in range(6)
    ]
    target = feature_row({"gst_nat_yoy": D("0.5"), "q_of_fy_2": D(1)})
    prediction = RidgeGrowthModel().fit_predict(rows, target)
    maes = {prediction.metadata[f"inner_mae_alpha_{ridge.alpha_str(a)}"] for a in ALPHAS}
    assert len(maes) == 1, "the crafted fold must tie exactly"
    assert prediction.metadata["alpha"] == "100"
    assert prediction.growth == D("0.25")


def test_select_alpha_tie_rule_directly() -> None:
    matrix = [[float(i), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0] for i in range(5)]
    growths = [D("0.5")] * 5
    choice = ridge.select_alpha(matrix, growths, (1.0, 0.1, 100.0, 10.0))
    assert choice.alpha == 100.0
    assert choice.inner_scored == 3


def test_fewer_than_three_rows_uses_the_largest_alpha() -> None:
    rows = linear_rows(2)
    meta = RidgeGrowthModel().fit_predict(rows, feature_row({"gst_nat_yoy": D(0)})).metadata
    assert meta["alpha"] == "100"
    assert meta["inner_scored"] == "0"
    assert all(meta[f"inner_mae_alpha_{ridge.alpha_str(a)}"] == "none" for a in ALPHAS)


# --- Test 2: empty features are dropped, never zero-filled ----------------------------------


def test_empty_features_are_dropped_and_never_filled_with_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        training_row(
            i,
            {
                "gst_nat_yoy": D(i) / D(4) + D(1),
                # partly missing: imputed with the median of the observed values, never 0
                "gst_state_yoy": None if i % 3 == 0 else D(i) / D(2) + D(3),
                "trends_yoy": None,  # missing in every training row: dropped
                "q_of_fy_2": D(i % 2),
            },
            D(i) / D(16),
        )
        for i in range(6)
    ]
    spy = _PrepareSpy()
    monkeypatch.setattr(ridge, "prepare", spy)
    target = feature_row({"gst_nat_yoy": D(2), "trends_yoy": D("0.9"), "q_of_fy_2": D(1)})
    meta = RidgeGrowthModel().fit_predict(rows, target).metadata
    dropped = meta["features_dropped"].split("|")
    used = meta["features_used"].split("|")
    assert "trends_yoy" in dropped and "trends_yoy" not in used
    assert used == ["gst_nat_yoy", "gst_state_yoy", "q_of_fy_2"]
    final = spy.results[-1]
    assert final.imputer.keep_empty_features is False
    assert len(final.imputer.statistics_) == len(used)
    observed = [float(D(i) / D(2) + D(3)) for i in range(6) if i % 3 != 0]
    assert final.imputer.statistics_[1] == statistics.median(observed)
    assert 0.0 not in list(final.imputer.statistics_)
    assert ridge.make_pipeline(1.0).named_steps["impute"].keep_empty_features is False


def test_a_fold_where_every_feature_is_missing_refuses() -> None:
    with pytest.raises(ValueError, match="every feature is missing"):
        ridge.prepare([[float("nan")] * 7, [float("nan")] * 7])


# --- Test 3: statistics come from the training rows only ------------------------------------


def test_imputation_and_scaling_never_see_the_target(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [
        training_row(
            i,
            {
                "gst_nat_yoy": None if i == 2 else D(i) / D(8),
                "q_of_fy_2": D(i % 2),
                "q_of_fy_3": D((i + 1) % 2),
            },
            D(i) / D(32),
        )
        for i in range(8)
    ]
    fitted: list[ridge.RidgeFit] = []
    real_fit = ridge.fit_ridge

    def spy(matrix, labels, alpha):  # type: ignore[no-untyped-def]
        out = real_fit(matrix, labels, alpha)
        fitted.append(out)
        return out

    monkeypatch.setattr(ridge, "fit_ridge", spy)
    model = RidgeGrowthModel()
    targets = [
        feature_row({"gst_nat_yoy": D("0.1"), "q_of_fy_2": D(0), "q_of_fy_3": D(1)}),
        feature_row({"gst_nat_yoy": D(500), "q_of_fy_2": D(1), "q_of_fy_3": D(0)}),
        feature_row({"gst_nat_yoy": None, "q_of_fy_2": None, "q_of_fy_3": None}),
    ]
    for target in targets:
        model.fit_predict(rows, target)
    stats = []
    for fit in fitted:
        steps = fit.pipeline.named_steps
        stats.append(
            (
                fit.alpha,
                list(steps["impute"].statistics_),
                list(steps["scale"].mean_),
                list(steps["scale"].scale_),
                list(steps["ridge"].coef_),
            )
        )
    assert stats[0] == stats[1] == stats[2]
    observed = [float(D(i) / D(8)) for i in range(8) if i != 2]
    assert stats[0][1][0] == statistics.median(observed)


# --- Test 4: determinism --------------------------------------------------------------------


def test_same_inputs_same_alpha_and_growth() -> None:
    rows = linear_rows(9)
    target = feature_row({"gst_nat_yoy": D("0.375"), "q_of_fy_2": D(1)})
    first = RidgeGrowthModel().fit_predict(rows, target)
    second = RidgeGrowthModel().fit_predict(list(reversed(rows)), target)
    assert first.growth == second.growth
    assert dict(first.metadata) == dict(second.metadata)


def _real_report(engine: sa.Engine) -> tuple[BacktestReport, object]:
    u = universe()
    rules = {
        c.ticker: SeedCompanyRules(isin=c.isin, has_business_update=c.has_business_update)
        for c in u.companies
    }
    loaded = load_seed(
        engine, REAL_SEED, rules, get_settings(), now=NOW, dry_run=False, require_verified=True
    )
    assert loaded.ok, loaded.errors

    def make(as_of: datetime) -> PointInTimeReader:
        return PointInTimeReader(engine, as_of, "backtest")

    report = WalkForward(u.enabled(), u.breaks, make, NOW, "REAL", model=RidgeGrowthModel()).run()
    return report, read_inventory(u.enabled(), make(NOW))


def test_same_inputs_same_report_bytes(migrated_db: sa.Engine) -> None:
    real, inventory = _real_report(migrated_db)
    first = small_synthetic_report()
    second = small_synthetic_report()
    assert first.rows, "the SYNTHETIC fixture must grade rows"
    assert [r.model.metadata["alpha"] for r in first.rows if r.model] == [
        r.model.metadata["alpha"] for r in second.rows if r.model
    ]
    assert render_markdown(real, first, inventory) == render_markdown(real, second, inventory)
    assert render_json(real, first, inventory) == render_json(real, second, inventory)
