---
phase: 02-the-record-runs-itself
plan: "04"
subsystem: ledger
tags: [official-call, ledger, derivation, cli, LEDG-06]
requires:
  - phase: 01-first-baseline-only-lock
    provides: the hash-chained ledger, ledger/ledger.jsonl, reveal_calendar, PREREGISTRATION section 8
provides:
  - "nowcast official: the official call per company and quarter, derived on read from the public ledger"
  - "nowcaster.official: load_ledger (chain-checking loader), derive (pure), OfficialCall, OfficialError"
  - "docs/OFFICIAL-CALL.md: Phase 2 implementation choices for D-17"
affects: [phase-04-grading, phase-05-export, watchdog]
tech-stack:
  added: []
  patterns: ["derive-on-read, store nothing", "fail closed on a ledger file that does not chain"]
key-files:
  created:
    - nowcaster/src/nowcaster/official.py
    - docs/OFFICIAL-CALL.md
    - tests/nowcaster/test_official.py
  modified:
    - nowcaster/src/nowcaster/cli.py
key-decisions:
  - "Headline is the overall last valid lock; per_model is exposed for Phase 4 to decide a headline policy"
  - "reveal_at is passed to derive as a ticker mapping; the CLI fills it from reveal_calendar when a store holds reveal events"
  - "Only gap and VOID notes exist; guard refusals append nothing so they cannot be shown"
requirements-completed: [LEDG-06]
status: complete
metrics:
  duration: "about 40 minutes"
  completed: 2026-11-29
commits: 2
plan_head_before: b93c5dd35a1fb175a8a80dc9bd53fbff9a4873a9
plan_head_after: c4651ae78ad335be9cde2b2b50eb4849dd1ea2b2
actuals:
  tokens: 9000
  tasks: 2
  commits: 2
---

# Phase 2 Plan 04: `nowcast official` Summary

**The official call is now derived on every read from the public `ledger/ledger.jsonl` by a pure function, bound to a rules record through `rules_seq`/`rules_hash`, and stored nowhere; a ledger that does not chain is refused.**

## What was built

- `nowcaster/src/nowcaster/official.py`
  - `load_ledger(path)` re-hashes every raw line with SHA-256, requires canonical ASCII lines ending in LF, `seq` running from 0 and every `prev_hash` chaining. It raises `OfficialError` naming only a seq.
  - `derive(records, tickers, quarter, reveal_at)` returns one `OfficialCall` per ticker. A prediction is valid iff it is bound to an earlier rules record whose hash matches `rules_hash`, `locked_at` is strictly before its `earliest_plausible_reveal`, and (when a `reveal_at` is known) strictly before it, otherwise it is VOID. The official record is the highest valid `seq`. Notes list gap records, VOID and invalid records, and a `no valid lock` line when there is no call. `per_model` holds each `model_version`'s last valid lock.
- `nowcast official --quarter Q3FY27 [--ledger-dir ledger]` in `cli.py`. Bad quarter exits 2, a missing or forged ledger exits 1, it never writes. It reads reveal events through the existing `_open_store` and `reveal_calendar` when a store exists, and prints `reveal events consulted: none` otherwise.
- `docs/OFFICIAL-CALL.md` states the rule, the Phase 2 choices (`rules_seq` binding, a gap is not a lock, refusals are not in the ledger), what NO OFFICIAL CALL means (a published miss) and the Phase 4 per-model note. `PREREGISTRATION.md` and `config/universe.toml` are untouched.

## Verified output (real ledger, head seq 3)

```
DMART Q3FY27 OFFICIAL seq=1 locked_at=2026-11-26T09:51:33Z point_inr_cr=21031.59 model_version=baseline-sqly@1.0.0 lock_kind=dispatch rules_seq=0
ETERNAL Q3FY27 OFFICIAL seq=2 ... point_inr_cr=28978.03 ...
TITAN Q3FY27 OFFICIAL seq=3 ... point_inr_cr=35298.09 ...
```

`--quarter Q2FY27` prints `NO OFFICIAL CALL` for all three. `uv run nowcast universe` hash is unchanged (`ad2d7c1f...`).

## Tasks

| Task | Name | Commit |
| ---- | ---- | ------ |
| 1 | Tracer: `nowcast official` on the real committed ledger | e03928a |
| 2 | Full derivation rules, tests and docs/OFFICIAL-CALL.md | c4651ae |

Tracer feedback gate: the `<verify>` commands (pytest and the live CLI run) were re-run end to end after Task 1 and passed before Task 2 expanded it.

## Tests

`tests/nowcaster/test_official.py` has 25 passing tests covering all nine behaviours (last valid lock, gap note, VOID with and without a known reveal_at and at exactly reveal_at, strict EPR boundary, rules binding including a forward binding and an amended rules record, NO OFFICIAL CALL, per-model grouping with the headline pinned, purity, CLI writes nothing and no `official` column in any table, forged ledgers: changed byte, missing line, swapped pair, no trailing newline, CRLF, empty). `tests/ledger` and `tests/nowcaster/test_official.py` together: 265 passed. Full suite `uv run pytest -q -m "not postgres"`: 882 passed, 43 deselected. `uv run ruff check .` is clean.

## Deviations from Plan

None - the plan was executed as written. One note: the forward-binding case (a prediction naming a later rules record) cannot exist in a real hash chain, so that test feeds `derive` hand-made records to prove the check anyway.

## Known Stubs

None.

## Threat Flags

None. The command reads the committed ledger and, optionally, the reveal store; it adds no endpoint, no write path and no new trust boundary beyond the two in the plan's threat model.

## Self-Check: PASSED

Files exist (`official.py`, `docs/OFFICIAL-CALL.md`, `test_official.py`); commits e03928a and c4651ae are on the branch.
