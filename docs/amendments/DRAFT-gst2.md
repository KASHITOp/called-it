# DRAFT - GST 2.0 treatment (not in effect)

**Status:** DRAFT, written 2026-12-11 by the unattended run, PROVISIONAL.
This is not a rules record. It is not hashed, it is not in effect, and it is not wired into the features, the
baseline, the lock or any workflow. Until the owner freezes an amendment, PREREGISTRATION.md
section 7 governs, with its frozen sentence:

> GST 2.0 (22 Sep 2025) is flagged, not adjusted; treatment decided in Phase 3 and recorded as a
> dated amendment.

## What changed on 22 Sep 2025

- The GST rate rationalisation ("GST 2.0") took effect on 22 Sep 2025. Source: the `gst2.0` entry
  in config/universe.toml (`effective = 2025-09-22`, source_url
  https://www.business-standard.com/amp/economy/news/tax-turbulence-revenues-take-a-hit-in-first-full-month-of-gst-2-0-125120101323_1.html).
- Reported definition effects, recorded in `.claude/CLAUDE.md` (GST Collections, rated MEDIUM
  there) and **unverified** against the GSTN files:
  - the October 2026 component figures (CGST + SGST + IGST) exclude compensation cess;
  - the October 2025 base is quoted as 1,88,125 crore, against about 1.96 lakh crore reported at
    the time, so year-ago bases appear restated.

## Proposed treatment

- Flag, not adjust (CONTEXT P-14), consistent with PREREGISTRATION.md section 7.
- The GST features stay CGST + SGST + IGST excluding cess, built from the components, never from a
  headline total (CONTEXT P-02). The cess change therefore does not enter them by construction.
- The flag is the feature `break_in_window` (CONTEXT P-06): 1 when 22 Sep 2025 lies after the
  start of Q-4 and on or before the end of Q, i.e. when the YoY comparison straddles the change.
- An adjustment is considered only if the GSTN files show restated Sep/Oct 2025 bases. If they
  do, the options (use the restated base for both years; drop the straddling months; keep the
  flag only) are for the owner to choose. This draft chooses none of them.

## Affected comparison window

Rule: flag quarter Q when `Q-4 start < 2025-09-22 <= Q end`. Computed with the repository's own
calendar code:

```
uv run python -c "from datetime import date; from calledit_data.calendar.fiscal import FiscalQuarter as F; e=date(2025,9,22); print(' '.join(q.label for q in (F.parse('Q4FY25').shift(i) for i in range(10)) if q.shift(-4).start < e <= q.end))"
```

Output on 2026-12-11:

```
Q2FY26 Q3FY26 Q4FY26 Q1FY27 Q2FY27
```

Q3FY27, the live quarter, is not flagged: its Q-4 (Q3FY26) starts on 1 Oct 2025, after the change.

## Evidence still missing

- No GSTN workbook has been downloaded or parsed (`.planning/BLOCKERS.md` B-05, RUN-LOG D7).
- FEAT-03 needs the component definitions, the cess exclusion and any restated Sep/Oct 2025 bases
  to be inspected in the real files before this treatment can be frozen.

## How and when it would take effect

1. The owner reviews and edits this draft.
2. The owner freezes the text as a dated amendment and appends a new rules record under
   PREREGISTRATION.md section 12 (change policy), so its hash is public.
3. That must happen before the first model lock (about 15 Dec 2026 in the roadmap). Until then no
   model lock should be accepted, and this draft changes nothing.

## Open questions for the owner

- Accept flag-not-adjust for the GST features?
- Should the `gst_states` re-derivation (section 7, a separate known amendment) ship in the same
  rules record?
- If the files show restated bases, which of the options above?

## Not financial advice

Research and educational use only. Nothing here is a buy or sell call.
