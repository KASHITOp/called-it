---
phase: 02-the-record-runs-itself
plan: "06"
subsystem: collectors
tags: [forward-collection, play, careers, httpx, robots, parse-dom, tls, run-log]
status: complete

requires:
  - phase: 02-the-record-runs-itself
    provides: collectors package, SourceContext and registry, robots gate, run log (02-05)
provides:
  - collectors/play.py: Play app-details rating count and score for six packages (DATA-06)
  - collectors/careers.py: three unavailable careers decisions, zero requests (DATA-07)
  - config/sources.toml: play section, six play_apps, three careers entries
  - docs/FORWARD-SOURCES.md: per-source endpoint, robots and terms reading, availability basis, fallback
affects: [02-07 collect.yml, 02-10 watchdog expected_runs]

requirements-completed: [DATA-06, DATA-07]

actuals:
  tokens: 45000
  tasks: 2
  commits: 3
plan_head_before: c7ec65e30ab5ba0c0fc5cae9f8f7baf703bf2d8f
commits: 3
plan_head_after: 6bcbbc8aea1e87e375d00d3f468c645a327db537

key-files:
  created:
    - data/src/calledit_data/collectors/play.py
    - data/src/calledit_data/collectors/careers.py
    - docs/FORWARD-SOURCES.md
    - tests/data/test_collectors_play.py
    - tests/data/test_collectors_careers.py
  modified:
    - data/src/calledit_data/collectors/forward.py
    - config/sources.toml
    - tests/data/collector_helpers.py
    - tests/data/test_collect_cli.py
    - tests/data/test_collectors_http.py

key-decisions:
  - "Run-log sources match Plan 02-10: play_details with subject the package id, careers with subject the ticker"
  - "Series keys play.rating_count.<package> and play.score.<package>; careers have no series at all"
  - "The Play library is a pure parser on bytes httpx fetched; the TLS context is saved before the import and restored in a finally block"
  - "Careers status unavailable is a healthy run (exit 0), a Play failure is failed (exit 3)"
  - "A robots refusal on play.google.com makes all six packages unavailable with one robots request and zero page requests; the gap sleep happens only between real page requests"

metrics:
  duration: one session (the wall clock includes a long machine suspension)
  completed: 2026-11-30
---

# Phase 2 Plan 06: Play details and the careers decisions Summary

**`nowcast collect --forward` now also stores, for each of six Play packages, the rating count and the score from the public app-details page (httpx fetch, robots gate, 8 MB cap, 3 second gap, library used only as a parser, TLS context restored), and records DMART, ETERNAL and TITAN careers as `unavailable` with a reason code and zero HTTP requests. `docs/FORWARD-SOURCES.md` documents every source.**

## Accomplishments

- **Task 1 (tracer), 412453a.** `play.py`: for each `play_apps` entry the robots gate is asked about the exact details URL, the page is fetched through the shared `fetch` with the per-source cap, `parse_dom(dom, package, url)` runs inside a try block (any exception becomes `parse_error`), and the result is validated strictly (score finite and 0 to 5, rating count a non-negative integer, bool rejected, both present). Two forward-collected rows per package (`play.rating_count.<package>`, `play.score.<package>`, values `Decimal` from the number's text, `source_ref` the details URL, receipt time read after the body, IST date as `period_date`). Config: `[play]` and the six `[[play_apps]]` entries. The CLI needed no change: it builds the plan from config.
- **Task 2 (TDD), RED 152dba4 then GREEN 6bcbbc8.** `careers.py` returns one `unavailable` result per careers entry carrying the configured reason code, imports no network library and never touches the client. Config has the three entries (DMART `no_public_feed`, ETERNAL `terms_prohibit`, TITAN `terms_unverified`, all `checked_on = 2026-11-27`). `docs/FORWARD-SOURCES.md` written. Play failure-path tests, the careers tests and two all-source CLI tests were added.
- `http.py` already had the per-call `max_bytes` parameter from Plan 02-05, so it is unchanged here.

## Verification

| Check | Result |
|-------|--------|
| `pytest tests/data tests/leakage/test_no_ambient_clock.py -m "not postgres"` | 445 passed |
| `pytest tests/ledger/test_live_rules_hashes.py` | 4 passed |
| `pytest tests/data/test_dependency_stack.py` | passes (play.py is the only importer; TLS probe restored) |
| Full suite `pytest -q -m "not postgres"` | 1053 passed, 43 deselected (Postgres, not run locally; this plan adds none) |
| `ruff check .` | clean |
| `git diff --exit-code 1f4c9a3 -- PREREGISTRATION.md config/universe.toml` | unchanged |
| `nowcaster/src/nowcaster/cli.py` | not touched |
| `grep -c com.grofers.customerapp config/sources.toml` / `terms_unverified` / `store/search` in play.py | 1 / 1 / 0 |

## Tests worth naming

- Real `parse_dom` on a page with no data ends as six failed `parse_error` rows and zero observations.
- 15 implausible parser outputs (missing keys, None, out of range, NaN, inf, bool, strings, float ratings) each write nothing.
- 503 is retried (4 attempts per package), 403 requested once per package, robots disallow gives `unavailable` with zero page requests, an unreadable robots file fails closed, an oversized page is `response_too_large`.
- Careers run with an empty respx router: `router.calls` is empty (no robots request either); an ast scan of `careers.py` for network modules with planted-violation and look-alike self-checks; config rejects any status but `unavailable`, a missing reason and unknown reason codes.
- No `open_roles`, `totalHits`, Naukri, LinkedIn or JobSpy text anywhere under `collectors/`.
- CLI: all sources with Play returning 403 writes Apple, writes no Play row, shows careers as unavailable and exits 3; healthy run exits 0 with 16 run rows and 27 series.

## Deviations from Plan

1. **[Rule 1] Existing Apple tests assumed Apple was the only source.** With `play` registered, `run()` and the CLI tests that run every source no longer matched (unmocked Play host, exact run-row counts, the allow-list set, a test that scanned every collector file for the Play import). Changes: `run()` in `tests/data/collector_helpers.py` now defaults to `only=["apple"]`; the allow-list test expects `play.google.com`; the single-importer test now asserts the importer list is exactly `["play.py"]`; the two dead-network CLI tests expect the Play and careers rows; the "company not enabled" CLI test no longer re-declares `[play]` (the file already has it); the "careers URL never widens the allow-list" test cuts the real careers entries before appending its synthetic one. No source behaviour changed.
2. **[Rule 3] Shared Play helpers** (`mock_play`, `fake_parse_dom`, package ids, chosen numbers) were put in `tests/data/collector_helpers.py` rather than in the Play test file, because the CLI tests need them too.
3. `http.py` is in the plan's file list but needed no change (the per-call byte cap already existed).
4. The score is stored to six decimal places by the store's quantisation, so a score such as 4.4251237 is stored as 4.425124; the test asserts the quantised value.

## Notes for later plans

- Expected healthy-day run pairs for the watchdog (02-10): `("apple_rss", "*")`, `("apple_lookup", <app id>)` per distinct id, `("play_details", <package id>)` for each of the six, `("careers", <ticker>)` for DMART, ETERNAL, TITAN. Careers rows are `unavailable` by decision and healthy.
- Reachability from GitHub-hosted runners is still unverified for Apple and Play (Plan 02-07's rehearsal dispatch records it). Nothing in this plan touched the network.
- The Titan terms URL in the config (`titancompany.in/terms-%26-condtions`) is copied from the research notes, including its spelling; it is documentation only and is never requested.

## Known Stubs

None.

## Threat Flags

None beyond the plan's threat model. T-02-22 (careers: no network code, tested by ast scan and an empty router; Play: robots gate on the details path only, fail closed, no chart/search/review/data-safety URL built), T-02-23 (strict validation, `parse_error`, zero rows), T-02-24 (library as parser only, TLS context restored, single importer) are mitigated and tested. No install was made.

## Self-Check: PASSED

- Created files exist: play.py, careers.py, FORWARD-SOURCES.md, test_collectors_play.py, test_collectors_careers.py, config/sources.toml entries.
- Commits 412453a, 152dba4 and 6bcbbc8 are ancestors of HEAD.
- PREREGISTRATION.md, config/universe.toml, nowcaster cli.py, STATE.md and ROADMAP.md untouched.
