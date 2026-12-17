"""No invented actuals: grading is a build-time template over verified rows of data/actuals/actuals.csv.

With no rows the paper says AWAITING RESULTS and prints no actual. With fixture rows (in a temp
copy of the inputs, never in the repository) the template applies PREREGISTRATION section 9.
The ledger is the FROZEN seq 0-3 fixture (one dispatch call per company), never the live head.
"""

from __future__ import annotations

import csv
import io
import json
import re
from decimal import Decimal
from pathlib import Path

from tests.ledger_fixtures import FROZEN_SEQ3
from tests.site.support import REPO_ROOT, copy_root, load_build

HEADER = "ticker,fiscal_quarter,actual_inr_cr,reveal_at,first_reported_at,source_url,page_ref,verified,notes\n"


def _predictions() -> dict[str, dict]:
    raw = (FROZEN_SEQ3 / "ledger.jsonl").read_bytes()
    out = {}
    for line in raw.split(b"\n")[:-1]:
        rec = json.loads(line)
        if rec["record_kind"] == "prediction":
            out[rec["ticker"]] = rec
    return out


def _build(tmp_path: Path, actuals: str) -> dict[str, str]:
    root = copy_root(tmp_path / "root", ledger=FROZEN_SEQ3)
    (root / "data" / "actuals" / "actuals.csv").write_text(actuals, encoding="utf-8", newline="\n")
    out = tmp_path / "out"
    load_build().build(root, out)
    return {p.name: p.read_text(encoding="utf-8") for p in out.glob("*.html")}


def test_the_repository_actuals_file_has_the_schema_and_no_unsourced_rows() -> None:
    text = (REPO_ROOT / "data" / "actuals" / "actuals.csv").read_text(encoding="utf-8")
    assert text.startswith(HEADER)
    for row in csv.DictReader(io.StringIO(text)):
        assert row["source_url"].startswith("https://"), row
        assert row["verified"] in ("Y", "N"), row
        assert re.fullmatch(r"\d+\.\d{2}", row["actual_inr_cr"]), row


def test_empty_actuals_render_awaiting_results_and_no_actual_value(tmp_path: Path) -> None:
    pages = _build(tmp_path, HEADER)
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
    assert "Pending" in pages["index.html"]
    assert "Called it: <span" not in pages["index.html"]
    assert "data/actuals/actuals.csv, row" not in "".join(pages.values())


def test_unverified_rows_are_ignored(tmp_path: Path) -> None:
    dm = _predictions()["DMART"]
    row = f"DMART,{dm['fiscal_quarter']},{dm['point_inr_cr']},2027-01-02T12:00:00Z,2027-01-10T12:00:00Z,https://example.org/f.pdf,p1,N,draft\n"
    grading = _build(tmp_path, HEADER + row)["grading.html"]
    assert grading.count("Awaiting results") == 3


def _actual(point: str, factor: str) -> str:
    return str((Decimal(point) * Decimal(factor)).quantize(Decimal("0.01")))


def test_the_grading_template_applies_the_preregistered_rule(tmp_path: Path) -> None:
    preds = _predictions()
    dm, ti, et = preds["DMART"], preds["TITAN"], preds["ETERNAL"]
    rows = [
        # within 3% (we called 2% low of nothing: actual is 2% above the call) -> CALLED IT
        f"DMART,{dm['fiscal_quarter']},{_actual(dm['point_inr_cr'], '1.02')},2027-01-02T12:00:00Z,2027-01-10T12:00:00Z,https://example.org/d.pdf,p1,Y,fixture\n",
        # 10% off -> MISSED, direction over (the call is above the actual)
        f"TITAN,{ti['fiscal_quarter']},{_actual(ti['point_inr_cr'], '0.90')},2027-01-03T12:00:00Z,2027-01-10T12:00:00Z,https://example.org/t.pdf,p1,Y,fixture\n",
        # revealed before the only lock -> NO OFFICIAL CALL
        f"ETERNAL,{et['fiscal_quarter']},{et['point_inr_cr']},2026-11-01T00:00:00Z,2026-11-02T00:00:00Z,https://example.org/e.pdf,p1,Y,fixture\n",
    ]
    pages = _build(tmp_path, HEADER + "".join(rows))
    grading = pages["grading.html"]
    assert grading.count("Awaiting results") == 0
    assert 'stamp--called stamp--inline">CALLED IT</p>' in grading
    assert 'stamp--missed stamp--inline">MISSED</p>' in grading
    assert "No official call" in grading
    assert re.search(r">11\.11%</span> over", grading)  # (p - 0.9p) / 0.9p = 11.11%
    assert "Called it: <span" in pages["index.html"]


def test_exactly_three_percent_is_called_and_a_hair_more_is_missed(tmp_path: Path) -> None:
    """In memory only: a DMART call of 20600.00 against 20000.00 is an error of exactly +3%."""
    build = load_build()
    dm = _predictions()["DMART"]
    for actual, verdict in (("20000.00", "CALLED IT"), ("19999.99", "MISSED")):
        inp = build.load(copy_root(tmp_path / f"root-{actual}", ledger=FROZEN_SEQ3))
        record = next(r for r in inp.records if r.data.get("ticker") == "DMART")
        record.data["point_inr_cr"] = "20600.00"
        inp.actuals_rows = [
            {
                "ticker": "DMART",
                "fiscal_quarter": dm["fiscal_quarter"],
                "actual_inr_cr": actual,
                "reveal_at": "2027-01-02T12:00:00Z",
                "first_reported_at": "2027-01-10T12:00:00Z",
                "source_url": "https://example.org/d.pdf",
                "page_ref": "p1",
                "verified": "Y",
                "notes": "",
            }
        ]
        (grade,) = build.grades(inp)
        assert grade.verdict == verdict, (actual, grade.error)
