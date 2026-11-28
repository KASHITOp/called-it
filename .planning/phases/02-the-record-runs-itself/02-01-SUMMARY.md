---
phase: 02-the-record-runs-itself
plan: "01"
subsystem: infra
tags: [uv, httpx, tenacity, respx, protego, google-play-scraper, supply-chain, robots]
status: complete

requires:
  - phase: 01-first-baseline-only-lock
    provides: uv workspace (data, nowcaster), exact-pin style, tests/ layout, AST scanner style
provides:
  - exact pins for httpx, tenacity, google-play-scraper, protego (data) and respx (root dev group)
  - regenerated uv.lock; `uv sync --locked` passes
  - tests/data/test_dependency_stack.py (17 test cases) guarding pins, retry shape, robots wildcards, TLS restore, single Play importer
affects: [02-05 collectors and robots gate, 02-06 Play wrapper, every workflow that runs uv sync --locked]

actuals:
  tokens: 3500
  tasks: 2
  commits: 1
plan_head_before: c23ce3912780bdbf1c7ace5e287e42413e7ea185
commits: 1
plan_head_after: fb709c2bd765c86085baf6bdaccc034ee18e5a47

tech-stack:
  added: [httpx==0.28.1, tenacity==9.2.1, google-play-scraper==1.2.7, protego==0.7.0, respx==0.23.1]
  patterns:
    - "Play library is imported only by collectors/play.py, with ssl._create_default_https_context saved and restored around the import (AST-enforced)"
    - "Retry only HTTP status >= 500 (and timeouts); a 4xx, above all a 403, is never retried"

key-files:
  created: [tests/data/test_dependency_stack.py]
  modified: [data/pyproject.toml, pyproject.toml, uv.lock]

key-decisions:
  - "httpx stays on 0.28.1; 0.29.0 (published 2026-11-26) deliberately not adopted for an unattended daily job"
  - "protego 0.7.0 approved over a hand-written matcher; the stdlib robotparser on 3.12 ignores wildcard rules"

requirements-completed: [DATA-05, DATA-06, DATA-07]

duration: 30min
completed: 2026-11-29
---

# Phase 2 Plan 01: Pin the collector stack Summary

**Five human-approved PyPI packages pinned exactly and locked, with a 17-case smoke test proving the 5xx-only retry shape, protego wildcard matching, the Play-parser TLS-context restore and the single-importer rule on Python 3.12.**

## Human checkpoint (Task 1)

Task 1 was a blocking human legitimacy checkpoint (`gate="blocking-human"`). The predecessor agent presented the evidence table (all five names, PyPI source links, `protego` -> github.com/scrapy/protego) and returned it to the orchestrator. No pin was written and nothing was installed before the reply.

The human's reply, recorded verbatim:

> approved

Meaning all five approved: httpx==0.28.1 (0.29.0 deliberately NOT adopted), tenacity==9.2.1, respx==0.23.1, google-play-scraper==1.2.7, protego==0.7.0. No package was dropped.

## Task 2 (tracer): pins, lock, smoke tests

- `data/pyproject.toml`: added `httpx==0.28.1`, `tenacity==9.2.1`, `google-play-scraper==1.2.7`, `protego==0.7.0`.
- `pyproject.toml` dev group: added `respx==0.23.1`.
- `uv lock` added only new packages (httpx, httpcore, h11, anyio, certifi, idna, tenacity, google-play-scraper, protego, respx); no existing pin moved. `uv sync --locked` exits 0.
- `tests/data/test_dependency_stack.py` covers: installed versions equal the pins (5 cases); 503, 503, 200 is retried to success in 3 calls; a 403 is called once and surfaces; protego allows `/lookup?id=1&country=in` and `/store/apps/details?...` and refuses `/in/lookup?id=1` and `/store/apps/datasafety?id=x`; a `python -I` subprocess shows the TLS default context restored after the `parse_dom` import (stdout is a fixed marker); an AST scan proves nothing under `data/src` or `nowcaster/src` imports `google_play_scraper` except `collectors/play.py`, with planted-violation and look-alike self-checks.
- Verification: `uv run pytest tests/data/test_dependency_stack.py -q` 17 passed; `tests/leakage/test_no_ambient_clock.py` 25 passed; `uv run ruff check .` clean; full `uv run pytest -q -m "not postgres"` 668 passed, 36 deselected.
- Observed during development: importing `google_play_scraper.features.app` does replace `ssl._create_default_https_context` (the identity check was False before restoring), confirming the research finding behind T-02-02.

## Deviations from Plan

None - plan executed exactly as written.

Operational note (not a deviation): the continuation worktree started on an older ancestor commit (6e4cd2c) with no commits of its own, so it was reset to the required base c23ce39 before any work, as instructed.

## Threat model

T-02-01 (supply chain): batch human checkpoint passed before any install, exact `==` pins, `uv.lock` committed, `uv sync --locked` verified. T-02-02 (TLS side effect): subprocess restore test plus single-importer AST test. T-02-03 (day-old httpx): pin test asserts 0.28.1.

## Known Stubs

None.

## Threat Flags

None. No new network endpoints, auth paths or schema changes; `PREREGISTRATION.md` and `config/universe.toml` untouched.

## Self-Check: PASSED

- FOUND: tests/data/test_dependency_stack.py, uv.lock, data/pyproject.toml, pyproject.toml
- FOUND: commit fb709c2 is an ancestor of HEAD
- `grep -c "httpx==0.28.1" data/pyproject.toml` = 1; `grep -c "respx==0.23.1" pyproject.toml` = 1
