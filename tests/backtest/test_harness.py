"""The walk-forward harness (BACK-01, BACK-02, LEAK-05), proven on the SYNTHETIC fixture.

Every store in this file is the temp ``migrated_db`` store. The revenue and GST in it are
SYNTHETIC (``nowcaster.synthetic``), clearly labelled and never presented as real; the one
exception is the real-seed test, which loads the canonical verified seed CSV to state the
history limit (P-13) and asserts that nothing at all can be graded from it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

import sqlalchemy as sa
from calledit_data.calendar.fiscal import FiscalQuarter
from calledit_data.calendar.reveal import earliest_plausible_reveal
from calledit_data.db.settings import get_settings
from calledit_data.pit.reader import PointInTimeReader
from calledit_data.seed.loader import SeedCompanyRules, load_seed
from calledit_data.store.writer import ObservationIn
from nowcaster.backtest import (
    FINAL_LOCK_LEAD,
    LABEL,
    REASON_INSUFFICIENT_TRAINING,
    REASON_NO_ACTUAL,
    BacktestReport,
    GrowthPrediction,
    Metrics,
    WalkForward,
    lock_instant,
    metrics_for,
    summarise,
)
from nowcaster.baseline import REASON_MISSING, BaselineResult, compute_baseline
from nowcaster.grading import grade

from tests.backtest.synthetic_helpers import (
    MeanGrowthModel,
    load_synthetic,
    plant_revenue,
    reader_factory,
    universe,
)
from tests.conftest import REPO_ROOT
from tests.scripts.test_final_lock_schedule import _triggers

D = Decimal
REAL_SEED = REPO_ROOT / "data" / "seed" / "quarterly_revenue.csv"
HORIZON = datetime(2026, 12, 12, 0, 0, 0, tzinfo=UTC)
# After the DMART (28 Dec) and TITAN (29 Dec) Q3FY27 locks, before ETERNAL's (3 Jan 2027).
LATE_HORIZON = datetime(2026, 12, 30, 0, 0, 0, tzinfo=UTC)


def _run(engine: sa.Engine, horizon: datetime = HORIZON, **kwargs: object) -> BacktestReport:
    u = universe()
    harness = WalkForward(
        u.enabled(),
        u.breaks,
        reader_factory(engine),
        horizon,
        "SYNTHETIC",
        **kwargs,  # type: ignore[arg-type]
    )
    return harness.run()


def _values(rows: tuple[ObservationIn, ...], ticker: str) -> dict[str, Decimal]:
    key = f"rev.consolidated.{ticker}"
    return {
        FiscalQuarter.containing(r.period_date).label: r.value for r in rows if r.series_key == key
    }


# --- Task 1: the tracer ------------------------------------------------------------------


def test_synthetic_run_is_labelled_backtest_and_graded(migrated_db: sa.Engine) -> None:
    rows = load_synthetic(migrated_db)
    report = _run(migrated_db)

    assert report.label == LABEL == "BACKTEST"
    assert report.data_kind == "SYNTHETIC"
    assert report.horizon == HORIZON
    assert report.rows, "the SYNTHETIC store must yield graded rows"
    assert all(r.label == LABEL and r.data_kind == "SYNTHETIC" for r in report.rows)
    assert all(s.label == LABEL and s.data_kind == "SYNTHETIC" for s in report.skipped)

    dmart = [r for r in report.rows if r.ticker == "DMART"]
    assert dmart[0].fiscal_quarter == "Q1FY24"  # the first with Q-8..Q-1 (Q1FY22..Q4FY23)
    assert {r.ticker for r in report.rows} == {"DMART", "ETERNAL", "TITAN"}

    u = universe()
    truth = {t: _values(rows, t) for t in ("DMART", "ETERNAL", "TITAN")}
    for row in report.rows:
        company = u.company(row.ticker)
        quarter = FiscalQuarter.parse(row.fiscal_quarter)
        assert row.as_of == lock_instant(company, quarter)
        assert row.actual == truth[row.ticker][row.fiscal_quarter]
        assert row.actual_available_at > row.as_of
        baseline = compute_baseline(
            company, quarter, PointInTimeReader(migrated_db, row.as_of, "backtest"), u.breaks
        )
        assert isinstance(baseline, BaselineResult)
        assert row.baseline_point == baseline.point
        assert row.baseline_grade == grade(baseline.point, row.actual)
        assert row.model is None


def test_as_of_is_the_final_lock_offset_and_skips_are_never_graded(
    migrated_db: sa.Engine,
) -> None:
    load_synthetic(migrated_db)
    report = _run(migrated_db, LATE_HORIZON)
    u = universe()

    for item in (*report.rows, *report.skipped):
        company = u.company(item.ticker)
        quarter = FiscalQuarter.parse(item.fiscal_quarter)
        expected = earliest_plausible_reveal(quarter, company.reveal_offset_days) - timedelta(
            hours=138, minutes=43
        )
        assert item.as_of == expected
    assert timedelta(hours=138, minutes=43) == FINAL_LOCK_LEAD

    skipped = {(s.ticker, s.fiscal_quarter): s for s in report.skipped}
    graded = {(r.ticker, r.fiscal_quarter) for r in report.rows}
    assert not graded & set(skipped)

    # Locked before the horizon but not yet reported: listed, never graded.
    assert skipped[("DMART", "Q3FY27")].reason == REASON_NO_ACTUAL
    assert skipped[("TITAN", "Q3FY27")].reason == REASON_NO_ACTUAL
    assert ("ETERNAL", "Q3FY27") not in skipped  # its lock (3 Jan 2027) is after the horizon

    # The baseline needs Q-8..Q-1: the first eight quarters are refused, with the quarters named.
    for label in ("Q1FY22", "Q2FY22", "Q3FY22", "Q4FY22", "Q1FY23", "Q4FY23"):
        entry = skipped[("DMART", label)]
        assert entry.reason == REASON_MISSING
        assert entry.detail.startswith(FiscalQuarter.parse(label).shift(-8).label)
    assert ("DMART", "Q1FY24") in graded


def test_actual_is_the_first_reported_value(migrated_db: sa.Engine) -> None:
    """A later restatement is visible to later folds but never re-grades (section 9)."""
    rows = load_synthetic(migrated_db)
    first = _values(rows, "DMART")["Q1FY25"]
    q = FiscalQuarter.parse("Q1FY25")
    plant_revenue(
        migrated_db,
        [
            ObservationIn(
                series_key="rev.consolidated.DMART",
                period_date=q.end,
                value=first + D("500.00"),
                available_at=datetime(2025, 3, 1, 6, 0, 0, tzinfo=UTC),
                availability_basis="exchange_timestamp",
                source_ref="https://example.invalid/SYNTHETIC/revenue/DMART/Q1FY25/restated",
                vintage="restated",
                source_kind="seed_csv",
            )
        ],
    )
    report = _run(migrated_db)
    row = next(r for r in report.rows if (r.ticker, r.fiscal_quarter) == ("DMART", "Q1FY25"))
    assert row.actual == first
    assert row.baseline_grade == grade(row.baseline_point, first)


def test_metrics_are_exact_decimals(migrated_db: sa.Engine) -> None:
    load_synthetic(migrated_db)
    report = _run(migrated_db)

    # A three-row slice, recomputed by hand.
    three = report.rows[:3]
    grades = [r.baseline_grade for r in three]
    hits = sum(1 for g in grades if g.called_it)
    with localcontext() as ctx:
        ctx.prec = 28
        ctx.rounding = ROUND_HALF_EVEN
        expected_rate = D(hits) / D(3)
        expected_mape = (grades[0].abs_error + grades[1].abs_error + grades[2].abs_error) / D(3)
    summary = summarise(three, with_model=False)
    assert summary.baseline == Metrics(n=3, hits=hits, hit_rate=expected_rate, mape=expected_mape)
    assert summary.model is None
    assert summary.baseline_directional == "N/A"

    # Literal values: 3% is in, 10% is out, -2% is in.
    literal = metrics_for(
        [grade(D("103"), D("100")), grade(D("110"), D("100")), grade(D("98"), D("100"))]
    )
    assert literal == Metrics(
        n=3, hits=2, hit_rate=D("0.6666666666666666666666666667"), mape=D("0.05")
    )
    assert metrics_for([]) == Metrics(n=0, hits=0, hit_rate=None, mape=None)

    # Per-company and overall metrics are exactly these recomputations.
    for ticker, company_summary in report.by_company.items():
        company_rows = [r for r in report.rows if r.ticker == ticker]
        assert company_summary.baseline == metrics_for([r.baseline_grade for r in company_rows])
    assert report.overall.baseline == metrics_for([r.baseline_grade for r in report.rows])
    assert report.overall.baseline.n == len(report.rows)
    assert sum(s.baseline.n for s in report.by_company.values()) == len(report.rows)


# --- Task 2: the model hook, training rows, the Eternal break, the real seed, trigger A ----


class FixedGrowth:
    """TEST-ONLY model: always predicts ``growth`` (used to force a tie with the baseline)."""

    name = "test-fixed-growth"

    def __init__(self, growth: Decimal) -> None:
        self.growth = growth

    def fit_predict(self, train_rows: object, target_features: object) -> GrowthPrediction:
        return GrowthPrediction(growth=self.growth, metadata={})


def _sign(value: Decimal) -> int:
    return (value > 0) - (value < 0)


def test_model_point_grade_beat_and_direction(migrated_db: sa.Engine) -> None:
    load_synthetic(migrated_db)
    model = MeanGrowthModel()
    report = _run(migrated_db, model=model)
    u = universe()

    assert report.model_name == "test-mean-growth"
    assert "baseline-only" in report.model_hit_rule
    modelled = [r for r in report.rows if r.model is not None]
    assert modelled, "the SYNTHETIC run must produce model results"
    assert len(model.calls) == len(modelled)
    for row in modelled:
        assert row.model is not None
        quarter = FiscalQuarter.parse(row.fiscal_quarter)
        sqly = _sqly(migrated_db, row.ticker, quarter, row.as_of)
        with localcontext() as ctx:
            ctx.prec = 28
            ctx.rounding = ROUND_HALF_EVEN
            point = (sqly * (1 + row.model.growth)).quantize(D("0.01"), ROUND_HALF_EVEN)
        assert row.model.point == point
        assert row.model.grade == grade(point, row.actual)
        assert row.model.beat_baseline is (row.model.grade.abs_error < row.baseline_grade.abs_error)
        moved, realised = _sign(point - row.baseline_point), _sign(row.actual - row.baseline_point)
        expected = None if moved == 0 or realised == 0 else moved == realised
        assert row.model.direction_correct is expected
        assert u.company(row.ticker).ticker == row.ticker

    # Mean growth really is the mean of that fold's training labels.
    for (train, _), row in zip(model.calls, modelled, strict=True):
        with localcontext() as ctx:
            ctx.prec = 28
            ctx.rounding = ROUND_HALF_EVEN
            mean = sum((t.growth for t in train), D(0)) / len(train)
        assert row.model is not None and row.model.growth == mean

    overall = report.overall
    assert overall.model == metrics_for([r.model.grade for r in modelled if r.model])
    assert overall.head_to_head_folds == len(modelled)
    assert overall.head_to_head_beats == sum(
        1 for r in modelled if r.model and r.model.beat_baseline
    )
    defined = [r.model.direction_correct for r in modelled if r.model]
    defined = [d for d in defined if d is not None]
    assert overall.directional_defined == len(defined)
    assert overall.directional_correct == sum(defined)
    assert overall.baseline_directional == "N/A"


def test_a_tie_is_not_beaten_and_direction_is_undefined(migrated_db: sa.Engine) -> None:
    load_synthetic(migrated_db)
    u = universe()
    quarter = FiscalQuarter.parse("Q2FY25")
    as_of = lock_instant(u.company("DMART"), quarter)
    baseline = compute_baseline(
        u.company("DMART"), quarter, PointInTimeReader(migrated_db, as_of, "backtest"), u.breaks
    )
    assert isinstance(baseline, BaselineResult)
    report = _run(migrated_db, model=FixedGrowth(baseline.growth))
    row = next(r for r in report.rows if (r.ticker, r.fiscal_quarter) == ("DMART", "Q2FY25"))
    assert row.model is not None
    assert row.model.point == row.baseline_point
    assert row.model.beat_baseline is False
    assert row.model.direction_correct is None


def _sqly(engine: sa.Engine, ticker: str, quarter: FiscalQuarter, as_of: datetime) -> Decimal:
    reader = PointInTimeReader(engine, as_of, "backtest")
    by_period = {o.period_date: o for o in reader.series(f"rev.consolidated.{ticker}")}
    return by_period[quarter.shift(-4).end].value


def test_training_rows_use_their_own_lock_and_labels_at_the_fold(migrated_db: sa.Engine) -> None:
    load_synthetic(migrated_db)
    report = _run(migrated_db, model=MeanGrowthModel())
    u = universe()

    assert report.folds and len(report.folds) == len(report.rows)
    for fold, row in zip(report.folds, report.rows, strict=True):
        assert (fold.ticker, fold.fiscal_quarter, fold.as_of) == (
            row.ticker,
            row.fiscal_quarter,
            row.as_of,
        )
        assert row.n_train == fold.n_train == len(fold.training)
        fold_reader = PointInTimeReader(migrated_db, fold.as_of, "backtest")
        series = {
            t: {o.period_date: o for o in fold_reader.series(f"rev.consolidated.{t}")}
            for t in ("DMART", "ETERNAL", "TITAN")
        }
        for train in fold.training:
            own = lock_instant(u.company(train.ticker), train.fiscal_quarter)
            assert train.features_as_of == own < fold.as_of
            assert train.features.as_of == own
            current = series[train.ticker][train.fiscal_quarter.end]
            base = series[train.ticker][train.fiscal_quarter.shift(-4).end]
            with localcontext() as ctx:
                ctx.prec = 28
                ctx.rounding = ROUND_HALF_EVEN
                assert train.growth == current.value / base.value - 1
            assert train.label_obs == (current, base)
        # Every splitter row is used, dropped for a missing label, or excluded by a break.
        assert len(fold.train) == fold.n_train + fold.dropped_missing_label + len(fold.excluded)

    first = report.folds[0]
    assert (first.ticker, first.fiscal_quarter) == ("DMART", "Q1FY24")
    # Q1FY22..Q4FY22 have no Q-4 in the store: dropped and counted, never imputed.
    no_base = [q for t, q in first.train if FiscalQuarter.parse(q) < FiscalQuarter.parse("Q1FY23")]
    assert first.dropped_missing_label == len(no_base) > 0


def test_fewer_than_min_train_usable_rows_means_no_model_result(migrated_db: sa.Engine) -> None:
    load_synthetic(migrated_db, tickers=("DMART",))
    u = universe()
    harness = WalkForward(
        [u.company("DMART")],
        u.breaks,
        reader_factory(migrated_db),
        HORIZON,
        "SYNTHETIC",
        model=MeanGrowthModel(),
        min_train=5,
    )
    report = harness.run()
    by_q = {r.fiscal_quarter: r for r in report.rows}
    # Q1FY24: 8 splitter rows (Q1FY22..Q4FY23), only Q1FY23..Q4FY23 have a label: 4 < 5.
    assert by_q["Q1FY24"].model is None
    assert by_q["Q1FY24"].model_reason == REASON_INSUFFICIENT_TRAINING
    assert by_q["Q1FY24"].n_train == 4
    assert by_q["Q2FY24"].model is not None and by_q["Q2FY24"].n_train == 5
    assert report.overall.model is not None
    assert report.overall.model.n == len(report.rows) - 1
    assert report.overall.baseline.n == len(report.rows)


ETERNAL_BREAK = "eternal-blinkit-inventory"
# (Q, Q-4) touches Q2FY26..Q3FY26: a side inside it, or a pair straddling it.
ETERNAL_TOUCHING = ("Q2FY26", "Q3FY26", "Q4FY26", "Q1FY27", "Q2FY27", "Q3FY27")


def test_eternal_break_is_excluded_from_scoring_and_training(migrated_db: sa.Engine) -> None:
    load_synthetic(migrated_db)
    report = _run(migrated_db, model=MeanGrowthModel())

    skipped = {(s.ticker, s.fiscal_quarter): s.reason for s in report.skipped}
    for label in ("Q2FY26", "Q3FY26", "Q4FY26", "Q1FY27", "Q2FY27"):
        assert skipped[("ETERNAL", label)] == f"excluded:{ETERNAL_BREAK}"
    graded = {(r.ticker, r.fiscal_quarter) for r in report.rows}
    assert not any(("ETERNAL", q) in graded for q in ETERNAL_TOUCHING)
    assert ("ETERNAL", "Q1FY26") in graded  # (Q1FY26, Q1FY25) is wholly before the break
    assert not any(r.startswith("excluded:") for (t, _), r in skipped.items() if t != "ETERNAL")

    eternal_rows = [r for r in report.rows if r.ticker == "ETERNAL"]
    assert report.by_company["ETERNAL"].baseline.n == len(eternal_rows)

    seen_exclusion = False
    for fold in report.folds:
        used = {(t.ticker, t.fiscal_quarter.label) for t in fold.training}
        assert not any(("ETERNAL", q) in used for q in ETERNAL_TOUCHING)
        for ticker, label, ids in fold.excluded:
            assert (ticker, ids) == ("ETERNAL", ETERNAL_BREAK)
            assert label in ETERNAL_TOUCHING
            seen_exclusion = True
    assert seen_exclusion, "later folds must have met (and excluded) the break rows"


def test_real_seed_gives_zero_graded_rows(migrated_db: sa.Engine) -> None:
    """P-13, stated by a test: 8 verified quarters per company cannot feed a Q-8..Q-1 baseline."""
    u = universe()
    rules = {
        c.ticker: SeedCompanyRules(isin=c.isin, has_business_update=c.has_business_update)
        for c in u.companies
    }
    loaded = load_seed(
        migrated_db,
        REAL_SEED,
        rules,
        get_settings(),
        now=HORIZON,
        dry_run=False,
        require_verified=True,
    )
    assert loaded.ok and loaded.observations_inserted == 24, loaded.errors

    harness = WalkForward(
        u.enabled(),
        u.breaks,
        reader_factory(migrated_db),
        HORIZON,
        "REAL",
        model=MeanGrowthModel(),
    )
    report = harness.run()
    assert report.data_kind == "REAL"
    assert report.rows == ()
    assert report.folds == ()
    assert len(report.skipped) == 24
    assert {s.reason for s in report.skipped} == {REASON_MISSING}
    assert report.overall.baseline == Metrics(n=0, hits=0, hit_rate=None, mape=None)


def test_final_lock_lead_equals_trigger_a_for_every_company() -> None:
    """The backtest fold instant is the live trigger-A instant (P-07, LEAK-05)."""
    triggers = _triggers("final-lock-a.yml")
    u = universe()
    quarter = FiscalQuarter.parse("Q3FY27")
    assert sorted(triggers) == sorted(c.ticker for c in u.enabled())
    for company in u.enabled():
        reveal = earliest_plausible_reveal(quarter, company.reveal_offset_days)
        assert reveal - FINAL_LOCK_LEAD == triggers[company.ticker]
        assert lock_instant(company, quarter) == triggers[company.ticker]


def test_trigger_b_lead_variant_moves_the_lock_instant_later_by_42h30m() -> None:
    from nowcaster.backtest import TRIGGER_B_LEAD

    u = universe()
    company = u.enabled()[0]
    quarter = FiscalQuarter.parse("Q3FY27")
    a = lock_instant(company, quarter)
    b = lock_instant(company, quarter, TRIGGER_B_LEAD)
    assert TRIGGER_B_LEAD == timedelta(hours=96, minutes=13)
    assert b - a == timedelta(hours=42, minutes=30)
