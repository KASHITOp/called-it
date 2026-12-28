"""Fixture actuals and fixture ledger records for the grading tests. Every number here is made up
and only ever written to a temp directory, never to data/actuals/ or ledger/."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path

from nowcaster.actuals import (
    ACTUALS_FIELDS,
    ACTUALS_FILE,
    RESTATEMENTS_FILE,
    REVEALS_FIELDS,
    REVEALS_FILE,
)
from nowcaster.ledger.canonical import canonicalize

OFFSETS = {"DMART": 1, "TITAN": 2, "ETERNAL": 7}
FILED = {"DMART": "2027-01-09", "TITAN": "2027-02-04", "ETERNAL": "2027-01-20"}


def printed(ticker: str, crore: str) -> str:
    """The label for a figure printed in crore; Titan's is split over its two lines."""
    if ticker == "TITAN":
        rest = f"{float(crore) - 500:.2f}"
        return f"Sale of products/services = {rest} + Other operating revenues = 500.00 [INR crore]"
    return f"Revenue from operations = {crore} [INR crore]"


def actual(ticker: str = "DMART", crore: str = "20600.00", **over: str) -> dict[str, str]:
    row = {
        "ticker": ticker,
        "fiscal_quarter": "Q3FY27",
        "revenue_from_operations_cr": crore,
        "source_url": f"https://filings.example.org/{ticker.lower()}.pdf",
        "source_doc": f"{ticker} Q3FY27 results.pdf",
        "pdf_page": "9",
        "printed_label": printed(ticker, crore),
        "available_at": FILED[ticker],
        "sha256": hashlib.sha256(ticker.encode()).hexdigest(),
        "verified": "Y",
        "verified_by": "fixture",
    }
    return row | over


def reveal(ticker: str, revealed_at: str, **over: str) -> dict[str, str]:
    return {
        "ticker": ticker,
        "fiscal_quarter": "Q3FY27",
        "revealed_at": revealed_at,
        "what": "fixture early reveal",
        "source_url": "https://filings.example.org/early.pdf",
        "verified": "Y",
        "verified_by": "fixture",
    } | over


def write_actuals(
    root: Path,
    actuals: list[dict] = (),
    restatements: list[dict] = (),
    reveals: list[dict] = (),
) -> Path:
    for file, fields, rows in (
        (ACTUALS_FILE, ACTUALS_FIELDS, actuals),
        (RESTATEMENTS_FILE, ACTUALS_FIELDS, restatements),
        (REVEALS_FILE, REVEALS_FIELDS, reveals),
    ):
        text = io.StringIO()
        writer = csv.DictWriter(text, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        target = root / file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.getvalue().encode("utf-8"))
    return root


def append_lock(ledger: Path, ticker: str, locked_at: str, **over: str) -> int:
    """Append one correctly chained prediction (or gap) for ``ticker``; return its seq."""
    path = ledger / "ledger.jsonl"
    lines = path.read_bytes().split(b"\n")[:-1]
    records = [json.loads(line) for line in lines]
    base = next(
        r
        for r in reversed(records)
        if r["record_kind"] == "prediction" and r.get("ticker") == ticker
    )
    seq = len(lines)
    if over.get("record_kind") == "gap":
        keep = ("scheme", "ticker", "isin", "fiscal_quarter", "model_version", "rules_seq")
        keep += ("rules_hash", "universe_sha256", "code_git_sha", "run_id")
        record = {k: base[k] for k in keep}
        record |= {
            "reason_code": "missing_seed_quarter",
            "missing_quarters": "Q2FY27",
            "attempted_at": locked_at,
            "lock_kind": "weekly",
        }
    else:
        record = base | {"locked_at": locked_at, "data_cutoff": locked_at, "lock_kind": "final"}
        blob = (ledger / "snapshots" / f"{base['seq']}.json").read_bytes()
        (ledger / "snapshots" / f"{seq}.json").write_bytes(blob)
    record |= over
    record |= {"seq": str(seq), "prev_hash": hashlib.sha256(lines[-1]).hexdigest()}
    path.write_bytes(b"\n".join([*lines, canonicalize(record).encode("ascii")]) + b"\n")
    return seq
