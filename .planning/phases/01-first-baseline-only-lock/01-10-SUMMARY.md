# 01-10 Summary: PREREGISTRATION.md and the freeze checkpoint

Written on 2026-12-11, after the fact, from git history only. Plan 01-10 was completed on
2026-11-24 but no summary was written then; `/gsd-progress` showed Phase 1 at 12 of 13 summaries
because this file was missing. Nothing below is new work: every line is taken from the four
commits listed, and each claim names the commit it comes from.

## Commits (in commit-time order, IST)

| Commit | Time (IST) | Message |
|---|---|---|
| `cbef68c` | 2026-11-24 17:38:49 | data(01): verify seed rows, confirm Eternal Blinkit break Q2FY26-Q3FY26 |
| `3fe21cb` | 2026-11-24 17:54:10 | rules(01): refuse tied vintages and early locks; record open-edge decisions D-30..D-34 |
| `105a86d` | 2026-11-24 18:11:54 | docs(01-10): PREREGISTRATION.md (12 sections) and hashed-file byte tests |
| `96b0e60` | 2026-11-24 20:17:29 | freeze(01): confirm ISINs, reword Eternal break section with verified letter figures |

Only `105a86d` carries the `01-10` tag; the other three were committed as `(01)` during the
freeze checkpoint, which is why the plan's work was not traced to it.

## What each commit did

**`cbef68c` (seed verification, Eternal break):**
- `data/seed/quarterly_revenue.csv`: all 24 rows set to `verified = Y` (user verification,
  24 Nov 2026); LF line endings, no BOM; the ETERNAL Q1FY26 note no longer calls it post-break.
- `config/universe.toml`: `eternal-blinkit-inventory` set to start Q2FY26, end Q3FY26,
  `confirmed = true`; the source note was updated.
- Tests: universe tests expect the confirmed range; the lock-guard test un-confirms the break
  explicitly so it is still refused (exit 4).

**`3fe21cb` (decisions D-30..D-34 in code):**
- Reader: two vintages of one period sharing the latest `available_at` with different values
  raise `TiedVintageError`; the baseline refuses with reason `tied_available_at`.
- Lock: a lock earlier than the latest rules record is refused (`lock_before_rules`); a repeated
  predict appends a later record and leaves earlier ones untouched.
- `config/universe.toml`: the `gst2.0` note says flagged, not adjusted, treatment decided in
  Phase 3 as a dated amendment. ETERNAL/TITAN `isin_confirmed` deliberately left unchanged.
- `01-10-PLAN.md` and `01-CONTEXT.md` updated with D-30..D-34.

**`105a86d` (Task 1 of the plan):**
- `PREREGISTRATION.md` added (12 sections, 299 lines, LF-only ASCII), describing the code as
  implemented: four baseline reason codes, the guard refusals including `lock_before_rules` and
  `quarter_not_started`, the Eternal break Q2FY26-Q3FY26, GST 2.0 flagged not adjusted, and
  official call = last valid lock.
- `tests/ledger/test_hashed_files_bytes.py` added (148 lines): pins the bytes of the four hashed
  files and keeps the preregistration in step with the code.
- The commit message records that no rules record was made and nothing was pushed in it.

**`96b0e60` (freeze):**
- `PREREGISTRATION.md` section 6 reworded with the shareholder-letter figures (Q1 FY26 about 3%
  own inventory, Q2 FY26 about 80%, Q3 FY26 about 90%) and the disclosed overshoot limit for the
  (Q2FY27, Q2FY26) pair.
- `config/universe.toml`: `isin_confirmed = true` for ETERNAL and TITAN (the user checked all
  three on NSE/BSE). With `cbef68c`, all three companies and the Eternal break are confirmed.
- Tests updated for the fully confirmed universe.

## Must-haves of the plan, against the history

| Must-have | Evidence |
|---|---|
| D-30..D-34 reflected in code and PREREGISTRATION.md | `3fe21cb` (code), `105a86d` (document) |
| PREREGISTRATION.md committed LF-only, bytes pinned | `105a86d` (`test_hashed_files_bytes.py`) |
| Every seed row verified = Y | `cbef68c` |
| `isin_confirmed = true` for all three, Eternal break `confirmed = true` | `cbef68c`, `96b0e60` |
| `nowcast rules --dry-run` hash equals the committed blob; dev-DB preview points | Not recorded in these commits. The live lock in 01-13 cites "the Plan 01-10 preview" points 21031.59 / 28978.03 / 35298.09, but no output of that preview is in git. |

## Files touched by plan 01-10 work

`PREREGISTRATION.md`, `config/universe.toml`, `data/seed/quarterly_revenue.csv`,
`data/src/calledit_data/pit/reader.py`, `nowcaster/src/nowcaster/baseline.py`,
`nowcaster/src/nowcaster/lock.py`, `nowcaster/src/nowcaster/rules.py`, and tests under
`tests/data`, `tests/leakage`, `tests/ledger`, `tests/nowcaster`.
