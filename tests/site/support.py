"""Shared helpers for the public-paper tests: load site/build.py by path (the directory is named
``site``, which is also a stdlib module, so it is never imported by package name) and check the
provenance rule on rendered HTML."""

from __future__ import annotations

import importlib.util
import re
import shutil
import sys
from html.parser import HTMLParser
from pathlib import Path

from tests.actuals_helpers import write_actuals
from tests.ledger_fixtures import FROZEN_SEQ6

REPO_ROOT = Path(__file__).resolve().parents[2]
SITE_DIR = REPO_ROOT / "site"
LITERAL_TAGS = {"code", "pre", "kbd"}
# Names that contain digits but are not figures (the hash function). Nothing else is exempt.
NAME_TOKENS = re.compile(r"SHA-256|sha256")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}Z)?$")
SOURCE_PREFIXES = (
    "ledger/",
    "data/",
    "PREREGISTRATION.md",
    "config/",
    "docs/",
    ".github/",
    "GitHub Actions run ",
    "Repository variable ",
    "computed at build time from ledger seq ",
)
# Copied into the temp root of a test build. The ledger comes from an explicit source (a frozen
# fixture by default, never the live head), and data/actuals/ starts with no rows, so the first
# real result the owner records cannot turn a test red.
INPUTS = (
    "PREREGISTRATION.md",
    "config/universe.toml",
    "data/seed/quarterly_revenue.csv",
    "data/backtest/phase3_summary.json",
)


def load_build():
    if "calledit_site_build" in sys.modules:
        return sys.modules["calledit_site_build"]
    spec = importlib.util.spec_from_file_location("calledit_site_build", SITE_DIR / "build.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["calledit_site_build"] = module
    spec.loader.exec_module(module)
    return module


def copy_root(dest: Path, ledger: Path = FROZEN_SEQ6) -> Path:
    """A private copy of every build input, so a test can change one without touching the repo.

    ``ledger`` is the ledger directory to build from: a frozen fixture (tests/ledger_fixtures.py)
    for any test that asserts specific records, or ``live_ledger_dir()`` for a live invariant.
    """
    shutil.copytree(ledger, dest / "ledger")
    for rel in INPUTS:
        src = REPO_ROOT / rel
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, target)
        else:
            shutil.copyfile(src, target)
    write_actuals(dest)
    return dest


class ProvenanceChecker(HTMLParser):
    """Collects every text node that contains a digit without provenance."""

    VOID = frozenset(
        {"meta", "link", "br", "hr", "img", "input", "circle", "line", "polyline", "rect", "path"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, dict]] = []
        self.violations: list[str] = []
        self.bad_attrs: list[str] = []
        self.literal_misuse: list[str] = []
        self.illustrative_misplaced: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        a = dict(attrs)
        if "data-literal" in a and tag not in LITERAL_TAGS:
            self.literal_misuse.append(tag)
        if a.get("data-illustrative") == "true" and not any(
            "data-example-card" in x for _, x in self.stack
        ):
            self.illustrative_misplaced.append(
                f"<{tag} data-illustrative> outside the EXAMPLE card"
            )
        if "data-src" in a or "data-ts" in a:
            src, ts = a.get("data-src") or "", a.get("data-ts") or ""
            if not src.startswith(SOURCE_PREFIXES) or not TS_RE.match(ts):
                self.bad_attrs.append(f"<{tag} data-src={src!r} data-ts={ts!r}>")
        if tag not in self.VOID:
            self.stack.append((tag, a))

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.stack.pop()

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        if not re.search(r"[0-9]", NAME_TOKENS.sub("", data)):
            return
        tags = [t for t, _ in self.stack]
        if "script" in tags or "style" in tags:
            return
        in_card = any("data-example-card" in a for _, a in self.stack)
        for tag, a in self.stack:
            if "data-src" in a and "data-ts" in a:
                return
            # Made-up figures are allowed only when marked AND inside the EXAMPLE card.
            if a.get("data-illustrative") == "true" and in_card:
                return
            if "data-literal" in a and tag in LITERAL_TAGS:
                return
        self.violations.append(f"{'/'.join(tags[-3:])}: {data.strip()[:80]!r}")


def check_provenance(html_text: str) -> ProvenanceChecker:
    checker = ProvenanceChecker()
    checker.feed(html_text)
    checker.close()
    return checker
