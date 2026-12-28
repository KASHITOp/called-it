"""Results-day helper: draft an actuals row from a filing PDF, and check the files before a commit.

    uv run python scripts/grade_actuals.py row --ticker DMART --quarter Q3FY27 \
        --pdf results.pdf --url https://... --page 9 --unit crore --filed 2027-01-09 \
        --line "Revenue from operations=18100.88" [--write]
    uv run python scripts/grade_actuals.py check

``row`` hashes the PDF, converts the unit and prints the row with ``verified=N``. With ``--write``
it also appends the row to data/actuals/actuals.csv. It never marks a row verified.
``check`` prints what the paper will say. It reads the ledger and never writes it.

Exit codes: 0 fine, 1 a row is refused, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import sys
from decimal import Decimal
from pathlib import Path

from calledit_data.calendar.fiscal import FiscalQuarter
from nowcaster.actuals import (
    ACTUALS_FIELDS,
    ACTUALS_FILE,
    UNITS_PER_CRORE,
    ActualsError,
    grade_book,
    load_actuals,
    parse_public_time,
    printed_total_cr,
)
from nowcaster.official import load_ledger
from nowcaster.universe import load_universe

REPO_ROOT = Path(__file__).resolve().parents[1]
SANITY_GAP = Decimal("0.25")


def _seed_figure(root: Path, ticker: str, quarter: str) -> str | None:
    with (root / "data/seed/quarterly_revenue.csv").open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            if (row["ticker"], row["fiscal_quarter"]) == (ticker, quarter):
                return row["revenue_cr"]
    return None


def cmd_row(args: argparse.Namespace) -> int:
    lines = []
    for text in args.line:
        label, sep, amount = text.rpartition("=")
        if not sep:
            print(f"--line needs 'label=amount', got {text!r}", file=sys.stderr)
            return 2
        lines.append(f"{label.strip()} = {amount.strip().replace(',', '')}")
    printed = f"{' + '.join(lines)} [INR {args.unit}]"
    try:
        quarter = FiscalQuarter.parse(args.quarter)
        revenue = printed_total_cr(args.ticker, printed)
        parse_public_time(args.filed)
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    if not args.pdf.is_file() or not args.pdf.read_bytes().startswith(b"%PDF"):
        print(f"refused: {args.pdf} is not a PDF file", file=sys.stderr)
        return 2
    row = {
        "ticker": args.ticker,
        "fiscal_quarter": quarter.label,
        "revenue_from_operations_cr": f"{revenue:.2f}",
        "source_url": args.url,
        "source_doc": args.pdf.name,
        "pdf_page": str(args.page),
        "printed_label": printed,
        "available_at": args.filed,
        "sha256": hashlib.sha256(args.pdf.read_bytes()).hexdigest(),
        "verified": "N",
        "verified_by": "",
    }
    buffer = io.StringIO()
    csv.DictWriter(buffer, ACTUALS_FIELDS, lineterminator="\n").writerow(row)
    print(buffer.getvalue(), end="")
    print("\nBefore you change N to Y, the SAME line of the SAME table must also show:")
    for back, name in ((-4, "same quarter last year"), (-1, "previous quarter")):
        label = quarter.shift(back).label
        figure = _seed_figure(args.root, args.ticker, label)
        print(f"  {name} ({label}): {figure or 'not in our seed file'} crore")
    if args.write:
        target = args.root / ACTUALS_FILE
        old = target.read_bytes()
        joint = b"" if old.endswith(b"\n") else b"\n"
        target.write_bytes(old + joint + buffer.getvalue().encode("utf-8"))
        print(f"\nadded to {ACTUALS_FILE} with verified=N")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    offsets = {
        c.ticker: c.reveal_offset_days
        for c in load_universe(args.root / "config/universe.toml").enabled()
    }
    try:
        book = load_actuals(args.root, offsets)
        graded = grade_book(load_ledger(args.root / "ledger/ledger.jsonl"), book, offsets)
    except ActualsError as exc:
        print("REFUSED. The paper will not rebuild until this is fixed:")
        for problem in exc.problems:
            print(f"  {problem}")
        return 1
    for line in book.refused:
        print(f"NOT GRADED  {line}")
    for g in graded:
        a = g.actual
        print(f"\n{a.ticker} {a.quarter.label}: {g.verdict}")
        print(f"  reported   {a.revenue_cr} crore ({a.source_doc}, page {a.pdf_page})")
        if g.call.official is not None:
            p = g.call.official.payload
            print(
                f"  we called  {p['point_inr_cr']} crore (seq {g.call.official.seq}, {p['locked_at']})"
            )
            print(f"  error      {g.grade.error * 100:+.2f}% ({g.grade.direction})")
            if g.grade.abs_error > SANITY_GAP:
                print("  CHECK THE PAGE: over 25% apart. Right unit? Consolidated? Quarter column?")
        for note in g.call.notes:
            print(f"  note       {note}")
        for flag in g.flags:
            print(f"  FLAG       {flag}")
        for r in g.restatements:
            print(f"  restated   {r.revenue_cr} crore (shown only, the grade does not change)")
    done = {g.key for g in graded}
    waiting = [t for t in offsets if t not in {k[0] for k in done}]
    if waiting:
        print(f"\nawaiting results: {', '.join(waiting)}")
    # A draft row with a mistake in it is worth fixing before it is marked Y.
    return 1 if any(not r.endswith("unverified, so not graded") for r in book.refused) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    row = sub.add_parser("row", help="draft one actuals row from a filing PDF")
    row.add_argument("--ticker", required=True, choices=("DMART", "TITAN", "ETERNAL"))
    row.add_argument("--quarter", required=True)
    row.add_argument("--pdf", required=True, type=Path)
    row.add_argument("--url", required=True)
    row.add_argument("--page", required=True, type=int)
    row.add_argument("--unit", required=True, choices=tuple(UNITS_PER_CRORE))
    row.add_argument("--filed", required=True, help="2027-01-09 or 2027-01-09T19:42:00+05:30")
    row.add_argument("--line", required=True, action="append", help="'printed label=amount'")
    row.add_argument("--write", action="store_true", help="append it to the actuals file")
    sub.add_parser("check", help="check the files and print the grades")
    args = parser.parse_args(argv)
    return cmd_row(args) if args.command == "row" else cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
