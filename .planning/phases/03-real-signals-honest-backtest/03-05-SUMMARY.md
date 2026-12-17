---
phase: 03-real-signals-honest-backtest
plan: "05"
status: complete
requirements: [FEAT-03]
---

# 03-05 Summary: GST 2.0 draft

- Wrote `docs/amendments/DRAFT-gst2.md` (commit 28b8f7a): DRAFT banner, status block (not a rules record,
  not hashed, not in effect, not wired), what changed on 22 Sep 2025, flag-not-adjust treatment,
  the flagged quarters computed with the repo calendar (Q2FY26 Q3FY26 Q4FY26 Q1FY27 Q2FY27; Q3FY27
  not flagged), missing evidence (B-05), the path to a dated amendment, open questions.
- Executed inline by the orchestrator (single doc, no code).
- Gates: 7+ sections, banner, flagged list, B-05, no 64-hex hash, LF only, and
  `git diff --exit-code 4a9553e -- ledger PREREGISTRATION.md config/universe.toml` exits 0.
- Deviation: the status sentence was re-wrapped so "not a rules record" sits on one line for the
  grep gate.
- FEAT-03 stays open: the freeze and its rules record are the owner's decision.
