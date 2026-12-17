"""The two explainer pages (/what-is-this, /about): illustrative figures stay inside the EXAMPLE
card, the copy credits the human author only, and the nav, strapline and sitemap list them."""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

from tests.site.support import check_provenance, load_build

NEW = ("what-is-this.html", "about.html")


def test_illustrative_numbers_are_allowed_only_inside_the_example_card() -> None:
    inside = (
        '<section data-example-card><p data-illustrative="true">If it reports 21,500</p></section>'
    )
    assert check_provenance(inside).violations == []
    assert check_provenance(inside).illustrative_misplaced == []
    outside = '<section><p data-illustrative="true">If it reports 21,500</p></section>'
    c = check_provenance(outside)
    assert c.illustrative_misplaced
    assert c.violations  # and the digits are not excused there either
    unmarked = "<section data-example-card><p>If it reports 21,500</p></section>"
    assert check_provenance(unmarked).violations  # the card itself does not excuse numbers


def test_real_pages_keep_illustrative_figures_in_the_card(pages: dict[str, str]) -> None:
    for name, text in pages.items():
        checker = check_provenance(text)
        assert checker.illustrative_misplaced == [], name
        if name != "what-is-this.html":
            assert "data-illustrative" not in text, name
            assert "21,500" not in text and "22,000" not in text, name
    text = pages["what-is-this.html"]
    card = re.search(r"<section class=\"example\".*?</section>", text, re.DOTALL).group(0)
    assert card.count('data-illustrative="true"') == 2
    assert text.count('data-illustrative="true"') == 2
    assert "EXAMPLE" in card.upper()
    outside = text.replace(card, "")
    assert "21,500" not in outside and "22,000" not in outside


def test_example_percentages_are_computed_from_the_live_call(pages: dict[str, str]) -> None:
    text = pages["what-is-this.html"]
    called = Decimal(
        re.search(r"&#8377;<span[^>]*>([\d,]+\.\d\d)</span> crore for", text)
        .group(1)
        .replace(",", "")
    )
    for actual in (Decimal(21500), Decimal(22000)):
        off = (abs(called - actual) / actual * 100).quantize(Decimal("0.1"))
        verdict = "CALLED IT" if off <= 3 else "MISSED"
        assert f"{actual:,}" in text
        assert re.search(
            rf"{actual:,} crore, we were off by {off}%: <strong[^>]*>{verdict}\.", text
        ), (actual, off)


def test_new_pages_are_in_the_nav_the_strapline_and_the_sitemap(
    pages: dict[str, str], built_site: Path
) -> None:
    for name, text in pages.items():
        assert '<a href="what-is-this.html"' in text, name
        assert '<a href="about.html"' in text, name
        assert 'New here? <a href="what-is-this.html">What is this &#8594;</a>' in text, name
    assert 'aria-current="page">What is this?' in pages["what-is-this.html"]
    assert 'aria-current="page">About' in pages["about.html"]
    sitemap = (built_site / "sitemap.xml").read_text(encoding="utf-8")
    base = load_build().SITE_URL
    for name in pages:
        assert f"<loc>{base}{name}</loc>" in sitemap, name


def test_the_copy_credits_the_human_author_and_names_no_tools(pages: dict[str, str]) -> None:
    for name, text in pages.items():
        body = re.sub(r"<[^>]+>", " ", text)
        assert not re.search(
            r"\bclaude\b|\banthropic\b|\bchatgpt\b|\bcopilot\b", body, re.IGNORECASE
        ), name
        assert not re.search(r"\bAI\b|\bLLM\b|artificial intelligence", body), name
    about = pages["about.html"]
    assert "Kartavyaa Patel" in about
    assert "https://github.com/KASHITOp" in about
    assert "https://www.linkedin.com/in/kartavyaapatel" in about
    assert "https://kashitop.github.io/nifty-vol-surface/" in about
    assert "No company named here endorses this paper." in about


def test_the_pipeline_is_six_stations_and_a_watchdog_rail(pages: dict[str, str]) -> None:
    text = pages["what-is-this.html"]
    assert text.count('class="station"') == 6
    for station in ("Collect", "Rulebook", "Forecast", "Seal", "Print", "Grade"):
        assert f"<h3>{station}</h3>" in text, station
    assert 'class="watchdogs"' in text and ">Watchdogs<" in text
