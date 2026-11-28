"""Pinned-stack smoke tests for the Phase 2 collector dependencies (Plan 02-01).

These prove, once, that the five human-approved packages work together on Python 3.12 so later
plans can import them without rediscovering any of it:

1. the installed versions equal the exact pins (httpx stays on 0.28.1, never the day-old 0.29.0);
2. the retry policy shape: a 5xx is retried, a 403 never is (CONTEXT D-13);
3. protego honours the wildcard robots rules that the 3.12 stdlib parser ignores;
4. importing the Play parser changes the process-wide TLS context, and restoring it works;
5. only ``collectors/play.py`` may ever import the Play library.

No test touches the network.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import textwrap
from importlib.metadata import version
from pathlib import Path

import httpx
import pytest
import respx
from protego import Protego
from tenacity import (
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_none,
)

from tests.conftest import REPO_ROOT

PINS = {
    "httpx": "0.28.1",
    "tenacity": "9.2.1",
    "google-play-scraper": "1.2.7",
    "protego": "0.7.0",
    "respx": "0.23.1",
}

USER_AGENT_TOKEN = "called-it-nowcaster"

# Inline excerpts of the real robots.txt rules recorded in 02-RESEARCH (live probes 2026-11).
APPLE_ROBOTS = """\
User-agent: *
Disallow: /search*
Disallow: /*/lookup?
Disallow: /WebObjects/*
"""

PLAY_ROBOTS = """\
User-agent: *
Disallow: /store/apps/datasafety*
Disallow: /store/search
Disallow: /store/xhr
Disallow: /apps
Disallow: /store/getreviews
"""

DATA_SRC = REPO_ROOT / "data" / "src"
NOWCASTER_SRC = REPO_ROOT / "nowcaster" / "src"
PLAY_WRAPPER = DATA_SRC / "calledit_data" / "collectors" / "play.py"


# --- 1. pins --------------------------------------------------------------------------------


@pytest.mark.parametrize("package, pinned", sorted(PINS.items()))
def test_installed_version_equals_the_pin(package: str, pinned: str) -> None:
    assert version(package) == pinned


# --- 2. retry policy shape ------------------------------------------------------------------


def _is_server_error(exc: BaseException) -> bool:
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code >= 500


def _fetch_with_retry(client: httpx.Client, url: str) -> httpx.Response:
    """Stand-in for the production retry policy built in Plan 02-05 (not that policy itself).

    3 attempts, no waiting, retry only a raised HTTP status of 500 or above. A 4xx (a 403 above
    all) is never retried: it is a block, and the project does not fight blocks.
    """
    for attempt in Retrying(
        stop=stop_after_attempt(3),
        wait=wait_none(),
        retry=retry_if_exception(_is_server_error),
        reraise=True,
    ):
        with attempt:
            response = client.get(url)
            response.raise_for_status()
    return response


def test_retry_policy_retries_503_then_succeeds() -> None:
    url = "https://example.test/feed"
    with respx.mock(assert_all_called=True) as router:
        route = router.get(url).mock(
            side_effect=[
                httpx.Response(503),
                httpx.Response(503),
                httpx.Response(200, json={"ok": True}),
            ]
        )
        with httpx.Client() as client:
            response = _fetch_with_retry(client, url)
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert route.call_count == 3


def test_retry_policy_never_retries_a_403() -> None:
    url = "https://example.test/blocked"
    with respx.mock(assert_all_called=True) as router:
        route = router.get(url).mock(return_value=httpx.Response(403))
        with httpx.Client() as client, pytest.raises(httpx.HTTPStatusError) as caught:
            _fetch_with_retry(client, url)
    assert caught.value.response.status_code == 403
    assert route.call_count == 1


# --- 3. robots wildcards --------------------------------------------------------------------


def test_protego_honours_wildcard_rules_the_stdlib_parser_ignores() -> None:
    apple = Protego.parse(APPLE_ROBOTS)
    play = Protego.parse(PLAY_ROBOTS)

    base = "https://example.test"
    assert apple.can_fetch(f"{base}/lookup?id=1&country=in", USER_AGENT_TOKEN)
    assert not apple.can_fetch(f"{base}/in/lookup?id=1", USER_AGENT_TOKEN)
    assert play.can_fetch(f"{base}/store/apps/details?id=x&hl=en&gl=in", USER_AGENT_TOKEN)
    assert not play.can_fetch(f"{base}/store/apps/datasafety?id=x", USER_AGENT_TOKEN)


# --- 4. TLS context restore -----------------------------------------------------------------

TLS_PROBE = textwrap.dedent(
    """\
    import ssl

    original = ssl._create_default_https_context
    from google_play_scraper.features.app import parse_dom  # noqa: F401
    ssl._create_default_https_context = original
    print("TLS_CONTEXT_RESTORED" if ssl._create_default_https_context is original else "TLS_LEAKED")
    """
)


def test_play_parser_import_leaves_the_tls_context_restored() -> None:
    """Runs in a fresh interpreter: the import-time side effect must not leak into the suite."""
    result = subprocess.run(
        [sys.executable, "-I", "-c", TLS_PROBE],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "TLS_CONTEXT_RESTORED"


# --- 5. single importer of the Play library -------------------------------------------------


def imports_play_library(source: str) -> list[int]:
    """Line numbers of every import of ``google_play_scraper`` (any form), by ast."""
    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module]
        else:
            continue
        if any(n == "google_play_scraper" or n.startswith("google_play_scraper.") for n in names):
            lines.append(node.lineno)
    return lines


def source_files(*roots: Path) -> list[Path]:
    return sorted(p for root in roots for p in root.rglob("*.py"))


def test_only_the_play_wrapper_may_import_the_play_library() -> None:
    files = source_files(DATA_SRC, NOWCASTER_SRC)
    assert len(files) >= 20, "source trees not found: the scan would pass vacuously"
    offenders = sorted(
        f"{path.relative_to(REPO_ROOT).as_posix()}:{line}"
        for path in files
        if path != PLAY_WRAPPER
        for line in imports_play_library(path.read_text(encoding="utf-8"))
    )
    assert not offenders, f"google_play_scraper imported outside collectors/play.py: {offenders}"


@pytest.mark.parametrize(
    "source",
    [
        "import google_play_scraper\n",
        "import google_play_scraper as gps\n",
        "from google_play_scraper import app\n",
        "from google_play_scraper.features.app import parse_dom\n",
        "import google_play_scraper.features.app\n",
        "def f():\n    from google_play_scraper import app\n",
    ],
    ids=["plain", "alias", "from", "from-dotted", "dotted", "function-local"],
)
def test_play_import_scanner_detects_planted_violations(source: str) -> None:
    assert imports_play_library(source)


def test_play_import_scanner_ignores_prose_and_look_alikes() -> None:
    source = '''
"""Mentions google_play_scraper in prose only."""
import google_play_scraper_extras
from calledit_data.collectors import play
NOTE = "import google_play_scraper"
'''
    assert imports_play_library(source) == []
