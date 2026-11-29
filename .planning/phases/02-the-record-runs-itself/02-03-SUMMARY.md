---
phase: 02-the-record-runs-itself
plan: "03"
subsystem: ledger-verification
tags: [verifier, stdlib-only, calledit-ledger-v1, opentimestamps, rules-drift, ci-guard]
status: complete

requires:
  - phase: 01-first-baseline-only-lock
    provides: calledit-ledger-v1 canonical form, ledger/ export layout, golden hash vectors, the live rules record and first proofs
provides:
  - scripts/verify_ledger.py, a single stdlib-only auditor (exit 0 PASS, 1 FAIL, 2 unusable input) usable on any fresh clone
  - verify, verify_bytes, run_checks and check_paths as importable APIs returning failure strings
  - --check-rules-files DOC UNIVERSE, the D-03 drift gate for the lock pre-gate and watchdog
  - tests/ledger/test_live_rules_hashes.py, the CI guard that a stray edit to a hashed file cannot reach main
affects: [02-08 lock workflow pre/post gate, 02-11 watchdog check job, 02-12 CI, every later plan that touches config or docs]

actuals:
  tokens: 12400
  tasks: 3
  commits: 3
plan_head_before: c25ec1fb3270d1b700bd05b3f597776186bf5050
commits: 3
plan_head_after: 0e5dfb2ffa2c0963bfae62e89b7d03a6a94e9edb

tech-stack:
  added: []
  patterns:
    - "The auditor shares no code with the system it audits: the canonical form is re-implemented and agreed with the golden vectors that the Python builder and the JS twin also satisfy"
    - "Core is an in-memory function (run_checks over bytes and name-to-bytes mappings), so tests mutate bytes without touching disk; the CLI is a thin reader"
    - "Hashes come from raw line bytes; failure messages name a seq and a check and never repeat record contents; hostile file names are sanitised before printing"

key-files:
  created:
    - scripts/verify_ledger.py
    - tests/scripts/test_verify_ledger.py
    - tests/ledger/test_live_rules_hashes.py
  modified: []

key-decisions:
  - "Output is one PASS or FAIL line per check (framing, canonical, seq, prev_hash, genesis, rules_binding, snapshots, proofs, optional rules_files), then `result: PASS (N records, head seq=K hash=H)`; reversible, the checks are what D-16 fixes"
  - "Missing default snapshots/ or proofs/ sibling directories are read as empty (so every prediction FAILs as 'snapshot file missing'), while an explicit --snapshots/--proofs that does not exist is exit 2"
  - "A head record without a verified proof is a note, not a FAIL: D-16 does not require one and the head is then pinned only by git history; the docstring says so"
  - "Rules drift compares against the LATEST rules record (no hardcoded seq 0), per D-17"
  - "File names in snapshots/ and proofs/ must match (0|[1-9][0-9]{0,8}) plus the extension, so a hostile name can neither be followed as a path nor trip the int-conversion digit limit"

requirements-completed: [LEDG-11]

duration: 40min
completed: 2026-11-29
---

# Phase 2 Plan 03: Standalone ledger verifier Summary

**`python3 scripts/verify_ledger.py ledger/ledger.jsonl` audits a fresh clone with the standard library alone: every line hash and `prev_hash`, seq continuity, rules binding, snapshot SHA-256s and each `.ots` header digest, plus a `--check-rules-files` drift gate. No flipped byte in the real ledger, snapshots or proof headers goes unnoticed, and a CI test fails if either hashed file is edited without a new rules record.**

## Performance

- **Duration:** about 40 min
- **Tasks:** 3 of 3
- **Commits:** 3 task commits (plus this summary commit)

## Accomplishments

- **Task 1 (tracer), aa928c3.** Framing (whole LF-terminated ASCII lines, no CR, 50 MB cap), per-line calledit-ledger-v1 canonical check (value domain, key regex, byte-exact re-encoding), seq equals line index, `prev_hash` chain from raw-line hashes, first record is a rules record. PASSes the real ledger; reorder, truncation, re-spacing, CRLF, wrong seq, wrong `prev_hash`, empty file and a missing middle line each exit 1. A missing path or directory exits 2 and prints only the name given, never the parent directories.
- **Task 2, 1265bf5.** Rules binding (each prediction or gap names an EARLIER rules record whose line hash equals `rules_hash`, with a per-rules-seq report), snapshot check (SHA-256 of `snapshots/<seq>.json`; missing, altered, stray and oddly named files all FAIL), proof check (65-byte OpenTimestamps header: magic, version 1, SHA-256 op, digest equals the hash of that ledger line; wrong name, beyond-ledger and malformed headers FAIL), and `--check-rules-files`. Golden accept and reject vectors drive the verifier's own canonicaliser (18 accept, 20 reject, all agree). An AST test pins the imports to `sys.stdlib_module_names` with a planted-violation self-check, and a subprocess test runs the script with `nowcaster` and `calledit_data` blocked.
- **Task 3, 0e5dfb2.** `tests/ledger/test_live_rules_hashes.py` reads the ledger as plain JSON lines (no project import), hashes the two files as raw bytes and compares them with the latest rules record. The failure text says in plain words that an edit makes every unattended lock refuse until a new rules record is appended with `nowcast rules`, and that collector configuration belongs in `config/sources.toml` and documentation in `docs/`. A second test keeps both files `-text`.

## Verification

| Check | Result |
|-------|--------|
| `uv run pytest tests/scripts/test_verify_ledger.py -q` | 105 passed (every-byte test about 25 s, so not marked slow) |
| `uv run pytest tests/ledger/test_live_rules_hashes.py tests/ledger/test_hashed_files_bytes.py -q` | 24 passed |
| `uv run python -I scripts/verify_ledger.py ledger/ledger.jsonl --check-rules-files PREREGISTRATION.md config/universe.toml` | exit 0, nine PASS lines incl. `rules_binding: all 3 prediction/gap record(s) are bound to rules seq 0`, `result: PASS (4 records, head seq=3 hash=5ce23711...)` |
| every single-byte flip over ledger.jsonl, 3 snapshots and bytes 0-64 of both proofs (about 15,000 verifications) | all noticed |
| `npm test --prefix web` | 41 passed (JS vectors untouched) |
| `uv run ruff check .`, `ruff format --check scripts tests` | clean |
| `uv run pytest -q -m "not postgres"` (whole suite, with the three new files) | 857 passed, 43 deselected, 7 min 34 s |

## Deviations from Plan

### Verification method

**1. [Task 3 acceptance] Negative check done in code, not by hand-editing a hashed file.** The acceptance says to append one byte to `config/universe.toml` by hand, watch the guard fail, then revert. The sandbox refused an in-place edit of that protected file (and the plan forbids editing it), so the equivalent is a permanent test, `test_the_guard_fails_on_a_single_appended_byte`, which copies both files to a temp directory, appends one byte to each in turn and requires the guard to fail with the explanatory message. `config/universe.toml` and `PREREGISTRATION.md` were never modified.

### Plan-level notes

- The tasks are marked `tdd="true"`, but the plan type is `execute`, so each task is one commit with tests and implementation together (the same pattern as 02-02) rather than separate RED and GREEN commits. The tests were written before the implementation and run to confirm they exercised it.

## Known Stubs

None.

## Threat Flags

None. No new endpoint, auth path or schema. T-02-09 to T-02-12 are mitigated as planned: stdlib-only with an AST test (T-02-09), exhaustive byte-flip, truncation, reorder and unchained-append tests (T-02-10), the CI guard and the `--check-rules-files` gate (T-02-11), strict name regexes, no path derived from record contents, symlinks and non-files reported rather than followed, and the size caps (T-02-12). T-02-SC: no install, no dependency change.

## Limits stated plainly

The proof check reads only the header digest; whether the remainder reaches a Bitcoin block belongs to the OpenTimestamps client and `scripts/ots_explorer_check.py`. A head record with no proof is pinned only by git history (the verifier prints a note). The verifier proves the file set is self-consistent; proofs and git history pin it in time.

## Self-Check: PASSED

- Files exist: `scripts/verify_ledger.py`, `tests/scripts/test_verify_ledger.py`, `tests/ledger/test_live_rules_hashes.py` (all FOUND).
- Commits aa928c3, 1265bf5, 0e5dfb2 are ancestors of HEAD.
- `PREREGISTRATION.md`, `config/universe.toml`, STATE.md and ROADMAP.md are unchanged against the base (empty diff).

## Wiring left to later plans

`lock.yml` pre/post gate (02-08), watchdog check job (02-11) and the CI job (02-12) call this script; none is wired here.
