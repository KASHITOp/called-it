"""The public paper: determinism, provenance, fidelity to the ledger, and the build's read-only rule."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from tests.ledger_fixtures import FROZEN_SEQ6
from tests.site.support import REPO_ROOT, check_provenance, copy_root, load_build

EXPECTED_PAGES = {
    "index.html",
    "ledger.html",
    "verify.html",
    "rules.html",
    "corrections.html",
    "grading.html",
    "backtest.html",
    "what-is-this.html",
    "about.html",
    "desk-dmart.html",
    "desk-titan.html",
    "desk-eternal.html",
}


def _tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _ledger() -> list[dict]:
    raw = (FROZEN_SEQ6 / "ledger.jsonl").read_bytes()
    return [json.loads(line) for line in raw.split(b"\n")[:-1]]


def test_the_sections_are_built(pages: dict[str, str]) -> None:
    assert set(pages) == EXPECTED_PAGES


def test_two_builds_of_the_same_inputs_are_byte_identical(tmp_path: Path) -> None:
    build = load_build()
    root = copy_root(tmp_path / "root")
    build.build(root, tmp_path / "a")
    build.build(root, tmp_path / "b")
    a, b = _tree(tmp_path / "a"), _tree(tmp_path / "b")
    assert list(a) == list(b)
    for name in a:
        assert a[name] == b[name], name


def test_the_build_reads_no_clock() -> None:
    code = (REPO_ROOT / "site" / "build.py").read_text(encoding="utf-8")
    for forbidden in (
        "datetime.now",
        "date.today",
        "time.time(",
        "utcnow",
        "import random",
        "uuid",
        "os.environ",
    ):
        assert forbidden not in code, forbidden


def test_the_build_never_writes_its_inputs(tmp_path: Path) -> None:
    root = copy_root(tmp_path / "root")
    before = {
        rel: hashlib.sha256((root / rel).read_bytes()).hexdigest()
        for rel in (
            "ledger/ledger.jsonl",
            "PREREGISTRATION.md",
            "config/universe.toml",
            "data/actuals/actuals.csv",
        )
    }
    load_build().build(root, tmp_path / "out")
    after = {rel: hashlib.sha256((root / rel).read_bytes()).hexdigest() for rel in before}
    assert before == after


def test_every_rendered_number_carries_a_source_and_a_timestamp(pages: dict[str, str]) -> None:
    for name, text in pages.items():
        checker = check_provenance(text)
        assert checker.violations == [], (name, checker.violations[:10])
        assert checker.bad_attrs == [], (name, checker.bad_attrs[:10])
        assert checker.literal_misuse == [], (name, checker.literal_misuse)


def test_the_provenance_check_catches_a_bare_number() -> None:
    bare = "<main><p>We were right 97% of the time.</p></main>"
    assert check_provenance(bare).violations
    wrapped = '<main><p>We said <span data-src="ledger/ledger.jsonl, seq 1" data-ts="2026-11-26T09:51:33Z">21,031.59</span></p></main>'
    assert check_provenance(wrapped).violations == []
    unsourced = '<p><span data-src="trust me" data-ts="soon">42</span></p>'
    assert check_provenance(unsourced).bad_attrs
    fake_literal = "<p data-literal>42</p>"
    checker = check_provenance(fake_literal)
    assert checker.literal_misuse and checker.violations


def test_the_front_page_shows_the_current_head(pages: dict[str, str]) -> None:
    head = len(_ledger()) - 1
    assert re.search(rf"Ledger head: <span[^>]*>seq {head}</span>", pages["index.html"])


def test_every_locked_value_appears_with_its_own_ledger_line(pages: dict[str, str]) -> None:
    build = load_build()
    for record in _ledger():
        if record["record_kind"] != "prediction":
            continue
        value = build.inr(record["point_inr_cr"])
        pattern = rf'data-src="ledger/ledger.jsonl, seq {record["seq"]}"[^>]*>{re.escape(value)}<'
        assert re.search(pattern, pages["ledger.html"]), record["seq"]
        assert re.search(pattern, pages[f"desk-{record['ticker'].lower()}.html"]), record["seq"]


def test_the_ledger_page_lists_every_record_newest_first(pages: dict[str, str]) -> None:
    seqs = [
        int(s)
        for s in re.findall(
            r'<p class="entry__seq"><span[^>]*>seq (\d+)</span>', pages["ledger.html"]
        )
    ]
    assert seqs == list(range(len(_ledger()) - 1, -1, -1))
    assert "A gap is not a lock." in pages["ledger.html"]


def test_published_data_files_are_byte_copies(built_site: Path, built_root: Path) -> None:
    pairs = {
        "ledger/ledger.jsonl": "ledger/ledger.jsonl",
        "rules/PREREGISTRATION.md": "PREREGISTRATION.md",
        "rules/universe.toml": "config/universe.toml",
        "data/quarterly_revenue.csv": "data/seed/quarterly_revenue.csv",
        "data/actuals.csv": "data/actuals/actuals.csv",
    }
    for published, source in pairs.items():
        assert (built_site / published).read_bytes() == (built_root / source).read_bytes(), (
            published
        )
    for sub in ("snapshots", "proofs"):
        for p in (built_root / "ledger" / sub).iterdir():
            assert (built_site / "ledger" / sub / p.name).read_bytes() == p.read_bytes()
    manifest = json.loads((built_site / "verify-manifest.json").read_text())
    assert manifest["proofs"] == sorted(
        p.name for p in (built_root / "ledger" / "proofs").iterdir()
    )
    assert manifest["snapshots"] == sorted(
        p.name for p in (built_root / "ledger" / "snapshots").iterdir()
    )


def test_rules_page_matches_seq0_hashes(pages: dict[str, str]) -> None:
    rules = _ledger()[0]
    page = pages["rules.html"]
    assert rules["document_sha256"] in page and rules["universe_sha256"] in page
    assert (
        hashlib.sha256((REPO_ROOT / "PREREGISTRATION.md").read_bytes()).hexdigest()
        == rules["document_sha256"]
    )
    assert "MISMATCH" not in page
    assert page.count('<strong class="pass">match</strong>') == 2


def test_a_changed_rules_file_is_shown_as_a_mismatch(tmp_path: Path) -> None:
    root = copy_root(tmp_path / "root")
    (root / "config" / "universe.toml").write_bytes(
        (root / "config" / "universe.toml").read_bytes() + b"# edit\n"
    )
    load_build().build(root, tmp_path / "out")
    assert "MISMATCH" in (tmp_path / "out" / "rules.html").read_text(encoding="utf-8")


def test_proof_badges_use_heights_read_from_the_proof_files(pages: dict[str, str]) -> None:
    import sys

    from tests.site.support import SITE_DIR

    sys.path.insert(0, str(SITE_DIR))
    from ots_read import read_attestations

    heights = []
    for p in sorted((FROZEN_SEQ6 / "proofs").glob("*.ots")):
        heights.extend(read_attestations(p.read_bytes()).bitcoin_heights)
    shown = {
        int(h.replace(",", ""))
        for h in re.findall(r"block <span[^>]*>([\d,]+)</span>", "".join(pages.values()))
    }
    assert shown, "at least one Bitcoin badge is shown while a proof carries an attestation"
    assert shown <= set(heights)


def test_nothing_on_the_site_claims_accuracy(pages: dict[str, str]) -> None:
    text = " ".join(pages.values()).lower()
    for claim in ("accurate", "accuracy of", "track record of", "never wrong", "guaranteed"):
        assert claim not in text, claim


@pytest.mark.parametrize("page", sorted(EXPECTED_PAGES))
def test_not_investment_advice_on_every_page(pages: dict[str, str], page: str) -> None:
    assert "Not investment advice." in pages[page]
