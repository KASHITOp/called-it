"""The paper grades itself from verified rows of data/actuals/ and invents nothing.

The rules themselves are tested in tests/grading/; this file tests what gets printed. Fixture rows
and extra locks live in a temp copy, never in the repository. Ledger: the FROZEN seq 0-6 chain.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from nowcaster.actuals import ActualsError, grade_book, load_actuals
from nowcaster.official import load_ledger

from tests.actuals_helpers import OFFSETS, actual, append_lock, reveal, write_actuals
from tests.ledger_fixtures import live_ledger_dir
from tests.site.support import REPO_ROOT, check_provenance, copy_root, load_build
from tests.site.test_mobile_overflow import WIDTHS, _run

CALLED = 'stamp--called stamp--inline">CALLED IT</p>'
MISSED = 'stamp--missed stamp--inline">MISSED</p>'

# DMART called 21031.59, TITAN 35298.09, ETERNAL 28978.03.
RESULTS = [
    actual("DMART", "21500.00"),  # 2.18% under: called
    actual("TITAN", "31768.28"),  # 11.11% over: missed
    actual(
        "ETERNAL",
        "28978.00",
        printed_label="Revenue from operations = 289,780 [INR million]",
    ),
]


def _pages(out: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in out.glob("*.html")}


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))


def _build(tmp_path: Path, rows: list[dict], **files: list[dict]) -> dict[str, str]:
    root = write_actuals(copy_root(tmp_path / "root"), rows, **files)
    load_build().build(root, tmp_path / "out")
    return _pages(tmp_path / "out")


@pytest.fixture(scope="module")
def results_day(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """All three companies reported: A and B finals locked, one VOID, one gap, one restatement."""
    base = tmp_path_factory.mktemp("results-day")
    root = copy_root(base / "root")
    append_lock(root / "ledger", "DMART", "2026-12-25T23:47:00Z")
    append_lock(root / "ledger", "DMART", "2026-12-27T18:17:00Z")
    append_lock(root / "ledger", "TITAN", "2026-12-28T18:17:00Z", record_kind="gap")
    append_lock(root / "ledger", "ETERNAL", "2027-01-05T06:00:00Z", point_inr_cr="30000.00")
    write_actuals(
        root,
        RESULTS,
        restatements=[actual("DMART", "21600.00", available_at="2027-05-08")],
        reveals=[reveal("ETERNAL", "2027-01-04")],
    )
    load_build().build(root, base / "out")
    return base / "out"


@pytest.mark.live_ledger
def test_the_repository_actuals_files_load_and_grade() -> None:
    """Forever true: whatever the owner has recorded is well formed and gradeable."""
    book = load_actuals(REPO_ROOT, OFFSETS)
    grade_book(load_ledger(live_ledger_dir() / "ledger.jsonl"), book, OFFSETS)


def test_empty_actuals_render_awaiting_results_and_no_actual_value(tmp_path: Path) -> None:
    pages = _build(tmp_path, [])
    grading = pages["grading.html"]
    assert grading.count("Awaiting results") == 3
    for verdict in (
        "They reported",
        "CALLED IT</p>",
        "MISSED</p>",
        "No official call",
        "Error</dt>",
    ):
        assert verdict not in grading, verdict
        assert verdict not in pages["index.html"], verdict
    assert "Pending" in pages["index.html"]
    assert "Called it: <span" not in pages["index.html"]
    assert "data/actuals/actuals.csv, row" not in "".join(pages.values())


def test_unverified_rows_leave_the_page_awaiting_and_print_nothing(tmp_path: Path) -> None:
    pages = _build(tmp_path, [actual("DMART", "21500.00", verified="N", verified_by="")])
    assert pages["grading.html"].count("Awaiting results") == 3
    assert "21,500.00" not in pages["grading.html"] + pages["index.html"]


def test_a_bad_verified_row_stops_the_build_and_keeps_the_old_output(tmp_path: Path) -> None:
    root = copy_root(tmp_path / "root")
    out = tmp_path / "out"
    build = load_build()
    build.build(root, out)
    before = (out / "grading.html").read_bytes()
    write_actuals(root, [actual("DMART", "21500.00", available_at="2026-12-10")])
    with pytest.raises(ActualsError):
        build.build(root, out)
    assert build.main(["--root", str(root), "--out", str(out)]) == 1
    assert (out / "grading.html").read_bytes() == before


def test_the_grading_page_prints_each_verdict_with_its_working(results_day: Path) -> None:
    grading = _pages(results_day)["grading.html"]
    text = _text(grading)
    assert "Awaiting results" not in grading
    assert grading.count(CALLED) == 2
    assert grading.count(MISSED) == 1
    assert "2.18% under" in text
    assert "11.11% over" in text
    # as printed in the filing: Titan's two lines, Eternal's million
    assert "Sale of products/services = 31268.28 + Other operating revenues = 500.00" in text
    assert "Revenue from operations = 289,780 [INR million]" in text
    assert "&#8377;<span" in grading and "28,978.00" in text


def test_every_lock_is_graded_and_void_ones_are_shown_struck_through(results_day: Path) -> None:
    grading = _pages(results_day)["grading.html"]
    text = _text(grading)
    assert text.count("(official call)") == 3
    assert "Not a lock." in text
    (void,) = re.findall(r'<li class="void">.*?</li>', grading)
    assert "30,000.00" in void and "VOID" in void


def test_a_restatement_is_printed_beside_an_unchanged_grade(results_day: Path) -> None:
    text = _text(_pages(results_day)["grading.html"])
    assert "Restated on 8 May 2027 to &#8377;21,600.00 crore" in text
    assert "2.18% under" in text


def test_the_front_page_stamps_scores_and_leads_with_the_result(results_day: Path) -> None:
    index = _pages(results_day)["index.html"]
    text = _text(index)
    assert index.count(CALLED) == 2
    assert index.count(MISSED) == 1
    assert "Called it: 2. Missed: 1." in text
    # newest result leads: TITAN, filed 4 Feb
    assert "WE SAID &#8377;35,298.09 CRORE. THEY SAID &#8377;31,768.28. MISSED." in text
    for stale in ("has not reported yet", "not before", "No company has reported yet"):
        assert stale not in text, stale


def test_the_example_card_stops_saying_the_result_is_unknown(results_day: Path) -> None:
    text = _text(_pages(results_day)["what-is-this.html"])
    assert "is not known yet" not in text
    assert "The real result is in now" in text


def test_no_official_call_is_a_published_miss(tmp_path: Path) -> None:
    pages = _build(tmp_path, [actual("DMART", "21031.59")], reveals=[reveal("DMART", "2026-11-01")])
    assert "That is a published miss." in pages["grading.html"]
    assert "Called it: 0. Missed: 1." in _text(pages["index.html"])
    assert "No official call" in pages["index.html"]


def test_a_grade_stays_on_the_page_when_the_next_quarter_is_locked(tmp_path: Path) -> None:
    root = copy_root(tmp_path / "root")
    append_lock(
        root / "ledger",
        "DMART",
        "2027-01-12T06:00:00Z",
        fiscal_quarter="Q4FY27",
        earliest_plausible_reveal="2027-03-31T18:30:00Z",
    )
    write_actuals(root, [actual("DMART", "21500.00")])
    load_build().build(root, tmp_path / "out")
    pages = _pages(tmp_path / "out")
    assert pages["grading.html"].count(CALLED) == 1
    assert "revenue from operations for Q4 FY27" in _text(pages["index.html"])
    assert CALLED not in pages["index.html"]
    assert "Called it: 1. Missed: 0." in _text(pages["index.html"])


def test_every_graded_number_carries_a_source_and_a_timestamp(results_day: Path) -> None:
    for name, html in _pages(results_day).items():
        checker = check_provenance(html)
        assert checker.violations == [], (name, checker.violations[:5])
        assert checker.bad_attrs == [], (name, checker.bad_attrs[:5])


def test_the_same_results_give_the_same_bytes(results_day: Path, tmp_path: Path) -> None:
    load_build().build(results_day.parent / "root", tmp_path / "again")
    files = sorted(p.relative_to(results_day) for p in results_day.rglob("*") if p.is_file())
    assert files == sorted(
        p.relative_to(tmp_path / "again") for p in (tmp_path / "again").rglob("*") if p.is_file()
    )
    for rel in files:
        assert (results_day / rel).read_bytes() == (tmp_path / "again" / rel).read_bytes(), rel


def test_graded_pages_fit_a_phone_at_360_and_390px(results_day: Path) -> None:
    proc = _run(results_day)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for width in WIDTHS.split(","):
        assert f"ok grading.html @{width}px" in proc.stdout
        assert f"ok index.html @{width}px" in proc.stdout
