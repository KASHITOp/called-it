# CALLED IT. — the paper's design system

The public site is a financial broadsheet that prints its revenue calls before the companies
do, then grades itself in public. It is an original paper: its own masthead, its own palette,
no borrowed nameplate, logo, typeface licence or layout signature from any real newspaper.

**One bold thing:** the rubber stamp. Every locked call carries a red-ink stamp with its ledger
seq and hash prefix, slightly rotated, like a notary's mark. Everything around it stays quiet:
hairline rules, columns, plain serif text. Grading reuses the same stamp (CALLED IT / MISSED),
so the visual promise and the verdict are the same object.

## Tokens

### Colour

| Token | Hex | Role |
|---|---|---|
| `--paper` | `#F2D3C2` | Page. A deeper, pinker salmon than any well-known pink paper. |
| `--paper-deep` | `#E9C1AC` | Boxes (corrections, scoreboard, rule box), table zebra. |
| `--ink` | `#1D1613` | Text, rules, masthead. Warm black (contrast 13.4:1 on paper). |
| `--ink-soft` | `#4D3B33` | Secondary text, datelines (7.4:1 on paper, 6.4:1 on paper-deep). |
| `--stamp` | `#9E1B16` | Stamp ink: lock seals, CALLED IT / MISSED, FAIL (6.0:1 on paper). |
| `--seal` | `#1F3260` | Proof ink: Bitcoin attestation badges, PASS (8.9:1 on paper). |

All text pairs meet WCAG AA (4.5:1); the contrast test in `tests/site/test_a11y.py` recomputes
them from these hex values and fails the build if one drops below 4.5.

### Type

No web fonts are downloaded (no runtime requests, no licences): system stacks only.

| Role | Stack | Use |
|---|---|---|
| Display | `"Bodoni 72", "Bodoni MT", Didot, "Didot LT STD", "Playfair Display", Georgia, serif` | Masthead, headlines. High-contrast modern face; Georgia on systems without one. |
| Text | `Charter, "Bitstream Charter", "Iowan Old Style", "Sitka Text", Cambria, Georgia, serif` | Body, decks, tables. |
| Figures | Text stack with `font-variant-numeric: lining-nums tabular-nums` | Every money and time figure, so columns align. |
| Hashes | `ui-monospace, "SF Mono", Consolas, "Liberation Mono", monospace` | Hashes and commands only; never for labels. |

Scale (modular, ratio 1.25 from a 17px body; line-height 1.55 for serif text):

| Step | Size | Use |
|---|---|---|
| `--t-masthead` | `clamp(3rem, 13vw, 7.5rem)` | The nameplate only. |
| `--t-lead` | `clamp(2rem, 6.5vw, 3.6rem)` | The lead headline (all caps, the paper's voice). |
| `--t-h2` | `1.95rem` | Section and column headlines (sentence case). |
| `--t-h3` | `1.25rem` | Sub-heads. |
| `--t-body` | `1.0625rem` | Body. |
| `--t-small` | `0.875rem` | Datelines, footnotes, provenance notes. |

Caps are used once per page, for the lead headline, because that is how this paper shouts.
Labels are sentence case. No tracked-out eyebrows.

### Space and rules

`--s1 .25rem`, `--s2 .5rem`, `--s3 1rem`, `--s4 1.5rem`, `--s5 2.5rem`. Rules: `1px` hairline in
`--ink`, `3px`/`1px` double rule under the masthead, `4px` rule above the footer. No border radius
anywhere except the circular seal. No shadows, no gradients.

## Layout grid

Mobile first: one column, 1rem gutters, measure capped at 68ch.

```
phone                         desktop (>= 60rem)
+-----------------------+     +-----------------------------------------------+
| ear  CALLED IT.  ear  |     | ear            CALLED IT.               ear   |
|=======================|     |===============================================|
| nav (wraps)           |     | nav                                           |
| LEAD HEADLINE  [stamp]|     | LEAD HEADLINE (cols 1-8)        | stamp/seal   |
| deck                  |     |---------------------------------+-------------|
|-----------------------|     | DMART  | TITAN  | ETERNAL       | scoreboard  |
| DMART column          |     | column | column | column        | rule box    |
| TITAN column          |     |        |        |               | corrections |
| ETERNAL column        |     +-----------------------------------------------+
| scoreboard / rule     |     | footer: not investment advice                 |
| corrections box       |
+-----------------------+
```

Desktop uses a 12-column CSS grid (`minmax(0,1fr)`), columns separated by vertical hairlines.
Text is left-aligned (ragged right) everywhere; justified text is avoided because system fonts
hyphenate unevenly on phones.

## Components

- **Masthead**: two ears (edition date, ledger head seq; both from the ledger with provenance),
  the nameplate "CALLED IT." in the display face, a one-line motto, a double rule.
- **Nav**: plain text links in one wrapping line; current page marked with `aria-current`.
- **Lead story**: caps headline from real ledger figures, a deck, and the stamp.
- **Stamp** (`.stamp`): red double-bordered box rotated -4deg (0deg with
  `prefers-reduced-motion`... it never moves; rotation is static), showing "LOCKED", seq and hash
  prefix. Variants: `.stamp--called` (CALLED IT), `.stamp--missed` (MISSED), `.stamp--pending`.
- **Seal** (`.seal`): circular blue badge for proof status: "Bitcoin block N" when the `.ots`
  file carries a Bitcoin attestation, "Proof pending" when it only has calendar attestations,
  "Covered by the proof of seq N" when a later proof covers the record through the chain.
- **Company column** (`.desk-card`): company, headline figure, a definition list of locked_at
  (UTC and IST), seq, hash, proof seal, reveal countdown, method, labels.
- **Scoreboard**: "PENDING" until a verified actual exists; then counts from the grading data.
- **Rule box**: the CALLED IT rule (|error| <= 3%) quoted from the preregistration.
- **Corrections & disclosures box**: bordered, headed "Corrections", items with dated sources.
- **Ledger entry** (`.entry`): one record per row; on phones a stacked card, on desktop a
  grid row. Shows kind, company, quarter, value, time, prev_hash -> hash, snapshot and proof links.
- **Verifier**: a button, a status line (`aria-live`), a per-record PASS/FAIL table and the CLI
  transcript, identical to `scripts/verify_ledger.py` output.
- **Timeline chart**: inline SVG (no library), one dot per lock, `role="img"` with a title and a
  text table fallback.
- **Footnotes / provenance**: every number is a `<span data-src data-ts>` with a `title`
  tooltip; a build test fails if any digit is rendered without one.

## Voice

Dry, confident, self-deprecating. Jokes never misstate a number and never claim accuracy we have
not earned: until grades exist the paper says it does not know whether it is right.

## Quality floor

Keyboard: skip link, visible `:focus-visible` outline in `--seal`. Landmarks: `header`, `nav`,
`main`, `footer`. Every SVG has `role="img"` and a `<title>`. Size budget: each page under
100 KB of HTML, CSS under 20 KB, JS under 25 KB, whole site under 1 MB (tested).
