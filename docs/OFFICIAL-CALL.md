# The official call: how it is derived

This page records how `nowcast official` turns the public ledger into one call per company and
quarter (Phase 2, decision D-17, requirement LEDG-06). The rule itself is fixed by
`PREREGISTRATION.md` section 8 ("Repeated locks and the official call"); this page does not
change it, and it is deliberately **not** part of the hashed preregistration. It states the
implementation choices Phase 2 made where section 8 leaves room, so a reader can check them.

Research and educational use only. Nothing here is a buy or sell recommendation.

## The rule as implemented

For one company and one fiscal quarter, the official call is the **last valid prediction
record** in `ledger/ledger.jsonl`, that is, the one with the highest `seq` among the prediction
records for that company and quarter that pass all three checks:

1. **Bound to the rules.** The record's `rules_seq` names an earlier record of kind `rules`
   (an earlier `seq`), and that record's hash equals the record's `rules_hash`. Today the only
   rules record is seq 0, but the binding is read from the record and not hardcoded, so a later,
   visible rules amendment does not break the derivation.
2. **Before the earliest plausible reveal.** `locked_at` is strictly before the record's own
   `earliest_plausible_reveal`. A lock at exactly that instant is not valid.
3. **Before the actual reveal.** When a reveal event is stored for the company and quarter and
   gives a `reveal_at` (the earliest early bound of its known events), `locked_at` must be
   strictly before it. A lock at or after a known `reveal_at` is **VOID**. A VOID lock is never
   official, is printed as a note and is never hidden. While no reveal event is stored the
   command prints `reveal events consulted: none` and only check 2 applies.

The three checks are evaluated for every prediction independently, so a later invalid record
never hides an earlier valid one.

## Phase 2 implementation choices

These are consistent with section 8 but are choices made in Phase 2, stated here rather than
in `PREREGISTRATION.md`:

- **The `rules_seq` / `rules_hash` binding** (check 1). Section 8 says every lock is bound to
  the rules; Phase 2 enforces it at derivation time, record by record.
- **A gap is not a lock.** A `gap` record (a visible baseline refusal such as
  `missing_seed_quarter`) never becomes the official call, and it never voids an earlier valid
  prediction either. It is printed as a note that names the gap's `seq` and `reason_code`.
- **Refusals are not in the ledger.** A guard refusal (`quarter_not_started`,
  `past_earliest_plausible_reveal`, `reveal_event_known`, `invalid_reveal_event`) appends
  nothing, so the command cannot show a note for one. Only gap and VOID notes exist; refusals
  are visible in the workflow logs of the run that was refused.
- **Derived on every read, stored nowhere.** There is no `official` column, flag or file. The
  command reads the public ledger file (not the database), so anyone can reproduce it from a
  clone of the repository, and it writes nothing.
- **Fails closed on a forged file.** Before deriving, the command re-hashes every raw line,
  checks that `seq` runs from 0 without gaps, and checks every `prev_hash`. Any failure exits 1
  and names only a seq. It is not the full audit; `scripts/verify_ledger.py` does that.
  A ledger cut short at its end cannot be seen by the chain alone, which is what the git
  history and the OpenTimestamps proofs of the head are for.

## NO OFFICIAL CALL

If a company has no valid lock for a quarter, the line reads `NO OFFICIAL CALL`. Section 8 says
this counts as a **published miss**, never a silent omission: it is graded in public like any
other call. A company with no records at all reads the same, with the number of records
examined in the note.

## Two models (Phase 4 note)

Section 8 does not look at `model_version`: the headline is the overall last valid lock, whoever
made it. The derivation also groups the valid locks per `model_version` (`per_model`), and the
command prints that grouping when more than one model has locked. Phase 4 will lock a model
record and a baseline record for the same quarter; **Phase 4 decides the headline policy** for
that case (for example, grading each model's own last lock side by side). Until then the
headline is the overall last valid lock, and a test pins that.

## How to reproduce it

```
uv run nowcast official --quarter Q3FY27
```

The output ends each company's line with the `seq`, `locked_at`, `point_inr_cr`,
`model_version`, `lock_kind` and `rules_seq` of the record that is official, so each figure can
be found in `ledger/ledger.jsonl` by its `seq`.
