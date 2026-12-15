# Phase 4: The Public Paper — Context

Source: owner brief of 2026-12-15 (unattended run). Assumptions marked **PROVISIONAL** were made
without the owner and are open for review.

## Goal
A static, salmon-pink broadsheet on GitHub Pages (https://kashitop.github.io/called-it/) that
prints every locked call from `ledger/ledger.jsonl`, lets anyone re-verify the hash chain in the
browser, and grades itself in public once actuals exist. It reads the record; it never writes it.

## Locked by the owner
- Fully static output; data baked in at build time from ledger/, PREREGISTRATION.md,
  config/universe.toml, data/seed. Minimal JS, no tracking, no runtime APIs (explorer links OK).
- Seven sections: front page, ledger, verify, rules, per-company desks, corrections, grading.
- Every rendered number carries a source + timestamp; the build fails otherwise.
- No invented actuals, no accuracy claims, no lookahead, nothing graded client-side.
- site.yml: own `pages` concurrency group, contents: read + pages/id-token, never writes.
- Never touch ledger/, PREREGISTRATION.md, config/universe.toml, lock/collect/watchdog workflows,
  the `ledger`/`ledger-proofs` groups, branch phase-3 / PR #2.

## Decisions taken in this run
- PROVISIONAL P1: phase slot 4 = the public paper; ridge model work moves after it (ROADMAP note).
- PROVISIONAL P2: stdlib Python build + vanilla HTML/CSS/JS (no Node build step, no framework).
- PROVISIONAL P3: system font stacks only (no font download); masthead set in the heaviest local
  serif ("Bodoni 72", Didot, Georgia fallback).
- PROVISIONAL P4: "official call" on the front page = the latest lock per company in the ledger.
  It is labelled "latest lock"; the official call is only fixed at the reveal (PREREG section 8).
- PROVISIONAL P5: proof badge text = what the .ots file attests (block height) + "explorer
  cross-check: see watchdog"; seq 1-2 are shown as "covered by the proof of seq 3 via the chain".
- PROVISIONAL P6: actuals schema `data/actuals/actuals.csv` (ticker, fiscal_quarter,
  actual_inr_cr, reveal_at, first_reported_at, source_url, page_ref, verified, notes);
  header-only until a real first-reported number is verified by the owner.
- PROVISIONAL P7: edition date = the timestamp of the head ledger record (not the build clock),
  so the build is byte-deterministic.
- PROVISIONAL P8: the countdown is the only client-side computation: it subtracts the browser
  clock from the ledger's `earliest_plausible_reveal`. It predicts and grades nothing.
- PROVISIONAL P9: site.yml is not added to watchdog.yml's state filter (file is off-limits).
