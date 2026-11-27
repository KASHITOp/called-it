# Phase 2: The Record Runs Itself - Research

**Researched:** 2026-11-27
**Domain:** Unattended GitHub Actions automation around an append-only hash-chained ledger, plus forward-only alternative-data collectors (Apple RSS / iTunes lookup, Google Play details, careers pages), a stdlib-only ledger verifier, a derived "official call", a watchdog, and Postgres CI
**Confidence:** MEDIUM-HIGH (codebase and live-source facts HIGH; GitHub-runner network reachability, one terms question and the full-suite-on-Postgres effort are unverified)

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

Carried forward from Phase 1 (not re-asked): official call = last valid lock (D-31, PREREGISTRATION section 8); fail loudly (Phase 1 D-17); lock runner is `lock.yml` on `main` with concurrency group `ledger` (Phase 1 D-18); early-bound reveal at `D 00:00 IST` (Phase 1 D-27); never backfill a lock at a past time (Phase 1 D-14); `ci-postgres.yml` already runs the `-m postgres` suite (Phase 1 D-29). Decision numbers below are Phase 2's own.

#### Unattended live locks
- **D-01:** A `schedule` trigger on the lock workflow runs `predict` live on `main` with no human `confirm_live`. It runs only if the repo variable `LOCKS_ENABLED` is `true`; otherwise it exits cleanly without writing. The switch pauses every unattended lock without a code change. - **Reversibility:** costly - the schedule and the live-write authority are encoded in the workflow, and PREREGISTRATION section 8 states how live locks run (the Actions workflow on `main`).
- **D-02:** Weekly lock fires **Tuesday 06:00 UTC** (11:30 IST). First scheduled run is 1 Dec if the switch is enabled by then, otherwise 8 Dec 2026. Expect GitHub cron lateness of 5-60 minutes; `locked_at` is always the real clock time.
- **D-03:** Before appending, an unattended lock runs `scripts/verify_ledger.py` on the current ledger and aborts on FAIL, and it also refuses if the rules hash has drifted from seq 0. After appending it re-verifies the new head. It does not run the full test suite on the runner.
- **D-04:** A skipped or failed scheduled lock is never caught up and never backfilled. The watchdog raises an alert and the next scheduled lock proceeds normally. No retries inside a failed lock run.

#### Redundant final lock and alerts
- **D-05:** The final pre-reveal lock has **two independent GitHub Actions cron triggers** in separate workflow files, each safe to run alone (the second sees the first and appends a later lock). Both must fall at least 48h before each earliest plausible reveal: DMART by 29 Dec 2026 18:30 UTC, TITAN by 30 Dec 18:30 UTC, ETERNAL by 4 Jan 2027 18:30 UTC. Exact times are the planner's call, e.g. about 72h and 52h before. Both are on GitHub, so a GitHub-wide cron outage is a shared risk to state plainly. - **Reversibility:** costly - dates and cron expressions are encoded in two workflow files.
- **D-06:** A **daily watchdog workflow** checks that every expected lock exists by its deadline and that the last collector run succeeded. On any failure it fails the run and opens or updates a GitHub issue; GitHub emails the owner on both. No external pager and no extra secret.
- **D-07:** The same daily run does a real Supabase query each day, which also keeps the free project from pausing and gives a 1-2 day warning before each final lock. Unreachable means loud failure (Phase 1 D-17), never a local fallback.
- **D-08:** The dry run happens by about 12 Dec, well before mid-December, using the existing lock.yml **rehearsal mode** (scratch Supabase schema plus scratch ledger dir): fire both final-lock triggers by dispatch, run one deliberate failure to confirm the watchdog opens an issue, then discard everything. It must never touch the live ledger.
- **D-09 (watchdog also upgrades proofs):** The daily watchdog automatically upgrades any pending `.ots` proof. It commits upgraded proofs as `github-actions[bot]`, then runs `scripts/ots_explorer_check.py` on each completed proof (before the reveal bound for its head), and alerts through the same issue if a proof is still pending **48h** after its commit, or if the explorer check fails. A pending proof younger than 48h is not an alert. This replaces the manual `upgrade` dispatch from Phase 1 as the routine path; `ots` runs on the Linux runner only. Upgrade commits touch only `ledger/proofs/*.ots`, never `ledger.jsonl`, and share the `ledger` concurrency group so they never race a lock.

#### Forward collectors
- **D-10:** Daily collection runs at **02:00 UTC** (07:30 IST). A row belongs to the IST date of the fetch; `available_at` is the real fetch time, so there is no lookahead. Every row is flagged `forward-collected`.
- **D-11:** Careers open-roles: at build time, read each company's careers URL, `robots.txt` and terms. Collect only where allowed; the rest are recorded `unavailable` with the reason. No Naukri, LinkedIn or JobSpy.
- **D-12:** Forward data is stored as insert-only rows in the point-in-time store in Supabase. No daily git export. Each lock's `feature_snapshot` hash pins what it saw.
- **D-13:** A failing source retries 5xx and timeouts up to 3 times with backoff (never 403 or captcha), then records `collector_runs` status `failed` with the error and writes **no** rows. Nothing is carried forward and nothing is synthetic.
- **D-14:** Sources stay as already researched: Apple App Store RSS top-free (India) rank plus `itunes.apple.com/lookup` rating count, Play `app()` details once per app per day with a failure flag, no Play chart scraping. One request per app per day with a descriptive User-Agent.

#### Verifier and official call
- **D-15:** `scripts/verify_ledger.py` is a single **stdlib-only** file that re-implements `calledit-ledger-v1` canonicalisation and is tested against the golden vectors. The JS vectors in `web/` remain the second implementation. It does not import `nowcaster`.
- **D-16:** The verifier checks: every line hash and `prev_hash`, seq continuity, each `feature_snapshot` file's SHA-256, `rules_hash` equal to the seq 0 hash, and each `.ots` file's digest equal to its head hash. Offline; explorer checks stay in `ots_explorer_check.py`.
- **D-17:** `nowcast official` derives, per company and quarter, the **last prediction record that is not VOID, locked before `reveal_at` (and before the earliest plausible reveal)**, bound to a valid rules record via its `rules_seq` / `rules_hash` (seq 0 today, not hardcoded, so a future visible rules amendment does not break it). A later gap or refusal never voids an earlier valid prediction; it is shown as a note. No valid lock means "NO OFFICIAL CALL". Derived on read, never stored as a flag. This follows PREREGISTRATION section 8; the `rules_seq` binding and treating a gap record as not a lock are Phase 2 implementation choices consistent with it, to be stated in the docs. - **Reversibility:** one-way - it defines how locked calls are scored.
- **D-18:** Verification runs before and after every lock, in CI on every push, and in the daily watchdog on the public `main` ledger. Any FAIL opens or updates the alert issue.

### Claude's Discretion
- Exact cron minutes for the two final-lock triggers (within the 48h rule), workflow file names, issue labels and titles, `collector_runs` column layout, retry backoff numbers, the Supabase health-query text.
- How `nowcast runs` and `nowcast official` format their output.

### Deferred Ideas (OUT OF SCOPE)
- Seed history back to about Q3 FY23 (12-16 quarters): later phase, ready for the Phase 3 backtest (BACK-01).
- Daily grading and the export commit (OPS-01): Phase 5. Grading (LEDG-08): Phase 4.
- GST 2.0 treatment: Phase 3 (FEAT-03), frozen before the first model lock.
- Considered and not chosen: daily git export of forward data, an external scheduler or pager, paid Supabase.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| DATA-04 | Every collector run logged (`collector_runs`: source, status, rows, error); failure reported plainly; no synthetic data | New insert-only `collector_runs` table (migration 0003, triggers on both backends, db-check coverage); status vocabulary `ok / failed / unavailable`; failed source writes zero observation rows (sections "Architecture Patterns" 1-2, "Common Pitfalls" 1, 2, 9) |
| DATA-05 | Apple App Store India chart rank + rating count, daily, flagged forward-collected | Live-verified: RSS top-free India feed (100 max, rank = list index, absent = not in top 100) and `itunes.apple.com/lookup` (`userRatingCount`) for all six universe app IDs (sections "Standard Stack", "Code Examples" 3) |
| DATA-06 | Daily Play app-details snapshot (rating count, score) with visible failure flag; no chart scraping | Live-verified: `google-play-scraper==1.2.7` `app()` works for six package IDs found; use it as a parser only (its own network layer disables TLS verification process-wide and sends the stdlib default User-Agent) (Pitfall 4, Code Examples 4) |
| DATA-07 | Daily open-role counts from each company's own careers page where robots.txt and terms allow, otherwise `unavailable` | Probed all three: ETERNAL terms prohibit automated access (`unavailable`), DMART careers page is a JavaScript shell with no documented feed (`unavailable`), TITAN `careers.titan.in` (Phenom) embeds a `totalHits` count and its robots.txt allows the page, but its own terms were not found (needs user sign-off) |
| DATA-08 | Forward collectors run daily via GitHub Actions cron from Phase 2 onward | `collect.yml` with `schedule: 0 2 * * *`, own concurrency group, structural test, rehearsal smoke before first live run |
| LEDG-06 | Weekly locks on a schedule; official call derived as last valid lock before `reveal_at` (not a flag) | `schedule` + `LOCKS_ENABLED` gate on `lock.yml`; `official.py` pure derivation over ledger records; `nowcast official` (sections "Architecture Patterns" 3-4, "Common Pitfalls" 5-8) |
| LEDG-11 | Standalone verifier recomputes every hash and the chain from the public export; pass/fail | `scripts/verify_ledger.py` stdlib-only; OTS digest parse verified against the real proofs; every-byte-flip test (Code Examples 1, Validation Architecture) |
| OPS-02 | Final pre-reveal lock redundant, at least 48h before each earliest plausible reveal, heartbeat alert on failure, dry run by mid-December | Two caller workflows with per-company crons computed from the EPR table, `queue: max` concurrency, `nowcast watchdog` + issue upsert, rehearsal dry-run procedure (Architecture Patterns 4-6) |
| OPS-03 | CI runs the full suite (leakage + trigger tests) on SQLite and Postgres | Gap analysis of `ci-postgres.yml`: SQLite job already runs everything; Postgres job runs only `tests/postgres`. Backend-parametrised fixture plan plus effort warning (Open Question 4) |
</phase_requirements>

## Project Constraints (from CLAUDE.md)

Extracted from `./.claude/CLAUDE.md` (treated as locked, same authority as CONTEXT decisions):

- **No lookahead:** `available_at < reveal_date(Q)` on every feature row; walk-forward only; leakage tests must fail on any violation. Forward collectors must therefore stamp `available_at` with the real receipt time and never accept a past instant.
- **Stack pins:** Python 3.12 (uv, `.python-version`), pandas, scikit-learn, httpx 0.28.1, pydantic, typer, pytest 9.2.0, tenacity 9.2.1, respx 0.23.1, hypothesis, time-machine. SQLAlchemy Core + hand-written Alembic (never batch mode on ledger/store tables).
- **Data ethics:** respect robots.txt and ToS; no fighting blocks; never retry a 403 or a captcha; seed CSV fallback only where one exists; never synthesise data and present it as real; report source failures plainly.
- **Immutability:** append-only enforced in code and by DB triggers on both SQLite and Postgres. New tables that are logs of record (`collector_runs`) follow the same rule.
- **Never use:** `INSERT OR REPLACE`, `df.to_sql(if_exists="replace")`, Alembic batch mode on ledger/store tables, `TimeSeriesSplit`, Supabase direct host from CI (IPv6-only; use the session pooler on 5432), tables in the Supabase `public` schema without RLS.
- **Process:** complete paste-ready files; show runnable commands plus output after each phase; run tests before calling a phase done; research/educational only, no buy/sell calls anywhere.
- **GSD workflow:** repo edits go through a GSD command (this research is part of `/gsd-plan-phase`).
- **Existing guard rails inherited from Phase 1 (do not weaken):** `tests/scripts/test_lock_workflow.py` structural guards on `lock.yml`; runner variable names must not collide with Settings field names; `tests/leakage/test_no_ambient_clock.py` (no module under `data/src` or `nowcaster/src` may read the wall clock except `nowcaster/clock.py`); `calledit_data` never imports `nowcaster`.

## Summary

Phase 2 is almost entirely **plumbing around invariants that Phase 1 already froze**. The single most important planning fact is which files are hashed into the live rules record: `PREREGISTRATION.md` and `config/universe.toml` (`stale_fields` in `nowcaster/rules.py` compares both, and `lock.py` refuses to lock if either changed). Any edit to either file, however small, makes every unattended lock refuse until a new visible rules record is appended. Phase 2 must therefore (a) put the new collector configuration (Play package IDs, careers entries) in a **new, unhashed file** `config/sources.toml`, not in `universe.toml` (whose `play_package_ids` is currently empty for all three companies), and (b) document the `nowcast official` implementation choices in a new `docs/` file, not in `PREREGISTRATION.md`.

The second planning fact is **time**: today is Fri 27 Nov 2026. Forward data is unrecoverable once a day is lost, the first weekly Tuesday is 1 Dec, finals fall on 28-29 Dec / 29-30 Dec / 3-4 Jan, and the dry run is due by ~12 Dec. Build order should be: store extension + collectors + daily workflow first (rows start accumulating), verifier in parallel (no dependencies), then `official`, the lock-workflow changes, the final-lock callers and the watchdog, then Postgres CI, then the human-gated rehearsal and the `LOCKS_ENABLED` switch. Merging a `schedule:` workflow to `main` makes it live immediately, so every scheduled workflow must be rehearsed by dispatch first.

Live probes this session resolved the open research flags: all six Apple app IDs resolve on the lookup API and three of the six appear in today's India top-100; all six Play package IDs were found and `app()` returns data for each; of the three careers pages only Titan exposes a machine-readable count (and its terms status needs a human decision), Eternal's terms explicitly prohibit automated access, and DMart's page is a JavaScript shell. DATA-07 therefore legitimately ends with two or three sources recorded `unavailable`, which satisfies the requirement ("otherwise marks the source as unavailable"). The riskiest unknowns are operational: whether GitHub-hosted runner IPs are accepted by Apple, Google Play and Titan (unverifiable from here, so rehearse from Actions), and how much work "full suite on Postgres" is.

**Primary recommendation:** Land the `collector_runs` migration, store extension and `collect.yml` first; keep all new config out of the two hashed files; make the verifier and `official` pure, stdlib-friendly functions over parsed ledger records; use `concurrency: { group: ledger, cancel-in-progress: false, queue: max }` so a pending final lock can never be cancelled by a later pending run; and gate `LOCKS_ENABLED=true` behind a rehearsal of the weekly, both final-lock, watchdog-failure and proof-upgrade paths.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Daily forward collection (fetch, parse, availability stamp) | Scheduler / CI runner (GitHub Actions) calling the Python data layer | Database (Supabase Postgres, insert-only) | No server exists; the runner is the only always-on compute. Parsing lives in `calledit_data.collectors` so it is testable without Actions |
| Run log (`collector_runs`) | Database / Storage | CLI (`nowcast runs`) | Log of record must be insert-only with triggers like the ledger |
| Weekly and final locks | Scheduler / CI runner (`lock.yml` and thin caller workflows) | Database (system of record), git (witness) | PREREGISTRATION s8: live locks run only from the Actions workflow on `main` |
| Hash-chain integrity check | Standalone stdlib script (runs on runner, CI and any laptop) | - | Must not depend on the code it audits (D-15) |
| Official-call derivation | Python domain module (`nowcaster.official`), pure function | CLI now, API/export in Phase 5 | Derived on read, never stored; same function must serve CLI, export and tests |
| OTS stamp / upgrade / explorer check | Scheduler runner (Linux only) | git (proofs committed) | `ots` CLI crashes on Windows; explorer check is network-bound |
| Alerting (watchdog, issue upsert) | Scheduler runner + GitHub Issues | GitHub notification email | D-06: no external pager, no extra secret |
| Source-terms decisions (careers) | Config (`config/sources.toml`) | Docs (`data/SOURCES.md` is Phase 3 DATA-09; use a short Phase 2 note) | Static, human-reviewed facts; no network call for an `unavailable` source |
| CI (SQLite + Postgres suites) | Scheduler / CI runner | Postgres service container | Existing `ci-postgres.yml` |

## Standard Stack

### Core (new dependencies for Phase 2)

| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| httpx | `==0.28.1` | HTTP client for all collectors | Project stack pin. `httpx 0.29.0` was published 2026-11-26 (yesterday); do not adopt a day-old release for an unattended job. 0.28.1 exists (uploaded 2024-12-06) [VERIFIED: pypi.org/pypi/httpx/json] |
| tenacity | `==9.2.1` | Retry 5xx / timeouts with backoff (D-13) | Project stack pin; published 2026-10-07 [VERIFIED: pypi.org JSON API] |
| google-play-scraper | `==1.2.7` | **Parser only**: `google_play_scraper.features.app.parse_dom` | Works against live Play pages today (6/6 package IDs); last release 2024-06-07. Its own `get()` is not used (see Pitfall 4) [VERIFIED: live probe + source read this session] |
| protego | `==0.7.0` | robots.txt matching with `*` / `$` wildcards | Python 3.12's stdlib `urllib.robotparser` ignores wildcard rules (verified below); protego honours them. Source: github.com/scrapy/protego, released 2026-09-21 [VERIFIED: pypi.org JSON API; ran on 3.12.16] - package name discovered by me, so provenance is [ASSUMED] until the user confirms (see audit) |

### Supporting (already in the workspace; no change)

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| SQLAlchemy / Alembic / psycopg | 2.1.9 / 1.20.1 / 3.3.9 | Store, migration 0003 | `collector_runs`, forward observations [VERIFIED: data/pyproject.toml:7-9] |
| typer | 0.29.1 | `collect`, `runs`, `official`, `watchdog` commands | [VERIFIED: nowcaster/pyproject.toml:8] |
| opentimestamps / opentimestamps-client | 0.5.0 / 0.8.0 | `ots upgrade`, explorer check | `--group ots` on the Linux runner [VERIFIED: pyproject.toml:24,28] |
| respx (dev) | `==0.23.1` | Mock httpx in collector tests | CLAUDE.md pin; requires `httpx>=0.25.0` [VERIFIED: pypi.org JSON API] |
| time-machine, hypothesis, pytest | 3.6.0 / 6.170.15 / 9.2.0 | Existing test tooling | [VERIFIED: pyproject.toml:20-22] |

### Alternatives Considered

| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| protego | A 20-line hand-written wildcard matcher | No new dependency, but "don't hand-roll"; needs its own tests against Google/Apple rules. Acceptable fallback if the user rejects protego |
| httpx for Play fetch + library `parse_dom` | `google_play_scraper.app()` directly | Simpler, but sends `Python-urllib` UA (D-14 wants a descriptive one), cannot be timeout/retry-controlled, and flips TLS verification off process-wide on import |
| `config/sources.toml` (unhashed) | Populate `play_package_ids` in `universe.toml` | Changes `universe_sha256`, forcing a new live rules record before the next lock; Phase 3 already needs one amendment (FEAT-03), so Play IDs could be folded in then |
| Thin caller workflows into `lock.yml` (`workflow_call`) | Two self-contained final-lock workflow files | Callers: one proven code path, but `lock.yml` becomes a shared dependency of all three triggers. Self-contained copies: true code independence, ~80 duplicated lines each. See Open Question 1 |

**Installation (planner: one task, then `uv lock`, commit `uv.lock`; CI uses `uv sync --locked`):**
```bash
# data/pyproject.toml dependencies add:
#   "httpx==0.28.1", "tenacity==9.2.1", "google-play-scraper==1.2.7", "protego==0.7.0"
# root pyproject.toml [dependency-groups].dev add:  "respx==0.23.1"
uv lock
uv sync --locked
```

**Version verification:** run this session against the PyPI JSON API: httpx 0.28.1 (2024-12-06) and 0.29.0 (2026-11-26); tenacity 9.2.1 (2026-10-07); respx 0.23.1 (2026-04-08); google-play-scraper 1.2.7 (2024-06-07); protego 0.7.0 (2026-09-21).

## Package Legitimacy Audit

> `gsd-tools query package-legitimacy check --ecosystem pypi ...` was run this session. **The seam rates every PyPI package `SUS`** because it has no PyPI download counts (`weeklyDownloads: null`); even `httpx` came back `SUS`. Registry history, source repos and release counts below are my own checks of the PyPI JSON API. Per protocol, every `SUS` is kept and flagged: the planner must add **one** `checkpoint:human-verify` task before the dependency install (a single batch checkpoint is sufficient; these are the user's own stack pins plus one new name).

| Package | Registry | Age | Downloads | Source Repo | Verdict | Disposition |
|---------|----------|-----|-----------|-------------|---------|-------------|
| httpx | PyPI | first release 2019-07 (77 releases) | n/a (seam) | github.com/encode/httpx | SUS (seam: `too-new` because 0.29.0 landed yesterday; `unknown-downloads`) | Approved at pin `0.28.1` (older, CLAUDE.md-specified). `[WARNING: flagged as suspicious by the seam - verify before using.]` |
| tenacity | PyPI | first release 2016-08 (61 releases) | n/a (seam) | github.com/jd/tenacity | SUS (`unknown-downloads`) | Approved, flagged. CLAUDE.md pin |
| respx | PyPI | first release 2019-11 (48 releases) | n/a (seam) | lundberg.github.io/respx (GitHub lundberg/respx) | SUS (`unknown-downloads`) | Approved, flagged. CLAUDE.md pin |
| google-play-scraper | PyPI | first release 2019-07 (39 releases) | n/a (seam) | github.com/JoMingyu/google-play-scraper | SUS (`unknown-downloads`) | Approved, flagged. CLAUDE.md optional-stack entry; behaviour read from source and exercised live |
| protego | PyPI | first release 2019-07 (16 releases) | n/a (seam) | github.com/scrapy/protego | SUS (`unknown-downloads`) | `[ASSUMED]` provenance (name from my own knowledge of Scrapy's robots parser; existence, repo link and wildcard behaviour verified). Flagged; user confirms at the checkpoint, fallback = hand-written matcher |

**Packages removed due to [SLOP] verdict:** none
**Packages flagged as suspicious [SUS]:** httpx, tenacity, respx, google-play-scraper, protego (seam limitation, see note) - planner inserts one batch `checkpoint:human-verify` before install.
**`postinstall` scripts:** not applicable (PyPI; no install-time script check exists for wheels/sdists in the seam; `signals.postinstall` was `null` for all five).

## Architecture Patterns

### System Architecture Diagram

```
            GitHub Actions scheduler (UTC cron; may delay or drop - shared risk, D-05)
 ┌───────────────┬──────────────────────┬───────────────────────────┬────────────────────────┐
 │ 02:00 daily   │ Tue 06:00 weekly     │ per-company finals A + B  │ daily watchdog ~04:2x  │
 │ collect.yml   │ lock.yml (schedule)  │ final-lock-a.yml / -b.yml │ watchdog.yml           │
 └──────┬────────┴──────────┬───────────┴─────────────┬─────────────┴───────────┬────────────┘
        │ group "collect"   │      group "ledger", cancel-in-progress:false, queue:max (FIFO)    │
        ▼                   ▼                          ▼                         ▼
  nowcast collect      LOCKS_ENABLED gate ──no──► exit 0, nothing written   upgrade job (ledger grp)
   --forward                │yes                                              │ ots upgrade, commit
        │             verify_ledger.py (pre) ──FAIL──► abort, red             │ ots_explorer_check
        │                   │ok                                                ▼
        │             alembic upgrade; db check; seed load                check job (read-only)
        │                   │                                                  │ verify_ledger.py on main
        │             nowcast predict --kind weekly|final [--ticker T]         │ nowcast watchdog (DB query)
        │                   │ append_record (writer lock, hash chain)          │ expected-lock calendar
        │                   ▼                                                  │ collector_runs freshness
        │             export ledger.jsonl + snapshots/  ──► verify (post)      │ proof age / explorer
        │                   │                                                  ▼
        │             git commit + push (git witness) ─► ots stamp -m 2     findings? ──yes──► gh issue
        ▼                   ▼                                                  upsert + job fails (email)
 ┌──────────────────────────────────────────────┐
 │ Supabase Postgres, schema "calledit" (live)   │◄── all writes insert-only, triggers ENABLE ALWAYS
 │  series / observations (forward rows,         │
 │   source_kind=forward_collected)              │
 │  collector_runs (new, 0003)                   │
 │  predictions (hash chain)                     │
 └───────────────┬──────────────────────────────┘
                 │ read: PointInTimeReader(as_of, "live") (leakage gate)
                 ▼
   nowcast official / runs (read-only)  ◄── ledger/ledger.jsonl (public file) for official derivation
```

Reading order for the primary use case: the 02:00 cron fires `collect.yml`, the CLI fetches each source with a retry policy and an injected clock, writes insert-only observations plus one `collector_runs` row per source, and exits 3 if any source failed. Separately the Tuesday cron fires `lock.yml`, which verifies, locks, exports, commits and stamps; the watchdog next morning re-verifies the public ledger, checks every expected lock and collector run, upgrades proofs, and raises one GitHub issue if anything is wrong.

### Recommended Project Structure

```
data/src/calledit_data/collectors/        # NEW (data layer; never imports nowcaster)
├── __init__.py
├── http.py        # make_client(), RetryPolicy (injectable wait), size cap, no-redirect default
├── robots.py      # protego wrapper, fail-closed, cached per run
├── sources.py     # loads config/sources.toml (pydantic, extra=forbid)
├── apple.py       # RSS rank + lookup rating count
├── play.py        # httpx GET + parse_dom, SSL-context restore
├── careers.py     # titan_phenom parser; static "unavailable" decisions
├── runs.py        # RunResult dataclass, collector_runs insert helper
└── forward.py     # run_forward(engine, sources, clock) -> list[RunResult]
data/migrations/versions/0003_collector_runs.py   # hand-written, triggers, RLS (copy 0002 pattern)
config/sources.toml                       # NEW, UNHASHED: Play IDs, careers decisions, UA text
nowcaster/src/nowcaster/official.py       # pure derivation over parsed ledger records
nowcaster/src/nowcaster/watchdog.py       # pure evaluate(now, ledger, runs, proofs, git_times) -> findings
nowcaster/src/nowcaster/cli.py            # + collect, runs, official, watchdog; predict --ticker
scripts/verify_ledger.py                  # stdlib only
.github/workflows/
├── lock.yml                # + schedule (weekly), + workflow_call, verify steps, queue: max, push retry
├── collect.yml             # daily
├── final-lock-a.yml        # crons A, thin caller
├── final-lock-b.yml        # crons B, thin caller
├── watchdog.yml            # daily: upgrade job -> check job
└── ci-postgres.yml         # + verifier step, + full-suite-on-Postgres job (see Open Question 4)
docs/OFFICIAL-CALL.md                     # NEW: Phase 2 implementation choices (NOT PREREGISTRATION.md)
tests/data/test_collectors_*.py, tests/data/test_collector_runs.py
tests/nowcaster/test_official.py, test_watchdog.py
tests/scripts/test_verify_ledger.py, test_final_lock_schedule.py, test_collect_workflow.py, test_watchdog_workflow.py
tests/fixtures/forward/*_RECORDED.json    # recorded real responses, trimmed, labelled
```

### Pattern 1: Insert-only run log with fixed vocabulary

**What:** One `collector_runs` row per (source, subject) attempt, written once at the end of the attempt (insert-only means no "started" row to update later). Recommended layout (planner's discretion per CONTEXT):

| Column | Type | Notes |
|--------|------|-------|
| `run_id` | integer PK autoincrement | |
| `source` | text | `apple_rss`, `apple_lookup`, `play_details`, `careers` |
| `subject` | text | app id, package id, ticker, or `*` for a chart-wide fetch |
| `status` | text | `ok` / `failed` / `unavailable` (validate in Python; **no CHECK constraint** - Phase 1 deliberately avoided a CHECK on `record_kind` so a new value never needs a table rebuild) |
| `rows_written` | integer | observations inserted by this attempt (0 for failed/unavailable) |
| `error` | text null | fixed vocabulary code + exception class name (e.g. `http_504`, `timeout`, `parse_error`, `robots_disallowed`, `terms_prohibit`); never a URL with credentials |
| `started_at`, `finished_at` | UTCDateTime | from the injected clock |
| `period_date` | date | IST date of `finished_at` (D-10) |
| `github_run_id`, `code_git_sha` | text null | same helpers as `lock.py` / `rules.current_run_id` |

Index `(source, subject, finished_at)`. Triggers: three on SQLite (`collector_runs_no_update/_no_delete/_no_replace`, replace guard on `run_id = NEW.run_id`) and two on Postgres (`collector_runs_no_update_delete` row, `collector_runs_no_truncate` statement, both `ENABLE ALWAYS`), then RLS with no policies and the guarded anon/authenticated REVOKE - copy `0002_pit_store.py` exactly.

**Required companion edits (the Phase 1 self-check enumerates tables):** add the table to `schema.py`, add its trigger names to the SQLite trigger tuple and to `PG_PROTECTED_TABLES` so `nowcast db check` and its tests cover it. `[VERIFIED: data/src/calledit_data/db/schema.py:99]` quote: `STORE_TABLES = ("series", "observations", "reveal_events")` and `[VERIFIED: data/src/calledit_data/db/schema.py:115]` quote: `PG_PROTECTED_TABLES = ("predictions", *STORE_TABLES)`. Live deployment order matters: `lock.yml` already runs `alembic upgrade head` before `db check`; `collect.yml` and `watchdog.yml` must do the same or the first run after merge reports a false "trigger missing".

### Pattern 2: Forward rows go through the existing store, with two small additions

The existing writer refuses forward rows as written. `[VERIFIED: data/src/calledit_data/store/writer.py:26-28]` quote:
```
VINTAGES = ("first_reported", "restated")
SOURCE_KINDS = ("seed_csv", "seed_csv_unverified")
EVENT_KINDS = ("business_update", "results")
```
and `[VERIFIED: data/src/calledit_data/calendar/reveal.py:27-28]` quote:
```
AvailabilityBasis = Literal["exchange_timestamp", "rule:date_eod_ist"]
AVAILABILITY_BASES: tuple[str, ...] = ("exchange_timestamp", "rule:date_eod_ist")
```
Neither basis describes a collector fetch (`exchange_timestamp` means exchange dissemination; `rule:date_eod_ist` must be exactly `D 23:59:59 IST` and `event_early_bound` raises otherwise). Therefore:

1. Add `source_kind = "forward_collected"` to `SOURCE_KINDS` (this is the per-row "forward-collected" flag; also set `series.collection_mode = "forward_collected"`, the existing column Phase 1 used for `manual_seed`).
2. Add a third availability basis (recommended name `collector_fetch_time`): stored instant is the real receipt time, `event_early_bound` returns it unchanged. **Do not** let reveal events accept it: split the tuple into observation bases and event bases, because `_check_event` currently validates against `AVAILABILITY_BASES`.
3. `vintage`: use `first_reported`. A second run on the same IST day (manual dispatch or retry) inserts a later-`available_at` row for the same `period_date`; the reader's "latest vintage wins" rule then returns the later value from that instant on, which is correct point-in-time behaviour and not a leak. Do not suppress same-day reruns.
4. `available_at` must be taken **after the response is received** (a callable clock, `clock()`, passed in), not once at run start; otherwise a value can be dated seconds before it existed. `ingested_at = clock()` at insert is then `>=` `available_at`, so `PointInTimeReader(..., "live")` sees it only after both hold. The no-ambient-clock test forbids `datetime.now`/`time.time` in `data/src`, so pass `clock: Callable[[], datetime]` (the CLI injects `nowcaster.clock.now_utc`).

Recommended series (discretion): `apple.top_free_in.rank.<appid>` (written only when charted), `apple.top_free_in.charted.<appid>` (1 or 0 for every successful feed fetch, so absence from the top 100 is a recorded real observation, never a sentinel rank), `apple.rating_count.in.<appid>`, `play.rating_count.<pkg>`, `play.score.<pkg>`, `careers.open_roles.<TICKER>`. Values are `Decimal` (the store rejects floats).

### Pattern 3: `official` as a pure function over parsed ledger records

Input: list of payload dicts (from `ledger/ledger.jsonl` or the DB `payload_canonical` column), plus `reveal_at` per ticker (from `reveal_calendar(reader, ...)`, or `None`) and the earliest plausible reveal. For each `(ticker, fiscal_quarter)`:

1. candidates = records with `record_kind == "prediction"` and the right ticker/quarter (gap records are not locks);
2. valid iff `rules_seq` names a `rules` record with `hash == rules_hash` and `seq < candidate.seq`; and `locked_at < earliest_plausible_reveal` (payload field) and, when `reveal_at` is known, `locked_at < reveal_at` (otherwise VOID, shown greyed, never hidden);
3. official = highest `seq` among valid candidates; none means `NO OFFICIAL CALL`;
4. notes: later `gap` records for the same company and quarter, and VOID locks. **Guard refusals append nothing to the ledger** (`[VERIFIED: PREREGISTRATION.md:218-220]` quote: "A guard refusal appends nothing, so a company that was refused simply has no record for that run"), so "refusal" notes can only come from workflow logs, not from the ledger; limit the CLI promise to gaps and VOIDs (Open Question 6).

`reveal_at` for the quarter: `reveal_calendar(...).reveal_at` is `None` while no reveal event is stored, so until someone loads the business-update row into the seed CSV, only the EPR bound applies. State this on the output ("reveal events consulted: none").

**Forward-compat:** Phase 4 will lock a ridge record and a baseline record for the same company and quarter under different `model_version` values. PREREGISTRATION s8 defines the official call without regard to `model_version`. Implement the derivation grouped per `(ticker, quarter, model_version)` internally and report the overall last valid lock as the spec says, so Phase 4 can decide the headline policy without rewriting the function (Open Question 7).

### Pattern 4: Weekly and final locks in `lock.yml`

`[VERIFIED: .github/workflows/lock.yml:43-45]` quote:
```
concurrency:
  group: ledger
  cancel-in-progress: false
```
GitHub's default `queue: single` lets **one** pending run wait and **cancels any other pending run** when a newer one queues; `queue: max` allows up to 100 pending, FIFO [CITED: docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax, concurrency `queue`]. With the dry run (two finals dispatched together) and the watchdog sharing the group, `single` would silently cancel a pending final lock. Use:
```yaml
concurrency:
  group: ledger
  cancel-in-progress: false
  queue: max
```
`queue: max` with `cancel-in-progress: true` is a validation error [CITED same page]. The Phase 1 test asserts the substring `"group: ledger\n  cancel-in-progress: false"` (`tests/scripts/test_lock_workflow.py:20`), which still matches if `queue: max` is the next line.

Changes needed in `lock.yml` (all additive; extend the existing structural tests, do not weaken them):

| Concern | What to do |
|---------|------------|
| Trigger | Keep `workflow_dispatch` first (test requires `^on:\n  workflow_dispatch:\n`); add `schedule: - cron: "0 6 * * 2"`; add `workflow_call` with typed inputs if the thin-caller design (Open Question 1) is chosen. Keep `options: [rules, predict, stamp, upgrade]` byte-identical (`tests/scripts/test_lock_workflow.py:18`) |
| Inputs on schedule | `inputs.*` is empty for scheduled runs (only dispatch/call inputs exist) - resolve into env in a first step: schedule means `MODE=live`, `ACTION=predict`, `KIND=weekly`, quarter from a repo variable (e.g. `vars.LOCK_QUARTER`, default `Q3FY27`), **never** the "current quarter" (see Pitfall 8) |
| Switch | Job-level `if: github.event_name != 'schedule' || vars.LOCKS_ENABLED == 'true'`. `vars` and `inputs` are valid in job-level `if` [CITED: docs.github.com contexts]. A skipped job exits cleanly and writes nothing (D-01). `LOCKS_ENABLED` is **not set today** (`gh variable list` returned empty); the user sets it with `gh variable set LOCKS_ENABLED --body true` |
| Live guard | The existing guard requires `confirm_live == LIVE`; extend it as "dispatch needs confirm; schedule needs `vars.LOCKS_ENABLED == true`"; both still need `refs/heads/main` (a schedule event always runs on the default branch [CITED: docs.github.com events]) |
| Verify before append | After checkout and `uv sync`, run `python3 scripts/verify_ledger.py ledger/ledger.jsonl --rules-files PREREGISTRATION.md config/universe.toml` (stdlib python on the runner) and abort on non-zero (D-03). The drift check should compare to the **latest rules record**, which equals seq 0 today (D-17 says "not hardcoded"); `stale_fields` in `rules.py` already uses the latest record |
| Verify after export | Run the verifier again on the exported ledger before the git commit step |
| `--kind` | Replace the hard-coded `--kind dispatch` with `$KIND` (`dispatch`, `weekly`, `final`); `[VERIFIED: nowcaster/src/nowcaster/ledger/records.py:34]` quote: `LOCK_KINDS = ("dispatch", "weekly", "final")` |
| Push race | Developers push to `main` through December. A plain `git push origin HEAD:refs/heads/main` is rejected if `main` advanced after checkout, **after** the record is already in Supabase. Use `git pull --rebase origin main` and retry push up to 3 times; ledger commits touch only `ledger/` so the rebase is conflict-free. (The `protect-main` ruleset only blocks deletion and non-fast-forward force pushes, with no bypass list [VERIFIED: `gh api repos/KASHITOp/called-it/rulesets/28005477`], so a bot push is allowed) |
| Exit code 3 | Existing step turns `nowcast` exit 3 red. A scheduled lock after a company's EPR legitimately refuses that company (5 Jan: DMART and TITAN are past their EPR, ETERNAL is not), so a naive weekly lock goes red on every Tuesday after 31 Dec. See Pitfall 7 |

### Pattern 5: Two independent final-lock triggers

Earliest plausible reveals (UTC), from the live ledger `[VERIFIED: ledger/ledger.jsonl records seq 1-3]`, quote: `"earliest_plausible_reveal":"2026-12-31T18:30:00Z"` (DMART), `"2027-01-06T18:30:00Z"` (ETERNAL), `"2027-01-01T18:30:00Z"` (TITAN). 48 hours before each is the hard deadline in D-05 (29 Dec, 4 Jan and 30 Dec at 18:30 UTC). GitHub cron lateness can reach an hour or more [CITED: docs.github.com events: "can be delayed during periods of high loads"; "some queued jobs may be dropped"], so leave at least 4h of slack beyond the 60 minutes CONTEXT expects. Proposed minutes avoid `:00` and `:30`, the busiest slots:

| Company | EPR (UTC) | 48h deadline | Trigger A (about 73h before EPR) | Trigger B (about 53h before EPR) |
|---------|-----------|--------------|----------------------------------|----------------------------------|
| DMART | 31 Dec 18:30 | 29 Dec 18:30 | `43 17 28 12 *` (Mon 28 Dec 17:43) | `41 13 29 12 *` (Tue 29 Dec 13:41) |
| TITAN | 1 Jan 18:30 | 30 Dec 18:30 | `47 17 29 12 *` | `47 13 30 12 *` |
| ETERNAL | 6 Jan 18:30 | 4 Jan 18:30 | `43 17 3 1 *` (Sun 3 Jan) | `41 13 4 1 *` (Mon 4 Jan) |

- A cron with a fixed day-of-month and month fires **every year**; add a year guard (`[ "$(date -u +%Y)" = "2026" ]` for Dec triggers, `2027` for the Jan ones) so Dec 2027 is a clean skip, not a red refused run.
- Each trigger locks **only its company** (`nowcast predict --kind final --ticker T`; this option does not exist yet, see Open Question 2). Without it the DMART final also writes TITAN and ETERNAL records labelled `final`, which is misleading though harmless to the official-call rule.
- The 29 Dec Tuesday weekly lock (06:00) also precedes both DMART triggers on the same day; that is fine, the final lock simply becomes the later (official) one.
- One workflow file per trigger set (A, B), each with its own `schedule`, each also `workflow_dispatch` (inputs `mode` default `rehearsal`, `ticker`, `confirm_live`) so the dry run can fire both by dispatch. Map `github.event.schedule` to a ticker in the caller (one job per ticker, `if: github.event.schedule == '<cron>'`, or an expression) [CITED: docs.github.com events: `github.event.schedule` holds the cron string that fired].
- State plainly in docs: both triggers sit on the same GitHub scheduler, so a GitHub-wide outage defeats both; the watchdog plus a manual dispatch window (A to hard deadline is about 24h) is the human fallback.

### Pattern 6: Watchdog

`.github/workflows/watchdog.yml`, `schedule` daily (suggest `23 4 * * *` UTC, after the 02:00 collect and well clear of Tuesday 06:00), also `workflow_dispatch` with an `inject_failure` input for the D-08 deliberate-failure test. Two jobs:

1. `upgrade` (group `ledger`, `permissions: contents: write`): `uv sync --locked --group ots`; for each `ledger/proofs/*.ots` run `ots upgrade`; commit only `ledger/proofs/*.ots` as `github-actions[bot]`; push with the same rebase-retry as the lock. If the head record has no proof at all (a lock run whose `ots stamp -m 2` failed after the git witness commit), stamp it with the existing step logic (stamping later is still before the reveal and covers the chain; this is not a lock catch-up, D-04 stands).
2. `check` (read-only except issues; `permissions: contents: read, issues: write`; `needs: upgrade`, `if: always()`): run `python3 scripts/verify_ledger.py` on the checked-out `main` ledger; run `uv run nowcast watchdog ...` (pure `evaluate(...)` in `nowcaster/watchdog.py`, thin CLI wrapper) which performs the real Supabase query (D-07), reads `collector_runs`, and compares the DB head to the git ledger head; run `scripts/ots_explorer_check.py` on each completed proof; if any finding exists, upsert one issue and exit non-zero.

Findings the evaluator must produce (all pure functions of `now`, the parsed ledger, `collector_runs` rows, proof states and git commit times, so each is unit-testable with a fixed clock):

| Finding | Rule |
|---------|------|
| Missing weekly lock | For each Tuesday T since the first enabled week with `T + 3h <= now`: a `prediction` or `gap` record with `lock_kind == "weekly"` and `locked_at` in `[T, T + 20h]`. A `gap` record is also reported (the lock ran but the baseline refused) |
| Missing final lock | After `A_time + grace` and before the hard deadline, no `final` record for that ticker is a **warning** with the remaining hours; after the 48h deadline it is a **failure** |
| Early warning | In the 72h before each final: Supabase reachable (D-07), `LOCKS_ENABLED == true`, both caller workflows `active` (see disabled-workflow check below) |
| Collector | Latest run per `(source, subject)` within 36h is `ok` or `unavailable`; `failed` or absent is a finding |
| DB vs git | Git ledger head seq behind the DB head by more than a few hours means a lock's git push failed |
| Proofs | Head without a proof after 24h; pending proof whose `.ots` commit is older than 48h (`git log -1 --format=%ct -- ledger/proofs/<seq>.ots`, so the checkout needs `fetch-depth: 0`); explorer check exit 1 (2 = pending is not a failure before 48h) |
| Disabled schedules | `gh api repos/{owner}/{repo}/actions/workflows --jq '.workflows[] | {path, state}'`; a scheduled workflow no longer `active` (public repos auto-disable after 60 days without repository activity [CITED: docs.github.com events]; the REST state value for that case is `disabled_inactivity` [ASSUMED]) |
| Switch off | `LOCKS_ENABLED != true` while a lock was due is a finding (a deliberate pause should be visible, not silent) |

**Issue upsert:** `gh issue list --label watchdog --state open`; create if none, otherwise comment only when the findings text changes (hash it into the comment) so one stuck failure does not post daily; close with a comment on the first clean run. Pass the body via `--body-file` built by the CLI (never `${{ }}` interpolation into a shell string). The alert path must use `GH_TOKEN: ${{ github.token }}` and `permissions: issues: write`. For the "GitHub emails the owner" claim: notifications for scheduled workflow runs go to **the user who last modified the cron syntax in the workflow file** [CITED: docs.github.com events], so the committer of the cron lines should be the owner; also assign the issue to the repository owner (`--assignee`) and/or mention them in the body so the email does not depend on watch settings (the exact login to mention can come from `github.repository_owner` at runtime).

**Detection latency (state this in the docs):** the watchdog runs once a day, so a missed Tuesday lock is seen on Wednesday morning, and a missed Trigger A is seen about 11h before Trigger B and about 14h before the hard deadline. If that feels too slow, add a second watchdog cron on 28-30 Dec and 3-4 Jan only (optional).

### Pattern 7: Rehearsal dry run (D-08, by about 12 Dec)

Reuse `lock.yml` `mode=rehearsal` (scratch schema `calledit_rehearsal` and orphan branch `rehearsal-ledger`; `[VERIFIED: data/src/calledit_data/db/settings.py:30-31]` quote: `LIVE_SCHEMA = "calledit"`, `REHEARSAL_SCHEMA = "calledit_rehearsal"`). Procedure to put in the plan as a human-gated checkpoint:

1. Dispatch `rules` (rehearsal), then `predict` weekly (rehearsal). Verify the scratch ledger with `verify_ledger.py` pointing at the `rehearsal-ledger` branch checkout.
2. Dispatch final A and final B (rehearsal) back to back for one ticker: confirm they serialise under `queue: max`, both append, B's record has the higher seq.
3. Dispatch the watchdog with `inject_failure=true`: confirm the run goes red and an issue is created (label `watchdog` plus `rehearsal`), then a second injected failure comments rather than creating a duplicate, then close the issue.
4. Dispatch the watchdog normally and confirm a green no-op.
5. Run `collect.yml` by dispatch in rehearsal mode once **before** merging any `schedule` that targets live, to learn whether Apple, Play and Titan answer GitHub-hosted runners at all (Assumption A1).
6. Discard: `nowcast db drop-scratch --schema calledit_rehearsal` and delete the `rehearsal-ledger` branch. Prove the live ledger untouched by comparing `sha256sum ledger/ledger.jsonl` before and after (Phase 1 did exactly this, `01-13-SUMMARY.md`).

A `schedule` event cannot be rehearsed by dispatch; the only untested difference is the input-resolution step. Mitigate with the structural test plus observing the first real scheduled weekly run (1 or 8 Dec) before relying on the finals.

### Anti-Patterns to Avoid

- **Editing `PREREGISTRATION.md` or `config/universe.toml`** during the unattended window: every lock then refuses (`stale_fields`) until a new live rules record is appended. Put new config in `config/sources.toml` and documentation in `docs/`.
- **Choosing the lock quarter as "the current quarter"** in a scheduled run (Pitfall 8).
- **A shared concurrency group name in both a caller and a called workflow**: a called workflow that declares the same `concurrency.group` as its caller deadlocks/cancels itself. Declare `ledger` in exactly one place.
- **Carrying a previous day's value forward** when a source fails (D-13): write no rows, log `failed`.
- **Using the stdlib `urllib.robotparser`** for wildcard rules on Python 3.12.
- **Parsing HTML with regexes beyond one anchored, validated JSON field** (Titan `totalHits`); everything else is out.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Retry with backoff | `while`/`sleep` loops | `tenacity` (`stop_after_attempt(3)`, `wait_exponential_jitter`, `retry_if_exception`) with an injectable `wait` so tests use `wait_none()` | Easy to get jitter, exceptions and "never retry 403" wrong |
| HTTP mocking | monkeypatching `httpx` | `respx` | Route-level assertions, `assert_all_called`, no live network in tests |
| robots.txt | `urllib.robotparser` on 3.12; ad hoc regexes | `protego` (or, as a fallback, a tiny RFC 9309 matcher with tests) | Stdlib 3.12 treats `Disallow: /*/lookup?` and `Disallow: /store/apps/datasafety*` as allowed (verified: True, True, True) |
| Play page parsing | Reverse-engineering `AF_initDataCallback` structure | `google_play_scraper.features.app.parse_dom` | Index paths into Google's embedded JSON change; the library tracks them |
| Hash chain | New canonicalisation in the verifier | Port the 4 rules from `nowcaster/ledger/canonical.py` and prove them against `tests/fixtures/hash_vectors.json` (accept 18 / reject 20 / formatting 27 vectors) | D-15; the vectors are the contract between Python, JS and the verifier |
| OTS proof checking | Re-implementing Bitcoin attestation verification | `ots upgrade` + `scripts/ots_explorer_check.py` (existing, exit 0/1/2); the verifier only checks the proof's header digest | Out of scope for a stdlib script; the header parse is 34 bytes |
| Issue de-duplication | Custom state store | `gh issue list --label ... --state open` + comment | No extra secret (D-06) |
| Migration triggers | New trigger style | Copy `0002_pit_store.py` (`BEFORE UPDATE/DELETE/INSERT WHEN EXISTS` on SQLite; `forbid_mutation()` + `ENABLE ALWAYS` + RLS on Postgres) | Phase 1 already proved REPLACE/TRUNCATE coverage |
| Append locking | A new lock | `append_record(engine, build, guard)` (SQLite `BEGIN IMMEDIATE`, Postgres advisory lock, UNIQUE seq/hash/prev_hash) | Already single-writer |

**Key insight:** Phase 2 adds almost no new cryptography or storage mechanics; its risk is in scheduling semantics, hashed-file drift and silent-failure modes. Reuse every Phase 1 primitive and spend the budget on guards, contract tests and rehearsal.

## Common Pitfalls

### Pitfall 1: Touching a hashed file bricks every unattended lock
**What goes wrong:** Adding Play package IDs to `config/universe.toml` (the obvious place: `play_package_ids = []` at lines 28, 46 and 64) or documenting `nowcast official` in `PREREGISTRATION.md` changes `universe_sha256` / `document_sha256`; `run_lock` then raises "changed since rules record seq 0" and every scheduled lock fails.
**Why it happens:** `[VERIFIED: nowcaster/src/nowcaster/rules.py:94-99]` quote: `if _file_sha256(settings.prereg_path, "preregistration document") != head.document_sha256:` and `if universe_sha256 != head.universe_sha256:`. `Company` also uses `model_config = ConfigDict(extra="forbid", frozen=True)` (`universe.py:150`), so new keys cannot be added without code and hash changes.
**How to avoid:** `config/sources.toml` (unhashed) for collector config; `docs/OFFICIAL-CALL.md` for the official-call notes; a CI test that asserts the two hashed files' SHA-256 still equals the live seq 0 record (read from `ledger/ledger.jsonl`) so an accidental edit fails CI before it reaches `main`.
**Warning signs:** `nowcast predict` exit 4 with "universe_sha256 changed since rules record seq 0".

### Pitfall 2: A failed source silently becomes a plausible number
**What goes wrong:** Carrying yesterday's rank forward, or writing `rank=101` for "not in top 100".
**How to avoid:** Failed means zero observation rows plus a `failed` run row (D-13). Absence from the top-100 is a real observation: write `charted = 0` and no rank row. A test asserts that every failure path inserts nothing into `observations`.

### Pitfall 3: `available_at` earlier than the data existed
**What goes wrong:** Stamping `available_at` with the run-start time (or `period_date` midnight) leaks a few minutes of future into a lock that runs in that window.
**How to avoid:** Per-source `clock()` after the response is read; `ingested_at` after that; a unit test with a stepping fake clock asserts `available_at(row) >= response_received` and `ingested_at >= available_at`; extend the leakage invariance property to the forward series (Validation Architecture).

### Pitfall 4: `google-play-scraper` disables TLS verification process-wide
**What goes wrong:** Importing it executes `ssl._create_default_https_context = ssl._create_unverified_context`. `[VERIFIED: ran `python -I` with the library: after import, `ssl._create_default_https_context` printed `<function _create_unverified_context at 0x...>`; source of `google_play_scraper/utils/request.py` read this session]`. Any later `urllib` HTTPS call in the same process (e.g. a future import of `scripts/ots_explorer_check.py` helpers) becomes unverified, and its `get()` calls `urlopen(url)` with a bare URL string, i.e. the `Python-urllib` User-Agent, no timeout, no robots check.
**How to avoid:** Fetch the page with httpx (descriptive UA, timeout, retry, robots), call only `parse_dom(dom, app_id, url)`, and restore `ssl._create_default_https_context` immediately after the import (save it first). Add a test that imports the module and asserts the context is restored. httpx builds its own SSL context and is not affected by that global, but restore it regardless.
**Warning signs:** Any test or module that imports `google_play_scraper` outside `calledit_data/collectors/play.py`.

### Pitfall 5: Stdlib robotparser ignores wildcards on the pinned Python
**What goes wrong:** `urllib.robotparser` on Python 3.12.16 returned `True, True, True` for `/in/lookup?id=1`, `/lookup?id=1` and `/store/apps/datasafety?id=2` against `Disallow: /*/lookup?` / `Disallow: /store/apps/datasafety*`; protego 0.7.0 on the same input returned `False, True, False`. Python 3.13.15 (my local interpreter) does honour wildcards, so a local test run hides the CI behaviour.
**How to avoid:** protego (or a tested matcher); fail **closed** (an unreadable `robots.txt` that returns 5xx means `unavailable`, but a 404 means "no restrictions" per RFC 9309, as Eternal's does, and then the **terms** decide); cache per run; add a test with the real Google, Apple and Titan robots text.

### Pitfall 6: Concurrency `queue: single` cancels a pending final lock
See Pattern 4. Also keep each job short: Phase 1 lock runs finish in 20-60 s (`gh run list`: 58 s, 20 s, 21 s), so queueing is rare, but the dry run intentionally fires two finals at once.

### Pitfall 7: Scheduled weekly lock after a company's EPR turns the run red forever
**What goes wrong:** On Tue 5 Jan 2027, DMART and TITAN are past their EPR, `_guard` refuses them (`past_earliest_plausible_reveal`), `nowcast predict` exits 3, and the existing step makes the run red. Every later Tuesday is red as well (and exit 4 once all are refused). `[VERIFIED: nowcaster/src/nowcaster/exit_codes.py:22-25]` quote: `EXIT_OK = 0`, `EXIT_PARTIAL = 3`, `EXIT_REFUSED = 4`, `EXIT_ENV = 5`.
**How to avoid:** Add a `--ticker` option and/or a `--skip-expired` flag so a weekly run locks only the companies still before their EPR and reports the rest as `SKIPPED (past EPR)` without a failing exit; still treat any `gap` record as red.

### Pitfall 8: Scheduled runs must name the quarter
`predict --quarter` requires a quarter and a scheduled run has no input. Do not derive "current quarter": from 1 Jan 2027 Q4FY27 is live (`period_start <= now`), but its baseline window needs Q3FY27 actuals that do not exist until the results are filed, so it would append `missing_seed_quarter` gap records weekly. Use an explicit repo variable (`LOCK_QUARTER`, default `Q3FY27`) and name it so it cannot collide with a Settings field; the Phase 1 collision test lists `LEDGER_DIR|DB_SCHEMA|PREREG_PATH|UNIVERSE_PATH` (`test_lock_workflow.py:52-54`); if you add a Settings field such as `sources_path`, add its bare name to that regex.

### Pitfall 9: Daily run log inflated or missing
Record one `collector_runs` row per source per day even for `unavailable` sources (no network call is made for them), so the watchdog can tell "not collected by design" from "run missing". The watchdog treats `unavailable` as healthy.

### Pitfall 10: Free-tier and inactivity timers
Supabase free projects pause after about a week without activity (CLAUDE.md research cites the Supabase docs); the daily DB query in the watchdog plus the daily collector are the keep-alive (D-07). Public-repo scheduled workflows auto-disable after 60 days without repository activity [CITED: docs.github.com events]; the daily bot commits are unlikely to be the only activity, but the watchdog's workflow-state check is the only way to notice.

### Pitfall 11: Postgres vs SQLite differences surface only when the full suite runs on Postgres
`DecimalText`, `UTCDateTime` ordering, `schema_translate_map`, and SQLite-only assertions (`sqlite_master`, `PRAGMA`) behave differently. Expect a handful of portability fixes when `migrated_sqlite` is parametrised (Open Question 4).

### Pitfall 12: Apple RSS returns 504 intermittently
`limit=100` returned 200 in 1.9 s; `limit=50` and `limit=200` returned 504 after about 30 s in this session. Use `limit=100` only; a 30 s server timeout means the client timeout must be shorter (suggest 20 s) so retries fit the job budget.

### Pitfall 13: Tests must never hit live sources
CONTEXT repeats this. Use `respx` with recorded, trimmed real responses stored under `tests/fixtures/forward/*_RECORDED.json` (name them so nobody mistakes them for production data, like `seed_fixture_SYNTHETIC.csv`). Live reachability is checked by the rehearsal dispatch from Actions, not by pytest.

## Code Examples

> Values below that are not quoted in a `[VERIFIED]` line above are illustrative and carry `[ASSUMED]` status until the plan fixes them. Live-verified facts are in the "Live probe results" table.

### 1. Verifier core (stdlib only) - OTS header digest and chain walk
```python
# scripts/verify_ledger.py (skeleton). Header layout verified this session by parsing the real
# ledger/proofs/0.ots and 3.ots: bytes[0:31] == MAGIC, bytes[31] == 1 (version), bytes[32] == 0x08
# (SHA-256), bytes[33:65] == the digest; the digest equalled sha256(ledger line) in both cases.
import hashlib, json, re, sys
from pathlib import Path

MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"  # 31 bytes
KEY_RE = re.compile(r"[a-z][a-z0-9_]*")
GENESIS = "0" * 64

def proof_digest(blob: bytes) -> str | None:
    if blob[:31] != MAGIC or blob[31] != 1 or blob[32] != 0x08:
        return None
    return blob[33:65].hex()

def check_value(v, path="$"):          # strings, lists, dicts with ^[a-z][a-z0-9_]*$ keys only
    if type(v) is str:
        assert all(0x20 <= ord(c) <= 0x7E and c not in '"\\' for c in v), path
    elif type(v) is list:
        for i, x in enumerate(v): check_value(x, f"{path}[{i}]")
    elif type(v) is dict:
        for k, x in v.items():
            assert type(k) is str and KEY_RE.fullmatch(k), path
            check_value(x, f"{path}.{k}")
    else:
        raise AssertionError(f"{path}: {type(v).__name__} not allowed")

def verify(ledger: Path) -> list[str]:            # returns FAIL messages; [] means PASS
    data = ledger.read_bytes()
    if not data.endswith(b"\n"): return ["ledger does not end with a newline"]
    lines = data.split(b"\n")[:-1]
    fails, prev = [], GENESIS
    for i, raw in enumerate(lines):
        try:
            payload = json.loads(raw)
            check_value(payload)
            canon = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True, allow_nan=False).encode("ascii")
            if canon != raw: fails.append(f"seq {i}: line is not canonical")
            if payload["seq"] != str(i): fails.append(f"seq {i}: seq field {payload['seq']!r}")
            if payload["prev_hash"] != prev: fails.append(f"seq {i}: prev_hash mismatch")
        except (ValueError, KeyError, AssertionError) as exc:
            fails.append(f"seq {i}: unreadable ({type(exc).__name__})"); break
        prev = hashlib.sha256(raw).hexdigest()
    return fails
```
Use the same function from `tests` by loading the script with `importlib.util.spec_from_file_location` (the pattern `tests/scripts/test_ots_explorer_check.py:12-15` uses).

### 2. `official` derivation (pure)
```python
@dataclass(frozen=True)
class Official:
    ticker: str; quarter: str
    seq: int | None            # None => "NO OFFICIAL CALL"
    notes: tuple[str, ...]

def derive(records: Sequence[Mapping[str, str]], reveal_at: Mapping[str, datetime | None]) -> list[Official]:
    rules = {int(r["seq"]): r["hash_"] for r in records if r["record_kind"] == "rules"}  # hash computed by caller
    ...  # valid = prediction, rules_seq in rules, rules[rules_seq] == rules_hash, rules_seq < seq,
         # locked_at < earliest_plausible_reveal and (reveal_at is None or locked_at < reveal_at)
         # official = max(valid, key=seq); later gap records => notes; VOID locks => notes
```

### 3. Apple: rank from the RSS feed, rating count from lookup
```python
RSS = "https://rss.marketingtools.apple.com/api/v2/in/apps/top-free/100/apps.json"
LOOKUP = "https://itunes.apple.com/lookup"          # params: id=<comma list>, country=in

feed = client.get(RSS).raise_for_status().json()["feed"]         # keys: title,id,author,links,copyright,country,icon,updated,results
rank = {item["id"]: i for i, item in enumerate(feed["results"], start=1)}   # absent => not in top 100
# one lookup for all six ids; each result carries trackId and userRatingCount
rows = client.get(LOOKUP, params={"id": ",".join(ids), "country": "in"}).raise_for_status().json()["results"]
```

### 4. Play: httpx GET + library parser, TLS context restored
```python
import ssl
_orig_ctx = ssl._create_default_https_context
from google_play_scraper.features.app import parse_dom       # import has a global TLS side effect
ssl._create_default_https_context = _orig_ctx                # restore immediately

url = f"https://play.google.com/store/apps/details?id={pkg}&hl=en&gl=in"
dom = fetch_text(client, url)                                # descriptive UA, timeout, robots-checked
d = parse_dom(dom, pkg, url)                                 # keys include score, ratings, installs, realInstalls
score, ratings = d["score"], d["ratings"]
```

### 5. Titan open roles from the Phenom page
```python
# GET https://careers.titan.in/in/en/search-results (robots.txt does not disallow it)
# The HTML embeds: ..."eagerLoadRefineSearch":{"status":200,"hits":10,"totalHits":281,...
m = re.search(r'"eagerLoadRefineSearch":\{"status":200,"hits":(\d+),"totalHits":(\d+)', html)
total = int(m.group(2)) if m else None     # None => status "failed", error "parse_error", no row
```

### 6. Workflow fragments (shape only)
```yaml
on:
  workflow_dispatch: { ... existing inputs ... }
  schedule:
    - cron: "0 6 * * 2"          # weekly, D-02
concurrency:
  group: ledger
  cancel-in-progress: false
  queue: max
jobs:
  lock:
    if: github.event_name != 'schedule' || vars.LOCKS_ENABLED == 'true'
```
```yaml
# watchdog check job: alert upsert (body built by the CLI into a file, never interpolated)
- name: Open or update the alert issue
  if: failure()
  env: { GH_TOKEN: "${{ github.token }}" }
  run: bash scripts/watchdog_issue.sh build/watchdog-report.md
```

### Live probe results (2026-11-27, from a developer machine, not from Actions)

| Probe | Result |
|-------|--------|
| `GET https://rss.marketingtools.apple.com/api/v2/in/apps/top-free/100/apps.json` | HTTP 200 in 1.9 s; `feed.updated` = "Thu, 26 Nov 2026 18:49:50 +0000"; `results[i].id` is a string; ranks today: Zomato `434613896` = 20, Blinkit `960335206` = 7, District `6670536058` = 75; DMart Ready `1121933197`, Tanishq `1494086207`, CaratLane `990574630` absent. `limit=50` and `limit=200` returned 504 |
| `GET https://itunes.apple.com/lookup?id=<6 ids>&country=in` | HTTP 200, `resultCount` 6, all six resolved with `userRatingCount` (DMart Ready 58044, Zomato 6241265, Blinkit 3955508, District 289019, Tanishq 49122, CaratLane 14168) and bundle IDs `in.dmart.iOSApp`, `com.zomato.zomato`, `com.grofers.consumer`, `com.district.prod`, `com.titancompany.tanishqapp`, `com.caratlane.retail` |
| `app(pkg, lang="en", country="in")` x 6 (3 s apart) | OK for `in.dmart` (DMart Ready), `com.application.zomato`, `com.grofers.customerapp` (Blinkit), `com.application.zomato.district`, `com.titancompany.tanishqapp`, `com.caratlane.android`; `NotFoundError` for guessed IDs `com.district.prod`, `com.caratlane.retail`, `com.avenuesupermarts.dmartready`, `in.dmart.android` |
| `https://play.google.com/robots.txt` | `User-Agent: *`; no rule matches `/store/apps/details`; `Disallow: /store/apps/datasafety*`, `/store/search`, `/store/xhr`, `/apps`, `/store/getreviews` |
| `https://itunes.apple.com/robots.txt` | `Disallow: /search*`, `Disallow: /*/lookup?`, `Disallow: /WebObjects/*`; the documented `/lookup?id=...` form does not match `/*/lookup?`, but the wording is ambiguous (see Open Question 8). Apple documents the Search API at roughly 20 calls/minute [CITED: performance-partners.apple.com/search-api]; one batched lookup per day is far below that |
| `https://rss.marketingtools.apple.com/robots.txt` | no `Disallow` lines |
| `https://www.dmartindia.com/careers` | HTTP 200, 6.7 KB React shell, no roles in HTML; `robots.txt` = `User-agent: *` + empty `Disallow:` (allow all); JS chunks contain no careers endpoint; no machine-readable feed found |
| `https://www.titancompany.in/careers` | HTTP 200; links to `https://careers.titan.in/in/en/search-results` ("Current vacancies"); corporate terms `titancompany.in/terms-%26-condtions` (Site Security) prohibit "spiders, robots, avatars or intelligent agents" on that site [CITED via WebFetch summary] |
| `https://careers.titan.in/in/en/search-results` | HTTP 200, 176 KB; embedded JSON `"eagerLoadRefineSearch":{"status":200,"hits":10,"totalHits":281,...}`; `robots.txt` disallows only `*/apply`, `*/jobcart`, `*/chatbot` etc.; no terms link in the footer |
| `https://www.eternal.com/careers/` | HTTP 200 static page, no role data; `robots.txt` = 404; terms `eternal.com/policies/terms-of-service` s. VII 2(d): users agree "not to access (or attempt to access) any of the Services through any automated means (including use of scripts or web crawlers)" and to comply with robots.txt [CITED via WebFetch summary]. `zomato.com/careers` did not answer curl (HTTP 000) |

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| One pending run per concurrency group (older runs silently cancelled) | `concurrency.queue: max` (up to 100 pending, FIFO) | present in the GitHub docs consulted 2026-11-27 | Required so a pending final lock is never replaced by a later pending run |
| Python stdlib robotparser | Wildcard-aware matchers (stdlib gained wildcard support only on 3.13; verified absent on 3.12.16) | Python 3.13 | The project pins 3.12; do not rely on the stdlib |
| httpx 0.28.1 | httpx 0.29.0 published 2026-11-26 | yesterday | Stay on 0.28.1 until proven |

**Deprecated/outdated:** `pytrends` and Play chart scrapers are out of scope here (Phase 3 / out-of-scope list).

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | GitHub-hosted runner IPs are accepted by Apple RSS/lookup, Google Play details and `careers.titan.in` (probes ran from a developer machine) | Pattern 7 step 5, Open Question 3 | Daily jobs go red from day 1 (honestly: records `failed`), losing forward history until a fix or an alternative egress is chosen |
| A2 | `careers.titan.in` permits one automated GET/day for a public count (robots.txt allows it; its own terms were not found; the corporate-site terms forbid robots on *that* site) | DATA-07 table | Ethics breach if the careers-site terms forbid it; default to `unavailable` until the user signs off |
| A3 | `disabled_inactivity` is the REST `state` string for an auto-disabled scheduled workflow | Pattern 6 | Watchdog check misses the disabled state; low impact (fallback: also alert on "no scheduled run in 8 days") |
| A4 | A `workflow_call` reusable workflow honours its own workflow-level `concurrency` (`queue: max`) and sees the caller's `schedule` event, `github.ref` and `vars` | Pattern 5, Open Question 1 | Thin-caller design fails; fall back to self-contained final-lock workflows. Confirm in the rehearsal |
| A5 | GitHub emails the repository owner for failed scheduled runs (cron-syntax editor) and for assigned/mentioned issues | Pattern 6 | Alerts are not seen; the user must confirm Actions notification settings in the plan checkpoint |
| A6 | `protego` is BSD-licensed and widely used (Scrapy dependency) | Package audit | Replace with a hand-written matcher |
| A7 | Making the full suite pass on Postgres needs "a handful" of portability fixes (not a rewrite) | Open Question 4 | OPS-03 slips; budget a dedicated plan with slack |
| A8 | Titan's `totalHits` is the count of all currently open roles (no hidden filter) | DATA-07 | Series is a count of something slightly different; label it exactly as the site shows |
| A9 | `gh` and `python3` (3.12) are present on `ubuntu-24.04` runners | Patterns 4, 6 | Add an install step |
| A10 | Same-day reruns of a collector (manual dispatch) are acceptable as additional rows | Pattern 2 | If the user wants one row per day, add a "skip if ok already today" rule |
| A11 | The `protect-main` ruleset needs no change for bot pushes (Phase 1 pushes by the bot already succeed) | Pattern 4 | Push rejected; adjust the ruleset |

## Open Questions

1. **Final-lock structure: thin callers into `lock.yml`, or two self-contained workflows?**
   - Known: CONTEXT D-05 wants two independent triggers in separate files; D-08 wants the dry run through `lock.yml` rehearsal mode.
   - Unclear: independence of code versus duplication (about 80 lines each); A4 (reusable-workflow concurrency semantics) is unverified.
   - Recommendation: thin callers (`final-lock-a.yml`, `final-lock-b.yml`) calling `lock.yml` via `workflow_call`, with `lock.yml` frozen after the dry run; confirm A4 in the rehearsal and fall back to self-contained copies (with a test asserting the shared steps are identical) if it fails.
2. **Per-company final locks and post-EPR weekly locks need new CLI behaviour.**
   - Known: `nowcast predict` has no ticker filter and exits 3 whenever a company is refused.
   - Recommendation: add `--ticker` (repeatable, must be an enabled company, unknown value exits 2) and `--skip-expired`; both are additive, hashed-file-neutral, and covered by `tests/ledger/test_predict_e2e.py` style tests.
3. **Careers decisions (DATA-07) need the user.**
   - Known: ETERNAL terms prohibit automated access; DMART exposes no machine-readable feed; TITAN's page is technically collectable but its terms status is ambiguous.
   - Recommendation: record ETERNAL and DMART `unavailable` with reasons in `config/sources.toml`; make TITAN a `checkpoint:decision` (collect vs `unavailable`), defaulting to `unavailable` until the user confirms. All three outcomes satisfy DATA-07.
4. **OPS-03 scope: what does "full suite on Postgres" mean?**
   - Known: `ci-postgres.yml` sqlite job runs `uv run pytest -q` (Postgres-marked tests skip) and the Postgres job runs only `uv run pytest tests/postgres -m postgres -q -rs` (26 tests). About 15 test files use the `migrated_sqlite` fixture; the project has about 374 test functions.
   - Recommendation: introduce a `migrated_db` fixture parametrised by backend, reusing the guarded scratch-schema factory from `tests/postgres/conftest.py` (moved to the root `conftest.py`), mark SQLite-only tests (`sqlite_master`, triggers via PRAGMA) `sqlite_only`, and run `uv run pytest -q` unfiltered in the Postgres job with `CALLEDIT_REQUIRE_PG=1`. Budget this as its own plan (A7) and land it after the verifier and collectors. If the user prefers the minimal reading, keep the current two jobs and add the verifier step plus new Postgres tests for `collector_runs`.
5. **Forward data has no outside witness.** Rows live only in Supabase (D-12) and, in Phase 2, no lock reads them, so "each lock's `feature_snapshot` hash pins what it saw" is vacuous until a model reads them in Phase 4. Recommendation: state this honestly in the docs; consider a daily digest hash of the day's rows in a later phase.
6. **"Refusal" notes in `nowcast official` cannot come from the ledger** (guard refusals append nothing). Recommendation: promise gap and VOID notes only; mention refusals only if a future phase records them.
7. **Official call with multiple `model_version`s (Phase 4).** Recommendation: implement per-model internally; keep the Phase 2 headline as the spec states; flag for Phase 4.
8. **Apple `robots.txt` wording** (`Disallow: /*/lookup?`) vs the documented `/lookup?id=` API form. Recommendation: use exactly the documented form, one batched call per day, descriptive UA, and state the reading in `docs/`; the user may prefer to drop the lookup and use only the RSS feed (rank only) if uncomfortable.
9. **D-03 says "rules hash has drifted from seq 0"; D-17 says not to hardcode seq 0.** Recommendation: implement the drift check against the latest rules record (identical today); say so in the docs.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| uv | all | yes | 0.13.9 | - |
| Python 3.12 | pinned runtime | yes (via `uv run --python 3.12`; also 3.13.15 system) | 3.12.16 | - |
| Node | `npm test --prefix web` (existing CI) | yes | present | - |
| `gh` CLI (local) | repo variable, runs, issues | yes (authenticated as the repo owner) | present | - |
| curl | probes | yes | present | - |
| Docker | local Postgres | **no** | - | CI service container; local PG tests need `TEST_DATABASE_URL` (a guarded scratch schema on Supabase, as in Phase 1) |
| `ots` CLI | proof upgrade | Linux runner only (Windows crashes, `pyproject.toml:26`) | 0.8.0 | none locally; use Actions |
| Apple RSS / iTunes lookup / Play / Titan careers from **GitHub runners** | daily collection | **unverified** | - | per-source `failed` rows, red run; see A1 |
| Repo variable `LOCKS_ENABLED` | weekly lock | not set (`gh variable list` empty) | - | user sets it |
| Postgres service (`postgres:17`) in CI | OPS-03 | yes (exists in `ci-postgres.yml`) | 17 | - |

**Missing dependencies with no fallback:** none blocking; reachability from runners (A1) is the one unknown that can block DATA-05..07 and needs a rehearsal run.
**Missing dependencies with fallback:** Docker (CI container and scratch schemas used instead).

## Validation Architecture

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest 9.2.0 with hypothesis 6.170.15, time-machine 3.6.0; new: respx 0.23.1 |
| Config file | `pyproject.toml` `[tool.pytest.ini_options]` (`testpaths = ["tests"]`, markers `postgres`, `slow`) |
| Quick run command | `uv run pytest -q -x -m "not postgres and not slow" tests/data tests/nowcaster tests/scripts` |
| Full suite command | `uv run pytest -q` (Postgres-marked tests skip locally; CI Postgres job sets `TEST_DATABASE_URL` and `CALLEDIT_REQUIRE_PG=1`) |
| Leakage meta | `uv run pytest tests/leakage -q --reader=leaky-le` must exit non-zero (existing; keep green after forward-series additions) |
| Lint | `uv run ruff check .` (CI runs it; line length 100) |
| JS vectors | `npm test --prefix web` (unchanged) |

Phase 1 baseline for regression: 651 passed, 36 deselected (Postgres) on the non-Postgres selection `[VERIFIED: .planning/phases/01-first-baseline-only-lock/01-13-SUMMARY.md:91]`.

### Phase Requirements to Test Map

| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| DATA-04 | `collector_runs` insert-only; UPDATE/DELETE/REPLACE/TRUNCATE rejected; failed source writes zero observations; `unavailable` makes no HTTP call | unit + trigger | `uv run pytest tests/data/test_collector_runs.py tests/ledger/test_migrations.py -q` | Wave 0 (new) / extend |
| DATA-04 (PG) | Postgres triggers, RLS and `db check` cover `collector_runs` | integration (Postgres) | `uv run pytest tests/postgres -m postgres -q` | extend `test_pg_store_and_check.py` |
| DATA-05 | Apple feed parse, rank/charted rows, lookup rating count, retry on 504, no retry on 403, availability >= receipt | unit (respx, recorded fixtures) | `uv run pytest tests/data/test_collectors_apple.py -q` | Wave 0 |
| DATA-06 | Play wrapper: httpx fetch + `parse_dom` (monkeypatched), SSL context restored after import, failure flag, robots disallow => `unavailable` | unit | `uv run pytest tests/data/test_collectors_play.py -q` | Wave 0 |
| DATA-07 | Titan `totalHits` parse (recorded snippet); ETERNAL/DMART `unavailable` with reason and zero requests; robots matcher on real robots text | unit | `uv run pytest tests/data/test_collectors_careers.py tests/data/test_robots.py -q` | Wave 0 |
| DATA-08 | `collect.yml`: cron `0 2 * * *`, own group, read-only permissions, secret only in step env, SHA-pinned actions; first scheduled run observed | structural + manual | `uv run pytest tests/scripts/test_collect_workflow.py -q` | Wave 0; manual: Actions tab after merge |
| LEDG-06 | `lock.yml` schedule + `LOCKS_ENABLED` gate + `queue: max` + existing guards intact; `official` derivation cases | structural + unit + property | `uv run pytest tests/scripts/test_lock_workflow.py tests/nowcaster/test_official.py -q` | extend / Wave 0 |
| LEDG-11 | Verifier PASS on the real ledger; FAIL when any single byte is flipped; golden vectors; snapshot/proof/rules-drift failures; stdlib-only | unit + property | `uv run pytest tests/scripts/test_verify_ledger.py -q` | Wave 0 |
| OPS-02 | Final crons parsed from both files are >=48h before each EPR computed from the universe + fiscal calendar, distinct files, year guard; watchdog findings with a fixed clock; `inject_failure` path; dry-run evidence | structural + unit + manual | `uv run pytest tests/scripts/test_final_lock_schedule.py tests/nowcaster/test_watchdog.py -q` | Wave 0; manual: rehearsal checklist |
| OPS-03 | CI definition has SQLite and Postgres jobs running the full suite plus the verifier; both green on `main` | structural + CI | `uv run pytest tests/scripts/test_ci_workflow.py -q`; then Actions | Wave 0 |

Additional invariants worth their own tests: the SHA-256 of `PREREGISTRATION.md` and `config/universe.toml` equals the live seq 0 record (Pitfall 1); forward series pass the existing leakage property (rows with `available_at >= cutoff` leave a feature read bit-identical) and the three leaky readers still fail the suite; `no_ambient_clock` still passes with the new modules; runner variable collision test extended for any new Settings field.

### Sampling Rate
- **Per task commit:** `uv run pytest -q -x -m "not postgres and not slow"` over the touched directories, plus `uv run ruff check .`
- **Per wave merge:** `uv run pytest -q` and `npm test --prefix web`
- **Phase gate:** full suite green locally; `ci-postgres` green on `main` (both SQLite and Postgres jobs); rehearsal checklist signed off; then `/gsd-verify-work`

### Wave 0 Gaps
- [ ] `tests/data/test_collector_runs.py`, `test_collectors_apple.py`, `test_collectors_play.py`, `test_collectors_careers.py`, `test_robots.py`
- [ ] `tests/fixtures/forward/` recorded, trimmed real responses (Apple feed with the 6 known IDs, lookup JSON, a Titan `eagerLoadRefineSearch` snippet, real robots.txt texts for Play, Apple, Titan, Eternal-404, DMart-empty-disallow)
- [ ] `tests/scripts/test_verify_ledger.py` (loads the script via `importlib`; includes the AST test "imports only `sys.stdlib_module_names`, never `nowcaster`")
- [ ] `tests/nowcaster/test_official.py`, `test_watchdog.py`
- [ ] `tests/scripts/test_final_lock_schedule.py`, `test_collect_workflow.py`, `test_watchdog_workflow.py`, `test_ci_workflow.py`
- [ ] Shared backend-parametrised DB fixture (root `conftest.py`) if Open Question 4 is accepted
- [ ] Framework installs: `respx==0.23.1` (dev group), runtime deps above, `uv lock`

## Security Domain

> `security_enforcement` is on (absent/true in `.planning/config.json`; `security_asvs_level: 1`, `security_block_on: high`).

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | no (no user-facing auth) | - |
| V3 Session Management | no | - |
| V4 Access Control | yes (workflow permissions, DB schema, RLS) | Least-privilege `permissions:` per job (`contents: read` for collect and check; `contents: write` only for lock and proof upgrade; `issues: write` only on the alert step); RLS with no policies and anon/authenticated REVOKE on the new table; live writes only in Actions on `refs/heads/main` |
| V5 Input Validation | yes (untrusted third-party HTML/JSON, workflow inputs) | Strict pydantic/regex validation of every parsed field; response size cap; `Decimal` conversion with finite checks; quarter and ticker inputs validated by regex before any shell use; inputs reach the shell only through `env:` (existing test enforces) |
| V6 Cryptography | yes (SHA-256 verification) | stdlib `hashlib`; no custom crypto; TLS verification stays on (restore the SSL context after importing google-play-scraper; never `verify=False`) |
| V7 Error handling / logging | yes | Fixed error vocabulary (class name only), never print `DATABASE_URL`; no `set -x` (existing test) |
| V10 Malicious code / supply chain | yes | Exact dependency pins + `uv sync --locked`; actions pinned to commit SHAs (existing test regex `[\w./-]+@[0-9a-f]{40}`); batch legitimacy checkpoint for new PyPI names |
| V12 Files and resources | yes | Verifier reads local files only; no path from untrusted input; proofs are binary-parsed with fixed offsets |
| V13 API and web service (outbound) | yes | Fixed allow-list of hosts from `config/sources.toml`; `follow_redirects=False` (or same-host only); timeouts; descriptive UA; one request per app per day; SSRF not reachable (no user-supplied URLs) |

### Known Threat Patterns for this stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Workflow script injection via dispatch inputs | Tampering / Elevation | Inputs only via `env:`; regex-validated quarter/ticker; test that no `run:` block contains `${{` (existing) |
| Secret leakage (`DATABASE_URL` in logs, issue bodies) | Information disclosure | Step-level `env` only (existing test); issue body built from fixed findings text, never from exception messages containing URLs |
| Unattended live write authority via `schedule` | Elevation | `LOCKS_ENABLED` variable gate, `refs/heads/main` check, verify-before-append abort, concurrency group, `permissions` minimal |
| Silent history rewrite of the ledger or forward data | Tampering | Insert-only triggers on `collector_runs` and store; export byte-prefix rule; verifier on every push and daily; OTS + git witnesses |
| Poisoned third-party response (huge page, malformed JSON, unexpected HTML) | Tampering / DoS | Size cap, timeouts, strict parse, status `failed` and zero rows on any parse error |
| TLS downgrade through library side effect | Spoofing | Restore `ssl._create_default_https_context` after the Play parser import; test it |
| Cancelled/lost final lock through concurrency replacement | Denial of service | `queue: max`, short jobs, watchdog detection |
| Dependency typosquat (`protego`, others) | Tampering | Exact pins, lockfile, legitimacy checkpoint; confirm the project name on PyPI points to github.com/scrapy/protego |
| GitHub-wide cron outage / disabled schedules | Denial of service | Acknowledged shared risk; watchdog state check; manual dispatch window |
| Issue/mention spam | Repudiation (low) | One open issue with a label, comment only on change |

## Sources

### Primary (HIGH confidence)
- Repository files read this session: `.planning/phases/02-the-record-runs-itself/02-CONTEXT.md`, `.planning/REQUIREMENTS.md`, `.planning/STATE.md`, `.planning/ROADMAP.md`, `PREREGISTRATION.md`, `config/universe.toml`, `.github/workflows/lock.yml`, `.github/workflows/ci-postgres.yml`, `scripts/ots_explorer_check.py`, `tests/scripts/test_lock_workflow.py`, `tests/leakage/test_no_ambient_clock.py`, `tests/conftest.py`, `tests/postgres/conftest.py`, `nowcaster/src/nowcaster/{cli,lock,rules,exit_codes,clock,universe}.py`, `nowcaster/src/nowcaster/ledger/{chain,canonical,export,head,records}.py`, `data/src/calledit_data/{db/*,pit/reader.py,store/writer.py,calendar/*,seed/loader.py}`, `data/migrations/{env.py,versions/0002_pit_store.py}`, `ledger/ledger.jsonl`, `.planning/phases/01-first-baseline-only-lock/01-13-SUMMARY.md`
- Live probes of Apple RSS, iTunes lookup, Google Play details (via `google-play-scraper==1.2.7`), robots.txt of Play, Apple (two hosts), DMart, Titan (two hosts), Eternal; careers pages of DMart, Titan, Eternal; local Python 3.12.16 `robotparser` and `protego` tests; real OTS proof header parse against the committed ledger
- PyPI JSON API (httpx, tenacity, respx, google-play-scraper, protego) and `gsd-tools query package-legitimacy check`
- `gh api` for repo visibility (public), ruleset `protect-main` (rules: deletion, non_fast_forward; no bypass actors), workflow list, runs, variables (none), ghost run 45475002224 (`status: queued`, event `workflow_dispatch`, not blocking: three later lock runs completed)

### Secondary (MEDIUM confidence)
- docs.github.com events page: schedule semantics (default branch only; delays and dropped jobs under load; 60-day inactivity disable; notifications to the user who last modified the cron; `github.event.schedule`) - via WebFetch summary
- docs.github.com workflow-syntax and concurrency pages: `queue: single|max`, pending-run cancellation, `queue: max` incompatible with `cancel-in-progress: true` - via WebFetch summary (two independent fetches agreed)
- docs.github.com contexts page: `vars` and `inputs` available in job-level `if`
- policies.google.com/terms: automated access prohibited "in violation of the machine-readable instructions (for example, robots.txt files...)"
- eternal.com/policies/terms-of-service (s. VII 2(d), X 1(w)/(ab)) and titancompany.in/terms-%26-condtions (Site Security) - via WebFetch summary, quotes not independently re-read in full
- performance-partners.apple.com/search-api: about 20 calls per minute

### Tertiary (LOW confidence)
- WebSearch results for DMart/CaratLane/District Play package IDs (third-party aggregators); superseded by live `app()` probes that confirmed `in.dmart`, `com.caratlane.android`, `com.application.zomato.district`

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH for the pins and the parser-only decision (read source, ran it); MEDIUM for protego (name not from an authoritative project doc)
- Architecture: HIGH for the Phase 1 integration points (read every touched file); MEDIUM for reusable-workflow concurrency (A4) and `schedule`-path behaviour that only the first real scheduled runs can confirm
- Pitfalls: HIGH for hashed-file drift, queue cancellation, TLS side effect, robotparser wildcards (all reproduced or read this session); MEDIUM for Postgres-suite portability effort
- Careers terms: MEDIUM (Eternal clear; Titan ambiguous; DMart no feed)
- Runner reachability of the sources: LOW until rehearsed from Actions

**Probe hygiene note:** the research probes sent a User-Agent that named the public repository; the production collectors' descriptive User-Agent (D-14) is a separate decision to set in `config/sources.toml`.

**Research date:** 2026-11-27
**Valid until:** 2026-12-04 for the live-source facts (rank feed format, careers pages, Play parser behaviour can change without notice); the code-integration findings hold until the files named above change.
