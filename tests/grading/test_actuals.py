"""The actuals loader and the grader (nowcaster/actuals.py) against PREREGISTRATION 3, 8 and 9.

Ledger: a temp copy of the FROZEN seq 0-6 chain, extended with synthetic, correctly chained locks.
Frozen Q3FY27 calls: DMART 21031.59 (seq 4), ETERNAL 28978.03 (seq 5), TITAN 35298.09 (seq 6).
"""

from __future__ import annotations

import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from nowcaster.actuals import (
    CALLED_IT,
    FLAG_BEFORE_EPR,
    FLAG_LATE,
    MISSED,
    NO_OFFICIAL_CALL,
    ActualsError,
    GradedCall,
    grade_book,
    load_actuals,
    parse_public_time,
    printed_total_cr,
)
from nowcaster.official import load_ledger

from tests.actuals_helpers import OFFSETS, actual, append_lock, reveal, write_actuals
from tests.ledger_fixtures import FROZEN_SEQ6

D = Decimal
FINAL_A, FINAL_B = "2026-12-25T23:47:00Z", "2026-12-27T18:17:00Z"


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    shutil.copytree(FROZEN_SEQ6, tmp_path / "ledger")
    return write_actuals(tmp_path)


def run(root: Path, *rows: dict, **files: list[dict]) -> tuple[GradedCall, ...]:
    write_actuals(root, list(rows), **files)
    records = load_ledger(root / "ledger" / "ledger.jsonl")
    return grade_book(records, load_actuals(root, OFFSETS), OFFSETS)


def refusal(root: Path, *rows: dict, **files: list[dict]) -> str:
    with pytest.raises(ActualsError) as err:
        run(root, *rows, **files)
    return str(err.value)


# --- the figure ----------------------------------------------------------------------------


def test_titan_revenue_is_the_sum_of_its_two_printed_lines(root: Path) -> None:
    label = "Sale of products/services = 24,915 + Other operating revenues = 501 [INR crore]"
    assert printed_total_cr("TITAN", label) == D("25416.00")
    (g,) = run(root, actual("TITAN", "25416.00", printed_label=label))
    assert g.actual.revenue_cr == D("25416.00")


@pytest.mark.parametrize(
    "label",
    [
        "Sale of products/services = 25416 [INR crore]",
        "Revenue from operations = 25416 [INR crore]",
        "Sale of products/services = 24915 + Other income = 501 [INR crore]",
        "Sale of products/services = 24915 + Sale of products/services = 501 [INR crore]",
        "Sale of products = 1 + Other operating revenues = 2 + Total income = 3 [INR crore]",
    ],
)
def test_titan_refuses_anything_but_its_two_lines(label: str) -> None:
    with pytest.raises(ValueError):
        printed_total_cr("TITAN", label)


def test_eternal_inr_million_is_converted_to_crore(root: Path) -> None:
    label = "Revenue from operations = 289,780 [INR million]"
    assert printed_total_cr("ETERNAL", label) == D("28978.00")
    (g,) = run(root, actual("ETERNAL", "28978.00", printed_label=label))
    assert g.verdict == CALLED_IT


def test_a_million_figure_typed_into_the_crore_column_is_refused(root: Path) -> None:
    label = "Revenue from operations = 289780 [INR million]"
    text = refusal(root, actual("ETERNAL", "289780.00", printed_label=label))
    assert "289780.00 but the printed lines come to 28978.00" in text


@pytest.mark.parametrize(
    "label",
    [
        "Total income = 100 [INR crore]",
        "Adjusted revenue from operations = 100 [INR crore]",
        "Revenue from operations = 100 [INR billion]",
        "Revenue from operations = 100",
        "Revenue from operations = -100 [INR crore]",
        "Revenue from operations = 1e5 [INR crore]",
    ],
)
def test_the_wrong_line_or_unit_is_refused(label: str) -> None:
    with pytest.raises(ValueError):
        printed_total_cr("DMART", label)


# --- the verdict ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reported", "verdict"),
    [
        ("20000.00", CALLED_IT),  # called 20600.00: exactly +3%
        ("19999.99", MISSED),  # 3.00005%, which still displays as 3.00%
    ],
)
def test_exactly_three_percent_over_is_called_and_a_hair_more_is_missed(
    root: Path, reported: str, verdict: str
) -> None:
    append_lock(root / "ledger", "DMART", FINAL_A, point_inr_cr="20600.00")
    (g,) = run(root, actual("DMART", reported))
    assert g.verdict == verdict
    assert g.grade.direction == "over"
    assert f"{g.grade.error * 100:.2f}" == "3.00"


@pytest.mark.parametrize(("called", "verdict"), [("19400.00", CALLED_IT), ("19399.99", MISSED)])
def test_the_band_is_the_same_on_the_under_side(root: Path, called: str, verdict: str) -> None:
    append_lock(root / "ledger", "DMART", FINAL_A, point_inr_cr=called)
    (g,) = run(root, actual("DMART", "20000.00"))
    assert (g.verdict, g.grade.direction) == (verdict, "under")
    assert g.grade.error < 0 < g.grade.abs_error


def test_interval_and_beat_baseline_are_not_applicable_to_a_baseline_call(root: Path) -> None:
    (g,) = run(root, actual("DMART", "21000.00"))
    assert g.inside_interval is None
    assert g.beat_baseline is None


@pytest.mark.parametrize(
    ("lo", "hi", "verdict", "inside"),
    [
        ("19900.00", "21000.00", CALLED_IT, True),
        ("20050.00", "21000.00", MISSED, False),  # within 3%, but outside its own interval
        ("none", "none", MISSED, False),
    ],
)
def test_a_model_call_also_needs_the_actual_inside_its_interval(
    root: Path, lo: str, hi: str, verdict: str, inside: bool
) -> None:
    append_lock(
        root / "ledger",
        "DMART",
        FINAL_A,
        model_version="ridge@1.0.0",
        point_inr_cr="20100.00",
        baseline_inr_cr="20500.00",
        lo80_inr_cr=lo,
        hi80_inr_cr=hi,
    )
    (g,) = run(root, actual("DMART", "20000.00"))
    assert (g.verdict, g.inside_interval, g.beat_baseline) == (verdict, inside, True)


def test_a_tie_does_not_beat_the_baseline(root: Path) -> None:
    append_lock(
        root / "ledger",
        "DMART",
        FINAL_A,
        model_version="ridge@1.0.0",
        point_inr_cr="20100.00",
        baseline_inr_cr="19900.00",
    )
    (g,) = run(root, actual("DMART", "20000.00"))
    assert g.beat_baseline is False


# --- which lock is graded ------------------------------------------------------------------


def test_with_final_a_and_b_both_locked_the_later_one_is_official(root: Path) -> None:
    a = append_lock(root / "ledger", "DMART", FINAL_A, point_inr_cr="20600.00")
    b = append_lock(root / "ledger", "DMART", FINAL_B, point_inr_cr="25000.00")
    (g,) = run(root, actual("DMART", "20600.00"))
    # The rule takes the last valid lock even when an earlier one was exactly right.
    assert g.call.official.seq == b
    assert g.verdict == MISSED
    status = {h.record.seq: h.status for h in g.history}
    assert status == {1: "earlier", 4: "earlier", a: "earlier", b: "official"}
    assert next(h for h in g.history if h.record.seq == a).grade.called_it


def test_a_gap_is_not_a_lock_and_does_not_displace_one(root: Path) -> None:
    a = append_lock(root / "ledger", "DMART", FINAL_A)
    gap = append_lock(root / "ledger", "DMART", FINAL_B, record_kind="gap")
    (g,) = run(root, actual("DMART", "21000.00"))
    assert g.call.official.seq == a
    (entry,) = [h for h in g.history if h.record.seq == gap]
    assert (entry.status, entry.grade) == ("gap", None)


def test_a_lock_bound_to_the_wrong_rules_is_never_official(root: Path) -> None:
    bad = append_lock(root / "ledger", "DMART", FINAL_A, rules_hash="0" * 64)
    (g,) = run(root, actual("DMART", "21000.00"))
    assert g.call.official.seq == 4
    assert {h.record.seq: h.status for h in g.history}[bad] == "invalid"


def test_another_quarter_is_not_graded_with_this_quarters_call(root: Path) -> None:
    (g,) = run(
        root, actual("DMART", "19644.01", fiscal_quarter="Q4FY27", available_at="2027-05-08")
    )
    assert (g.verdict, g.grade, g.history) == (NO_OFFICIAL_CALL, None, ())


# --- timing --------------------------------------------------------------------------------


def test_a_bare_date_is_available_at_day_end_and_revealed_at_day_start() -> None:
    late, early = parse_public_time("2027-01-09")
    assert late.isoformat() == "2027-01-09T18:29:59+00:00"
    assert early.isoformat() == "2027-01-08T18:30:00+00:00"
    assert parse_public_time("2027-01-09T23:59:59+05:30") == (late, early)
    exact = parse_public_time("2027-01-09T19:42:00+05:30")
    assert exact[0] == exact[1] == parse_public_time("2027-01-09T14:12:00Z")[0]


@pytest.mark.parametrize("value", ["09-01-2027", "2027-13-01", "2027-01-09T19:42:00", "soon", ""])
def test_an_unclear_time_is_refused(value: str) -> None:
    with pytest.raises(ValueError):
        parse_public_time(value)


def test_an_actual_from_before_the_official_lock_is_refused(root: Path) -> None:
    append_lock(
        root / "ledger",
        "ETERNAL",
        "2027-01-05T06:00:00Z",
    )
    for when in ("2027-01-03", "2027-01-05T05:59:00Z", "2027-01-05T06:00:00Z", "2027-01-05"):
        text = refusal(root, actual("ETERNAL", "28978.03", available_at=when))
        assert "is not after the official lock (seq 7" in text, when
    (g,) = run(root, actual("ETERNAL", "28978.03", available_at="2027-01-05T06:01:00Z"))
    assert g.verdict == CALLED_IT


def test_last_years_date_is_refused(root: Path) -> None:
    assert "quarter's last day" in refusal(root, actual("DMART", available_at="2026-01-09"))


def test_a_declared_early_reveal_voids_the_locks_after_it(root: Path) -> None:
    late = append_lock(root / "ledger", "ETERNAL", "2027-01-05T06:00:00Z", point_inr_cr="1.00")
    (g,) = run(
        root,
        actual("ETERNAL", "28978.03"),
        reveals=[reveal("ETERNAL", "2027-01-04T10:00:00+05:30")],
    )
    assert (g.call.official.seq, g.verdict) == (5, CALLED_IT)
    assert {h.record.seq: h.status for h in g.history}[late] == "VOID"
    assert FLAG_BEFORE_EPR in g.flags


def test_a_reveal_before_every_lock_leaves_no_official_call(root: Path) -> None:
    (g,) = run(
        root, actual("DMART", "21031.59"), reveals=[reveal("DMART", "2026-11-01", what="leak")]
    )
    assert (g.verdict, g.grade) == (NO_OFFICIAL_CALL, None)
    assert {h.status for h in g.history} == {"VOID"}


def test_a_reveal_before_the_earliest_plausible_date_is_flagged(root: Path) -> None:
    # ETERNAL's earliest plausible reveal is 7 Jan 2027 00:00 IST.
    (early,) = run(root, actual("ETERNAL", "28978.03", available_at="2027-01-06"))
    (fine,) = run(root, actual("ETERNAL", "28978.03", available_at="2027-01-07"))
    assert early.flags == (FLAG_BEFORE_EPR,)
    assert fine.flags == ()


def test_a_date_far_after_the_quarter_is_flagged(root: Path) -> None:
    (g,) = run(root, actual("DMART", "21000.00", available_at="2028-01-09"))
    assert g.flags == (FLAG_LATE,)


# --- the files -----------------------------------------------------------------------------


def test_empty_files_grade_nothing(root: Path) -> None:
    assert run(root) == ()


def test_an_unverified_row_is_refused_and_not_graded(root: Path) -> None:
    assert run(root, actual("DMART", verified="N", verified_by="")) == ()
    (reason,) = load_actuals(root, OFFSETS).refused
    assert "unverified, so not graded" in reason


def test_a_broken_draft_row_does_not_stop_a_verified_one(root: Path) -> None:
    graded = run(root, actual("TITAN", "35000.00"), actual("DMART", "oops", verified="N"))
    assert [g.actual.ticker for g in graded] == ["TITAN"]


@pytest.mark.parametrize(
    ("column", "value", "reason"),
    [
        ("ticker", "RELIANCE", "not an enabled company"),
        ("fiscal_quarter", "q3fy27", "write it as Q3FY27"),
        ("revenue_from_operations_cr", "20,600.00", "exactly 2 decimals"),
        ("revenue_from_operations_cr", "20600", "exactly 2 decimals"),
        ("source_url", "http://filings.example.org/a.pdf", "https"),
        ("source_url", "https://www.screener.in/company/DMART/", "not www.screener.in"),
        ("source_doc", "results", ".pdf"),
        ("pdf_page", "p9", "plain number"),
        ("sha256", "abc", "64 lowercase hex"),
        ("verified", "yes", "must be Y or N"),
        ("verified_by", "", "who checked it"),
    ],
)
def test_a_verified_row_with_a_bad_column_is_refused(
    root: Path, column: str, value: str, reason: str
) -> None:
    assert reason in refusal(root, actual("DMART") | {column: value})


def test_the_header_must_match_exactly(root: Path) -> None:
    path = root / "data" / "actuals" / "actuals.csv"
    path.write_bytes(path.read_bytes().replace(b"pdf_page", b"page"))
    with pytest.raises(ActualsError, match="header must be exactly"):
        load_actuals(root, OFFSETS)


def test_a_restatement_is_shown_and_never_regrades(root: Path) -> None:
    first = actual("DMART", "21000.00")
    later = actual("DMART", "30000.00", available_at="2027-05-08")
    (g,) = run(root, first, restatements=[later])
    assert (g.verdict, g.actual.revenue_cr) == (CALLED_IT, D("21000.00"))
    assert [r.revenue_cr for r in g.restatements] == [D("30000.00")]


def test_a_second_first_reported_row_is_refused(root: Path) -> None:
    text = refusal(root, actual("DMART", "21000.00"), actual("DMART", "30000.00"))
    assert "restatements.csv" in text


def test_a_restatement_needs_an_earlier_first_report(root: Path) -> None:
    assert "to restate" in refusal(root, restatements=[actual("DMART")])
    assert "not later" in refusal(root, actual("DMART"), restatements=[actual("DMART")])


def test_grading_is_deterministic_and_writes_nothing(root: Path) -> None:
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    rows = [actual("DMART", "21000.00"), actual("TITAN", "36000.00")]
    assert run(root, *rows) == run(root, *rows)
    after = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert {p for p in after if before.get(p) != after[p]} == {
        root / "data" / "actuals" / "actuals.csv"
    }
