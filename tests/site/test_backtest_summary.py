"""The backtest summary the paper prints: its totals are the sums of its rows, it names its source
commit and report hash, and the paper labels every figure BACKTEST with provenance."""

from __future__ import annotations

import json
import re
from decimal import Decimal

from tests.site.support import REPO_ROOT, check_provenance

SUMMARY = REPO_ROOT / "data" / "backtest" / "phase3_summary.json"


def _summary() -> dict:
    return json.loads(SUMMARY.read_text(encoding="utf-8"))


def test_the_totals_equal_the_per_company_sums() -> None:
    s = _summary()
    for key in ("folds", "baseline_hits", "ridge_v1_hits"):
        assert s["totals"][key] == sum(c[key] for c in s["companies"]), key


def test_the_total_mape_is_the_fold_weighted_mean_of_the_company_mapes() -> None:
    """MAPE is a mean over folds, so the overall figure is the fold-weighted company mean (the
    inputs are rounded to two places, hence the tolerance)."""
    s = _summary()
    for key in ("baseline_mape_pct", "ridge_v1_mape_pct"):
        weighted = sum(Decimal(c[key]) * c["folds"] for c in s["companies"]) / s["totals"]["folds"]
        assert abs(weighted - Decimal(s["totals"][key])) <= Decimal("0.02"), key


def test_hits_never_exceed_folds() -> None:
    s = _summary()
    for c in s["companies"]:
        assert 0 <= c["baseline_hits"] <= c["folds"]
        assert 0 <= c["ridge_v1_hits"] <= c["folds"]


def test_the_summary_names_its_source_and_says_it_is_a_backtest() -> None:
    s = _summary()
    assert s["kind"] == "BACKTEST"
    assert re.fullmatch(r"[0-9a-f]{7,40}", s["source_commit"])
    assert re.fullmatch(r"[0-9a-f]{64}", s["source_report_sha256"])
    assert s["source_file"] == "reports/backtest-phase3.md"
    assert s["copied_not_recomputed"] is True
    assert s["lock_offset"] == "138h43m"


def test_the_backtest_page_is_labelled_and_sourced(pages: dict[str, str]) -> None:
    s = _summary()
    text = pages["backtest.html"]
    assert "Backtest, not live" in text
    assert "not live results" in text
    assert s["source_commit"] in text and s["source_report_sha256"] in text
    assert 'data-src="data/backtest/phase3_summary.json"' in text
    assert "roughly a coin flip" in text
    checker = check_provenance(text)
    assert checker.violations == [] and checker.bad_attrs == []


def test_the_front_page_and_corrections_carry_the_backtest(pages: dict[str, str]) -> None:
    assert "How good is the baseline? (backtest)" in pages["index.html"]
    assert 'href="backtest.html"' in pages["index.html"]
    assert "Our model lost to our baseline." in pages["corrections.html"]
    assert "Our model lost to our baseline." in pages["index.html"]


def test_the_page_figures_match_the_summary(pages: dict[str, str]) -> None:
    s, text = _summary(), pages["backtest.html"]
    t = s["totals"]
    assert f">{t['baseline_mape_pct']}%<" in text
    assert f">{t['ridge_v1_mape_pct']}%<" in text
    assert f">{t['baseline_hits']}<" in text and f">{t['folds']}<" in text
