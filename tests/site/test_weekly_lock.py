"""Weekly-lock readiness: the first live weekly lock appends seq 4-6 (lock_kind weekly, DMART,
ETERNAL, TITAN). Build the paper from the FROZEN seq 0-3 fixture with exactly that shape appended
(never the live ledger, whose head moves) and assert the
front page moves on to them: they are the latest calls, the edition date is the latest locked_at,
the kind reads "weekly lock", and the proof badge says pending until a Bitcoin proof exists."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.ledger_fixtures import FROZEN_SEQ3
from tests.site.support import REPO_ROOT, check_provenance, copy_root, load_build

WEEKLY_AT = "2026-12-22T06:07:41Z"  # Tue 22 Dec 2026, 11:37 IST
WEEKLY = (  # seq, ticker, isin, point (crore), growth, reveal
    (4, "DMART", "INE192R01011", "21555.55", "0.192345", "2027-01-01T18:30:00Z"),
    (5, "ETERNAL", "INE758T01015", "29444.44", "0.801234", "2027-01-06T18:30:00Z"),
    (6, "TITAN", "INE280A01028", "36111.11", "0.420987", "2027-01-01T18:30:00Z"),
)
# Pending attestation: 0x00, tag 83dfe30d2ef90c8e, varbytes(varbytes(calendar uri)).
_OTS_MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"


def _canonical(record: dict[str, str]) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":")).encode("ascii")


def _weekly_records(
    prev_raw: bytes, template: dict[str, str], snapshots: dict[int, str]
) -> list[bytes]:
    out: list[bytes] = []
    prev = prev_raw
    for seq, ticker, isin, point, growth, reveal in WEEKLY:
        record = dict(template)
        record.update(
            seq=str(seq),
            ticker=ticker,
            isin=isin,
            point_inr_cr=point,
            baseline_inr_cr=point,
            growth=growth,
            earliest_plausible_reveal=reveal,
            lock_kind="weekly",
            locked_at=WEEKLY_AT,
            data_cutoff=WEEKLY_AT,
            run_id=str(50000000000 + seq),
            prev_hash=hashlib.sha256(prev).hexdigest(),
            feature_snapshot_sha256=snapshots[seq],
            labels="none",
            pair_status="none",
            breaks_in_window="gst2.0",
        )
        raw = _canonical(record)
        out.append(raw)
        prev = raw
    return out


def _fixture(root: Path) -> Path:
    ledger = root / "ledger" / "ledger.jsonl"
    lines = ledger.read_bytes().split(b"\n")
    assert lines[-1] == b""
    records = [ln for ln in lines if ln]
    template = json.loads(records[1])
    snapshots: dict[int, str] = {}
    for seq in (4, 5, 6):
        blob = (root / "ledger" / "snapshots" / f"{seq - 3}.json").read_bytes()
        (root / "ledger" / "snapshots" / f"{seq}.json").write_bytes(blob)
        snapshots[seq] = hashlib.sha256(blob).hexdigest()
    new = _weekly_records(records[-1], template, snapshots)
    ledger.write_bytes(b"\n".join([*records, *new]) + b"\n")
    return root


def _build(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    root = _fixture(copy_root(tmp_path / "root", ledger=FROZEN_SEQ3))
    out = tmp_path / "out"
    load_build().build(root, out)
    return root, {p.name: p.read_text(encoding="utf-8") for p in out.glob("*.html")}


def test_the_fixture_is_a_valid_ledger_by_the_repository_verifier(tmp_path: Path) -> None:
    root = _fixture(copy_root(tmp_path / "root", ledger=FROZEN_SEQ3))
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "verify_ledger.py"),
            str(root / "ledger" / "ledger.jsonl"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert "result: PASS (7 records, head seq=6" in proc.stdout, proc.stdout


@pytest.fixture()
def built(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    return _build(tmp_path)


def test_front_page_shows_the_weekly_locks_as_the_latest_calls(built) -> None:
    _, pages = built
    index = pages["index.html"]
    for seq, _t, _i, point, _g, _r in WEEKLY:
        shown = f"{int(point.split('.')[0]):,}.{point.split('.')[1]}"
        assert shown in index, f"seq {seq} point {shown} missing from the front page"
        assert f">seq {seq}<" in index
    # the superseded dispatch calls are no longer the front page's figures
    for old in ("21,031.59", "35,298.09", "28,978.03"):
        assert old not in index
    assert (
        'Ledger head: <span class="n"' in index
        and ">seq 6<" in index.split("Ledger head:")[1][:600]
    )


def test_the_edition_date_is_the_latest_locked_at(built) -> None:
    _, pages = built
    index = pages["index.html"]
    edition = index.split("Edition of", 1)[1][:400]
    assert "22 Dec 2026" in edition
    assert f'data-ts="{WEEKLY_AT}"' in edition


def test_the_kind_reads_weekly_lock_on_the_cards_and_the_ledger(built) -> None:
    _, pages = built
    index = pages["index.html"]
    assert index.count("<dd>weekly lock</dd>") == 3
    assert "dispatch lock" not in index
    ledger = pages["ledger.html"]
    assert ledger.count("weekly") >= 3
    # newest first: seq 6 is listed before seq 4, which is listed before the dispatch seq 3
    assert ledger.index(">seq 6<") < ledger.index(">seq 4<") < ledger.index(">seq 3<")


def test_the_proof_badge_is_pending_until_a_proof_file_exists(built) -> None:
    root, pages = built
    index = pages["index.html"]
    assert index.count("Proof pending") == 3
    assert "Signed on Bitcoin" not in index
    assert "ON BITCOIN." not in index  # the headline must not claim what no proof shows
    assert "BITCOIN IS STILL THINKING ABOUT IT." in index

    # a submitted-but-unconfirmed proof for seq 4 keeps the badge pending
    raw = (root / "ledger" / "ledger.jsonl").read_bytes().split(b"\n")[4]
    uri = b"https://alice.btc.calendar.opentimestamps.org"
    payload = bytes([len(uri)]) + uri
    blob = (
        _OTS_MAGIC
        + b"\x01\x08"
        + hashlib.sha256(raw).digest()
        + b"\x00"
        + bytes.fromhex("83dfe30d2ef90c8e")
        + bytes([len(payload)])
        + payload
    )
    (root / "ledger" / "proofs" / "4.ots").write_bytes(blob)
    out = root.parent / "out2"
    load_build().build(root, out)
    index2 = (out / "index.html").read_text(encoding="utf-8")
    assert "Proof pending: submitted, waiting for a Bitcoin block." in index2
    assert "Signed on Bitcoin" not in index2


def test_the_weekly_build_still_obeys_the_provenance_rule(built) -> None:
    _, pages = built
    for name, html in pages.items():
        checker = check_provenance(html)
        assert not checker.violations, (name, checker.violations[:3])
        assert not checker.bad_attrs, (name, checker.bad_attrs[:3])
