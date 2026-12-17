---
gsd_state_version: "1.0"
current_phase: 02
current_phase_name: The Record Runs Itself
status: executing
stopped_at: "04-01 public paper live 2026-12-15 (https://kashitop.github.io/called-it/); awaiting first live weekly run"
last_updated: "2026-12-15T15:30:00.000Z"
last_activity: 2026-12-15
last_activity_desc: Phase 4 (The Public Paper) 04-01 shipped to GitHub Pages; LOCKS_ENABLED=true since 14 Dec; awaiting first live weekly run
state_head: 21de27f2968d8a507e7362e8b2537b0092a0399b
progress:
  total_phases: 6
  completed_phases: 1
  total_plans: 27
  completed_plans: 26
  percent: 17
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-11-17)

**Core value:** Provably honest predictions: every call uses only data public at the time, is locked with a verifiable hash before the reveal, is never edited, and is graded in public against a naive baseline, even when the baseline wins.
**Current focus:** Phase 02 — The Record Runs Itself

## Current Position

Phase: 02 (The Record Runs Itself) — EXECUTING
Plan: 14 of 14 (02-01..02-13 complete)
Status: 02-14 SIGNED OFF (2026-12-14). Phase 2 complete pending the first live weekly run (Tue 15 Dec 2026 06:00 UTC). R7 closed; final-lock-margin merged to main (CI green); LOCK_QUARTER=Q3FY27 and WEEKLY_LOCKS_FROM=2026-12-15 set. LOCKS_ENABLED is still unset and must only be set by the owner. Evidence: .planning/phases/02-the-record-runs-itself/02-14-EVIDENCE.md; steps: docs/GO-LIVE-CHECKLIST.md.
Last activity: 2026-12-14 — 02-14 sign-off, go-live variables set, LOCKS_ENABLED left to the owner

Phase: 04 (The Public Paper) — 04-01 SHIPPED 2026-12-15 (commit efd4996). Static broadsheet on GitHub Pages at https://kashitop.github.io/called-it/, built by .github/workflows/site.yml (concurrency group `pages`, read-only, rebuilds after lock/final-lock/watchdog runs and daily). Phase numbering PROVISIONAL: the old Phase 4 (main model) is now "Phase 4M (deferred)" in ROADMAP.md; owner to confirm. LOCKS_ENABLED=true (set 2026-12-14T19:34:28Z); the 15 Dec scheduled weekly lock had not fired as of 15:30 UTC (scheduler delays of 11-19h seen before).

Phase 3 (branch `phase-3`, draft PR #2, do not merge): built, awaiting owner review. Last activity 2026-12-17: extended revenue history candidates (21 rows, all verified=N) and leakage tests; real seed alone still gives 0 backtest folds until the owner verifies rows (03-VERIFY-SEED.md). The 2026-12-13 phase-3 status line ("02-14 awaiting sign-off") is superseded by the main status above.

Progress: [██░░░░░░░░] 17% (1 of 6 phases)

## Performance Metrics

**Velocity:**
- Total plans completed: 0
- Average duration: -
- Total execution time: 0.0 hours

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| - | - | - | - |

**Recent Trend:**
- Last 5 plans: -
- Trend: -

*Updated after each plan completion*

## Accumulated Context

### Decisions

Decisions are logged in the PROJECT.md Key Decisions table.
Recent decisions affecting current work:

- Roadmap: Phase 1 holds every [CRITICAL] requirement (24) and nothing else. It ends with the first baseline-only lock, git- and OTS-witnessed, by 1 Dec 2026.
- Roadmap: the ledger comes before the main model. Forward-collector cron and weekly-lock automation sit in Phase 2, because missed days and weeks can never be recovered or backfilled.
- Roadmap: FEAT-02 freezes only the Eternal break treatment in Phase 1. The GST 2.0 treatment (FEAT-03) is decided in Phase 3 after seeing the GSTN files, and frozen in the ledger before the first model lock (~15 Dec). User decision, 2026-11-17.
- Roadmap: the OPS-02 final-lock dry run and OPS-03 CI land in Phase 2, well ahead of the mid-December deadline. OPS-01 consolidates all cron and the export commit in Phase 5.
- Roadmap: if ridge is not frozen by ~15 Dec, baseline-only official calls are the accepted fallback.
- Requirements: the app-rank signal is Apple RSS rank plus Play app details, with no Play chart scraping.

### Pending Todos

None yet.

### Blockers/Concerns

- [Phase 1] The DATA-01 seed CSV has to be curated by hand from exchange filings, because NSE and BSE block automated access. It needs at least the quarters the Q3 FY27 baseline uses, with `business_update_at` timestamps and source URLs. It gates the first lock, so start now. The full 12-16 quarter history can be finished in time for the Phase 3 backtest.
- [Phase 1] The repo has no GitHub remote yet, and the LEDG-09 witness needs one. A Supabase project is also needed for the Postgres trigger tests and the production ledger. Decide where the canonical ledger lives before the first lock.
- [Phase 1] Research flag: the OpenTimestamps client and upgrade flow, and Postgres trigger-bypass coverage on Supabase.
- [Phase 1] The baseline-v1 definition (the trailing-YoY window) and the Eternal treatment must be written down before the lock. Eternal's call should carry a "low confidence" label.
- [Phase 2] Research flag: per-company careers-site endpoints and robots.txt.
- [Phase 2] Holiday risks: GitHub cron delays and a Supabase free-tier pause over the New Year.
- [Phase 2] GitHub disables cron after 60 days of repo inactivity.
- [Phase 3] The GST 2.0 treatment (FEAT-03) must be frozen before the first model lock (~15 Dec), so Phase 3 cannot slip past that.
- [Phase 3] Research flag: the GSTN Excel layout and restatements. Also check whether trendspyg works from Actions IPs, and apply for official Trends API alpha access now.

## Deferred Items

Items acknowledged and deferred at milestone close, most recent first:

| Category | Item | Status | Deferred At | Milestone |
|----------|------|--------|-------------|-----------|
| *(none)* | | | | |

## Session Continuity

Last session: 2026-11-26T16:03:45.813Z
Stopped at: Phase 2 context gathered
Resume file: .planning/phases/02-the-record-runs-itself/02-CONTEXT.md
