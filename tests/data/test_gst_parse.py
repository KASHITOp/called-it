"""DATA-02, P-02: the GSTN state-wise workbook parser on SYNTHETIC bytes only (no DB, no network).

The workbook is built in code (``tests/fixtures/gst_workbook_SYNTHETIC.py``); its layout follows
the declared, unverified contract ``gst-statewise-1`` (BLOCKERS B-05).
"""

from __future__ import annotations

import io
import zipfile
from datetime import date
from decimal import Decimal

import openpyxl
import pytest
from calledit_data.collectors.gst import (
    LAYOUT_CONTRACT,
    STATE_CODES,
    parse_statewise_workbook,
)
from calledit_data.collectors.http import CollectorError
from calledit_data.series_keys import (
    gst_national_key,
    gst_state_key,
    series_meta,
    trends_key,
)

from tests.fixtures.gst_workbook_SYNTHETIC import (
    CESS_VALUE,
    CODES_WITH_NATIONAL,
    FILE_2026,
    LABELS,
    MONTHS_2026,
    body_row,
    build_rows,
    column,
    total,
    workbook_bytes,
)

CAPS = {"max_bytes": 10_000_000, "max_unzipped_bytes": 100_000_000}
MONTH_ENDS = (
    date(2026, 4, 30),
    date(2026, 5, 31),
    date(2026, 6, 30),
    date(2026, 7, 31),
    date(2026, 8, 31),
    date(2026, 9, 30),
    date(2026, 10, 31),
)


def parse(rows: list[list[object]], name: str = FILE_2026, **caps: int):
    return parse_statewise_workbook(workbook_bytes(rows), name, **{**CAPS, **caps})


def code_of(rows: list[list[object]], name: str = FILE_2026, **caps: int) -> str:
    with pytest.raises(CollectorError) as caught:
        parse(rows, name, **caps)
    return caught.value.code


# --- Test 1: totals are CGST + SGST + IGST, cess excluded ----------------------------------


def test_the_contract_is_named() -> None:
    assert LAYOUT_CONTRACT == "gst-statewise-1"
    assert STATE_CODES["telangana"] == "TG"  # matches config/universe.toml


def test_national_and_state_totals_are_the_three_components_without_cess() -> None:
    parsed = parse(build_rows())
    got = {(v.entity, v.period_date): v.value for v in parsed.values}
    expected = {}
    for label_index, label in enumerate(LABELS):
        if label not in CODES_WITH_NATIONAL:
            continue  # the ignored "Other Territory" row
        for month_index, month_end in enumerate(MONTH_ENDS):
            expected[(CODES_WITH_NATIONAL[label], month_end)] = total(label_index, month_index)
    assert got == expected
    assert parsed.gaps == 0
    # April, Maharashtra: CGST 1000 + SGST 1001 + IGST 2000.5. The fixture's cess (999) is
    # non-zero, so a total that summed it would be 5000.5.
    assert got[("MH", MONTH_ENDS[0])] == Decimal("4001.5")
    assert CESS_VALUE != 0


def test_series_keys_and_metadata() -> None:
    assert gst_national_key() == "gst.national.total_ex_cess"
    assert gst_state_key("TG") == "gst.state.TG.total_ex_cess"
    assert series_meta("gst.state.TG.total_ex_cess") == {
        "source": "gst_statistics_xlsx",
        "metric": "gst_cgst_sgst_igst_ex_cess",
        "entity": "TG",
        "unit": "inr_crore",
        "frequency": "monthly",
        "collection_mode": "file_vintage",
    }
    assert series_meta(gst_national_key())["entity"] == "IN"
    assert trends_key("DMart Ready") == "trends.dmart_ready.IN"
    assert trends_key("  Zomato!! ") == "trends.zomato.IN"
    assert series_meta("trends.dmart_ready.IN")["collection_mode"] == "manual_export"
    for bad in ("gst.state.tg.total_ex_cess", "apple.x", "trends.DMart.IN"):
        with pytest.raises(ValueError):
            series_meta(bad)
    with pytest.raises(ValueError):
        gst_state_key("Telangana")


# --- Test 2: the layout contract fails loudly ------------------------------------------------


def test_an_unknown_header_cell_is_a_layout_mismatch() -> None:
    rows = build_rows()
    rows[2].append("Remarks")
    assert code_of(rows) == "layout_mismatch"


def test_a_month_missing_a_component_is_a_layout_mismatch() -> None:
    rows = build_rows()
    rows[2][column(3, "SGST")] = None  # July has no SGST column
    assert code_of(rows) == "layout_mismatch"


def test_a_month_outside_the_files_fiscal_year_is_a_layout_mismatch() -> None:
    rows = build_rows(months=(*MONTHS_2026, "Apr-2027"))
    assert code_of(rows) == "layout_mismatch"
    # And a file whose name names another year refuses the same months.
    assert code_of(build_rows(), name="statewise_GST_collection_2025-26.xlsx") == "layout_mismatch"


def test_an_unknown_row_label_is_a_layout_mismatch() -> None:
    rows = build_rows()
    rows.append(["Atlantis", *([1] * (len(rows[2]) - 1))])
    assert code_of(rows) == "layout_mismatch"


def test_a_text_value_cell_is_a_layout_mismatch() -> None:
    rows = build_rows()
    rows[body_row("Gujarat")][column(1, "IGST")] = "n/a"
    assert code_of(rows) == "layout_mismatch"


def test_a_text_cess_cell_is_a_layout_mismatch_even_though_cess_is_never_summed() -> None:
    rows = build_rows()
    rows[body_row("Gujarat")][column(1, "CESS")] = "n/a"
    assert code_of(rows) == "layout_mismatch"


def test_a_duplicate_state_row_is_a_layout_mismatch() -> None:
    rows = build_rows()
    rows.append(list(rows[body_row("Gujarat")]))
    assert code_of(rows) == "layout_mismatch"


def test_a_missing_header_row_is_a_layout_mismatch() -> None:
    rows = build_rows()
    rows[2][0] = "Region"
    assert code_of(rows) == "layout_mismatch"


def test_no_crore_marker_in_the_first_five_rows_is_units_unknown() -> None:
    assert code_of(build_rows(title="SYNTHETIC TEST FIXTURE - not real data (Rs. in lakh)")) == (
        "units_unknown"
    )
    rows = build_rows(title="SYNTHETIC TEST FIXTURE - not real data")
    for _ in range(5):
        rows.insert(1, [])
    rows.append(["Other Territory", "crore"])  # a marker below row 5 does not count
    assert code_of(rows) == "units_unknown"


@pytest.mark.parametrize("gap", [None, "-", "  "])
def test_an_empty_or_dash_cell_is_a_counted_gap_with_no_row(gap: object) -> None:
    rows = build_rows()
    rows[body_row("Telangana")][column(6, "IGST")] = gap  # October, Telangana
    parsed = parse(rows)
    got = {(v.entity, v.period_date) for v in parsed.values}
    assert ("TG", MONTH_ENDS[6]) not in got  # never a zero, never carried forward
    assert ("TG", MONTH_ENDS[5]) in got
    assert ("KA", MONTH_ENDS[6]) in got
    assert parsed.gaps == 1
    assert len(parsed.values) == 5 * len(MONTHS_2026) - 1


def test_a_cess_gap_is_not_a_gap_in_the_total() -> None:
    rows = build_rows()
    rows[body_row("Telangana")][column(6, "CESS")] = "-"
    parsed = parse(rows)
    assert parsed.gaps == 0
    assert len(parsed.values) == 5 * len(MONTHS_2026)


def test_a_body_row_with_no_label_is_a_layout_mismatch() -> None:
    rows = build_rows()
    rows.append([None, 5])
    assert code_of(rows) == "layout_mismatch"


# --- Test 3: size guards run before openpyxl ---------------------------------------------------


def _forbid_openpyxl(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("openpyxl must not open a refused body")

    monkeypatch.setattr(openpyxl, "load_workbook", refuse)


def test_a_body_over_the_byte_cap_is_refused_before_parsing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = workbook_bytes(build_rows())
    _forbid_openpyxl(monkeypatch)
    with pytest.raises(CollectorError) as caught:
        parse_statewise_workbook(
            data, FILE_2026, max_bytes=len(data) - 1, max_unzipped_bytes=100_000_000
        )
    assert caught.value.code == "response_too_large"


def test_a_zip_that_inflates_past_the_cap_is_refused_before_parsing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", b"0" * 5_000_000)  # tiny compressed
    bomb = buffer.getvalue()
    assert len(bomb) < 100_000
    _forbid_openpyxl(monkeypatch)
    with pytest.raises(CollectorError) as caught:
        parse_statewise_workbook(
            bomb, FILE_2026, max_bytes=10_000_000, max_unzipped_bytes=1_000_000
        )
    assert caught.value.code == "unzipped_too_large"


def test_bytes_that_are_not_a_zip_are_a_parse_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _forbid_openpyxl(monkeypatch)
    with pytest.raises(CollectorError) as caught:
        parse_statewise_workbook(b"<html>blocked</html>", FILE_2026, **CAPS)
    assert caught.value.code == "parse_error"
