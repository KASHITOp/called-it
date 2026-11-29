---
phase: 02-the-record-runs-itself
plan: "05"
subsystem: collectors
tags: [forward-collection, apple, httpx, tenacity, protego, robots, run-log, leakage]
status: complete

requires:
  - phase: 02-the-record-runs-itself
    provides: forward_collected store rules and the insert-only collector_runs log (02-02)
provides:
  - collectors package (sources, http, robots, apple, forward) that Plan 02-06 extends through the registry
  - config/sources.toml (unhashed collector configuration)
  - nowcast collect --forward and nowcast runs
  - Apple chart rank and charted flag, and the batched iTunes rating count, as forward-collected rows
affects: [02-06 Play and careers, 02-07 collect.yml, 02-10 watchdog expected_runs]

requirements-completed: [DATA-04, DATA-05]

actuals:
  tokens: 36000
  tasks: 3
  commits: 4
plan_head_before: 33977ec3fc88371b578a6ec1eb7869f5a9a1fa87
commits: 4
plan_head_after: e938f8070145489d07a44a478aaa5b07b7ad3fbd

key-files:
  created:
    - data/src/calledit_data/collectors/__init__.py
    - data/src/calledit_data/collectors/sources.py
    - data/src/calledit_data/collectors/http.py
    - data/src/calledit_data/collectors/robots.py
    - data/src/calledit_data/collectors/apple.py
    - data/src/calledit_data/collectors/forward.py
    - config/sources.toml
    - tests/data/collector_helpers.py
    - tests/data/test_collect_cli.py
    - tests/data/test_collectors_apple.py
    - tests/data/test_collectors_http.py
    - tests/data/test_robots.py
    - tests/fixtures/forward/apple_top_free_in_RECORDED.json
    - tests/fixtures/forward/itunes_lookup_RECORDED.json
    - tests/fixtures/forward/robots_texts.py
  modified:
    - nowcaster/src/nowcaster/cli.py

key-decisions:
  - "Run-log sources follow what Plan 02-10 expects: apple_rss with subject * and apple_lookup with one subject per app id; the CLI source name is apple (one registry runner produces both)"
  - "A robots refusal or unreadable robots.txt is status unavailable (healthy to the watchdog), not failed; a dead network therefore shows as unavailable robots_unreadable because robots.txt is the first request to each host"
  - "Series keys carry the configured country: apple.top_free_in.charted.<id>, apple.top_free_in.rank.<id>, apple.rating_count.in.<id>"
  - "Allow-list is derived from the three fetched endpoints only; careers and terms URLs never widen it, and the config model rejects http, IP literals, credentials, ports and queries on endpoints"
  - "An unexpected exception inside a runner becomes a failed row with code internal_error so one parser bug cannot stop another source"

metrics:
  duration: two sessions (interrupted by a rate limit)
  completed: 2026-11-29
---

# Phase 2 Plan 05: Collector foundation and the Apple source Summary

**`uv run nowcast collect --forward` fetches the India top-free chart and one batched iTunes lookup through a hardened HTTP path (https allow-list, no redirects, byte cap, retry on 5xx and timeouts only, protego robots gate that fails closed) and stores charted flag, rank and rating count as forward-collected rows with honest receipt-time availability; every attempt writes a run-log row and every failure writes zero observations. `nowcast runs` lists the log.**

## Accomplishments

- **Task 1 (tracer), 62ffdf4.** `sources.py` (strict frozen pydantic models for config/sources.toml), `http.py` (allow-listed streaming fetch, `CollectorError` with a fixed code vocabulary), `forward.py` (`run_forward`, one transaction per source, run rows, source registry), `apple.py` chart, config file, `nowcast collect` and `nowcast runs`, and the recorded RSS fixture.
- **Task 2 (TDD), 9bd17ec RED then 9772fd2 GREEN.** tenacity retry (up to 4 attempts: timeouts, transport errors, 5xx; 4xx, redirects and oversized bodies never retried), `robots.py` (protego, 404/410 means no restrictions, anything else unreadable and fail closed, cached per host per run), the batched lookup collector with per-app `not_found` and `parse_error` rows, and a failed batch writing one row per subject.
- **Task 3, e938f80.** Hardening tests: allow-list, redirects, endless-body streaming cut, receipt-time ordering with a stepping clock, store refusal, secret-free CLI output on every error path, live-context guard, no override options. One code change: a store refusal now keeps the original code of subjects that had already failed or were unavailable.

## Fixtures

- `tests/fixtures/forward/apple_top_free_in_RECORDED.json`: **RECORDED**. A real response fetched 2026-11-29 with the project User-Agent, feed metadata intact, `results` cut to the first 50 entries so ranks are the genuine list positions (Blinkit 6, Zomato 15, District 49; DMart Ready, Tanishq and CaratLane absent).
- `tests/fixtures/forward/itunes_lookup_RECORDED.json`: **RECORDED**. A real lookup response for the six configured ids, each result trimmed to a few keys (trackId, trackName, bundleId, userRatingCount and similar); values are the real ones.
- `tests/fixtures/forward/robots_texts.py`: the Apple RSS and iTunes robots files are the **real whole files** (2026-11-29); the Play text is an excerpt from the research notes. Real iTunes robots has `Disallow: /*/lookup?` and a Googlebot group; the documented `/lookup?id=...` form passes it and `/in/lookup?...` does not.

## Verification

| Check | Result |
|-------|--------|
| `pytest tests/data tests/leakage/test_no_ambient_clock.py -m "not postgres"` | 335 passed before Task 3; Task 3 files 49 passed |
| `ruff check .` | clean |
| `git diff --exit-code 1f4c9a3 -- PREREGISTRATION.md config/universe.toml` | unchanged |
| `nowcast collect --help` lists `--forward`, `--source`, `--sources`; `nowcast runs --help` exits 0 | yes |
| Full suite `pytest -q -m "not postgres"` | 986 passed, 43 deselected (Postgres), 495 s |

## Deviations from Plan

1. **[Rule 3] Added `tests/data/collector_helpers.py`.** Shared respx routes, plan and stepping clock for four test files; not in the plan's file list. No source behaviour depends on it.
2. **Dead-network acceptance wording.** The plan says that with every route raising a connection error the CLI exits 3 with failed rows. Task 2 requires an unreadable robots.txt (including a network error) to be `unavailable`, and robots.txt is requested first, so that scenario exits 0 with `robots_unreadable` unavailable rows. The exit 3 with failed rows and no traceback is proven for the case where robots.txt answers and the content routes raise connection errors. Both are tested.
3. **`--source` takes the registry name `apple`;** `nowcast runs --source` filters on the run-log source (`apple_rss`, `apple_lookup`).
4. **Task 3 tests passed on first run.** The hardening was built into Tasks 1 and 2, so there was no separate RED for Task 3 apart from the store-refusal code fix.
5. The full-suite and Postgres runs: Postgres tests are not run locally (no TEST_DATABASE_URL); this plan adds none.

## Interface notes for Plan 02-06 and 02-10

- Register `play` and `careers` in `forward.registry()`; a runner takes a `SourceContext` (plan, client, policy, clock, gate, sleep) and returns `SubjectResult`s. `fetch(..., max_bytes=...)` already supports a per-call cap and `sleep` is injectable. `cli.py` needs no change: it builds the plan from config and rejects a ticker that is not an enabled company.
- Expected healthy-day run pairs for the watchdog: `("apple_rss", "*")` and `("apple_lookup", <app id>)` for each distinct configured app id.
- Tests monkeypatch `calledit_data.collectors.http.DEFAULT_WAIT` to avoid real backoff; the CLI deliberately has no option for it.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model: T-02-16 to T-02-21 are mitigated and tested (allow-list and redirect refusal, streaming size cap, zero rows on every failure path, 4xx requested once and a fail-closed robots gate, live-write guard before any request, class-name-only error output).

## Self-Check: PASSED

- Created files exist (sources.py, http.py, robots.py, apple.py, forward.py, config/sources.toml, four test files, three fixtures, collector_helpers.py).
- Commits 62ffdf4, 9bd17ec, 9772fd2 and e938f80 are ancestors of HEAD.
- PREREGISTRATION.md and config/universe.toml untouched; STATE.md and ROADMAP.md not modified.
