"""Cheap stand-ins for a Lighthouse run: contrast of the design tokens, landmarks and labels, no
external requests, and a size budget."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from tests.ledger_fixtures import FROZEN_SEQ6
from tests.site.support import SITE_DIR

CSS = (SITE_DIR / "static" / "paper.css").read_text(encoding="utf-8")


def _token(name: str) -> str:
    match = re.search(rf"--{name}:\s*(#[0-9a-fA-F]{{6}})", CSS)
    assert match, name
    return match.group(1)


def _luminance(hex_color: str) -> float:
    def channel(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("fg", ["ink", "ink-soft", "stamp", "seal"])
@pytest.mark.parametrize("bg", ["paper", "paper-deep"])
def test_text_colours_meet_wcag_aa(fg: str, bg: str) -> None:
    assert contrast(_token(fg), _token(bg)) >= 4.5, (fg, bg)


def test_inverted_button_meets_wcag_aa() -> None:
    assert contrast(_token("paper"), _token("ink")) >= 4.5


def test_each_page_has_language_landmarks_one_h1_and_a_skip_link(pages: dict[str, str]) -> None:
    for name, text in pages.items():
        assert '<html lang="en-IN">' in text, name
        assert text.count("<h1") == 1, name
        for landmark in ("<header", "<nav", '<main id="main">', "<footer"):
            assert landmark in text, (name, landmark)
        assert 'href="#main"' in text, name
        assert 'name="viewport"' in text, name


def test_every_graphic_has_a_text_alternative(pages: dict[str, str]) -> None:
    for name, text in pages.items():
        for svg in re.findall(r"<svg\b[^>]*>.*?</svg>", text, flags=re.DOTALL):
            assert 'role="img"' in svg and "<title" in svg, name
        for img in re.findall(r"<img\b[^>]*>", text):
            assert re.search(r'\salt="[^"]+"', img), (name, img)
        assert True


def test_every_form_control_is_labelled(pages: dict[str, str]) -> None:
    text = pages["verify.html"]
    for control in re.findall(r'<input[^>]*id="([^"]+)"', text):
        assert f'<label for="{control}"' in text, control


def test_no_external_requests_and_no_inline_script(pages: dict[str, str]) -> None:
    for name, text in pages.items():
        assert "Content-Security-Policy" in text, name
        for tag in re.findall(r"<(?:script|link|img|iframe)\b[^>]*>", text):
            assert not re.search(r'(?:src|href)="(?:https?:)?//', tag), (name, tag)
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", text), name
        assert "<iframe" not in text and "google" not in text.lower(), name


def test_js_makes_no_cross_origin_calls() -> None:
    for path in (SITE_DIR / "static").glob("*.js"):
        code = path.read_text(encoding="utf-8")
        assert "http://" not in code and "https://" not in code, path.name
        assert "localStorage" not in code and "document.cookie" not in code, path.name


def test_size_budget(built_site: Path) -> None:
    total = sum(p.stat().st_size for p in built_site.rglob("*") if p.is_file())
    assert total < 1_000_000, total
    for page in built_site.glob("*.html"):
        assert page.stat().st_size < 100_000, page.name
    assert (built_site / "static" / "paper.css").stat().st_size < 20_000
    js = sum(p.stat().st_size for p in (built_site / "static").glob("*.js"))
    assert js < 25_000, js


def test_ots_reader_agrees_with_the_opentimestamps_library() -> None:
    lib = pytest.importorskip("opentimestamps.core.timestamp")
    from opentimestamps.core.notary import BitcoinBlockHeaderAttestation
    from opentimestamps.core.serialize import BytesDeserializationContext

    sys.path.insert(0, str(SITE_DIR))
    from ots_read import read_attestations

    for proof in sorted((FROZEN_SEQ6 / "proofs").glob("*.ots")):
        blob = proof.read_bytes()
        detached = lib.DetachedTimestampFile.deserialize(BytesDeserializationContext(blob))
        expected = sorted(
            {
                a.height
                for _, a in detached.timestamp.all_attestations()
                if isinstance(a, BitcoinBlockHeaderAttestation)
            }
        )
        got = read_attestations(blob)
        assert list(got.bitcoin_heights) == expected, proof.name
        assert got.digest == detached.file_digest.hex(), proof.name


def test_ots_reader_digest_is_the_hash_of_its_ledger_line() -> None:
    import hashlib

    sys.path.insert(0, str(SITE_DIR))
    from ots_read import read_attestations

    lines = (FROZEN_SEQ6 / "ledger.jsonl").read_bytes().split(b"\n")[:-1]
    for proof in sorted((FROZEN_SEQ6 / "proofs").glob("*.ots")):
        seq = int(proof.stem)
        assert (
            read_attestations(proof.read_bytes()).digest == hashlib.sha256(lines[seq]).hexdigest()
        )
