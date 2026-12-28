"""SYNTHETIC TEST FIXTURE - not real data. A GSTN-style state-wise workbook built in code.

Every number here is invented and follows a formula so tests can state the expected totals. The
layout follows the DECLARED contract ``gst-statewise-1`` in ``calledit_data.collectors.gst``,
which has not been verified against a real GSTN file (BLOCKERS B-05). Nothing built here is ever
written to a real store: the bytes exist only inside tests.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from decimal import Decimal

TITLE = "SYNTHETIC TEST FIXTURE - not real data (Rs. in crore)"
FILE_2026 = "statewise_GST_collection_2026-27.xlsx"
FILE_2025 = "statewise_GST_collection_2025-26.xlsx"

# Row labels in sheet order; the last one is the national row.
LABELS = ("Maharashtra", "Gujarat", "Telangana", "Karnataka", "Other Territory", "Grand Total")
CODES = {"Maharashtra": "MH", "Gujarat": "GJ", "Telangana": "TG", "Karnataka": "KA"}
CODES_WITH_NATIONAL = {**CODES, "Grand Total": "IN"}
MONTHS_2026 = ("Apr-2026", "May-2026", "Jun-2026", "Jul-2026", "Aug-2026", "Sep-2026", "Oct-2026")
MONTHS_2025 = ("Oct-2025", "Nov-2025")
COMPONENTS = ("CGST", "SGST", "IGST", "CESS")
HEADER_ROW = 3  # 1-based sheet row of the header (title, blank line, header)
CESS_VALUE = 999  # non-zero, so a total that included cess would be visibly wrong


def cell_value(label_index: int, month_index: int, component: str) -> int | float:
    """The invented figure for one cell: ints for CGST, SGST and CESS, a float for IGST."""
    base = 1000 + 100 * label_index + 10 * month_index
    return {"CGST": base, "SGST": base + 1, "IGST": 2 * base + 0.5, "CESS": CESS_VALUE}[component]


def total(label_index: int, month_index: int) -> Decimal:
    """CGST + SGST + IGST for one cell block, cess excluded (P-02)."""
    return sum(
        (Decimal(repr(cell_value(label_index, month_index, c))) for c in COMPONENTS[:3]),
        Decimal(0),
    )


def build_rows(
    months: Sequence[str] = MONTHS_2026, labels: Sequence[str] = LABELS, title: str = TITLE
) -> list[list[object]]:
    """Title, blank line, header, one row per label. Tests edit the returned cells to break it."""
    header: list[object] = ["State/UT"]
    for month in months:
        header.extend(f"{month} {component}" for component in COMPONENTS)
    rows: list[list[object]] = [[title], [], header]
    for label_index, label in enumerate(labels):
        row: list[object] = [label]
        for month_index in range(len(months)):
            row.extend(cell_value(label_index, month_index, c) for c in COMPONENTS)
        rows.append(row)
    return rows


def column(month_index: int, component: str) -> int:
    """0-based column of one month's component."""
    return 1 + 4 * month_index + COMPONENTS.index(component)


def body_row(label: str, labels: Sequence[str] = LABELS) -> int:
    """0-based index into ``build_rows`` output of a label's row."""
    return HEADER_ROW + list(labels).index(label)


def workbook_bytes(rows: Sequence[Sequence[object]]) -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "SYNTHETIC"
    for row in rows:
        sheet.append(list(row))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def default_workbook(months: Sequence[str] = MONTHS_2026) -> bytes:
    return workbook_bytes(build_rows(months))
