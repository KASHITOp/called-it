# Results day

What to do when DMart, Eternal or Titan reports Q3 FY27. Allow 20 minutes per company. There is no
rush: the grade depends on the filing date you record, not on when you record it.

Run every command in PowerShell from `C:\called-it`. Research and education only: nothing here is a
buy or sell call.

## 1. Once, before the first result: merge `grading-ready`

**When: on or after 7 January 2027 (IST).** Eternal's locks can still be made until
7 Jan 00:00 IST (6 Jan 18:30 UTC). The branch does not touch the lock code, but there is no reason
to change `main` while a lock is still due. 3 January is too early for that reason. If a company
reports sooner, download the PDF and wait.

1. Check that Eternal's last lock is in. You want a line with a January `locked_at`:

   ```powershell
   git switch main
   ```
   ```powershell
   git pull --ff-only
   ```
   ```powershell
   uv run nowcast official --quarter Q3FY27
   ```

2. Bring the branch up to date with the new locks, and push it so the checks run again:

   ```powershell
   git -C .claude/worktrees/grading-ready fetch origin
   ```
   ```powershell
   git -C .claude/worktrees/grading-ready merge origin/main
   ```
   ```powershell
   git -C .claude/worktrees/grading-ready push
   ```

   If that folder no longer exists, make it again first with
   `git worktree add .claude/worktrees/grading-ready grading-ready`.
   No conflict is expected: the branch does not change `ledger/`. If git reports one, stop and run
   `git -C .claude/worktrees/grading-ready merge --abort`.

3. When all four checks are green on the pull request, merge it:

   ```powershell
   gh pr ready grading-ready
   ```
   ```powershell
   gh pr merge grading-ready --merge
   ```
   ```powershell
   git pull --ff-only
   ```

4. Look at the site a few minutes later. It should look the same as before, with "Awaiting results"
   on the grading page.

Pull request 2 (`phase-3`) is separate. Leave it alone.

## 2. Find the filing

| Company | Likely date (a guess from last year, not announced) | Where |
|---|---|---|
| DMart | around 9 January | NSE symbol `DMART`, BSE code `540376`, or dmartindia.com under investor relations |
| Eternal | around 20 January | NSE symbol `ETERNAL`, BSE code `543320`, or eternal.com under investor relations |
| Titan | early February | NSE symbol `TITAN`, BSE code `500114`, or titancompany.in under investors |

On NSE or BSE open the company's page, then "Announcements" (or "Corporate announcements"), and look
for **"Outcome of Board Meeting"** or **"Financial Results"**. Do this in your browser. Do not
script it: both sites block automated access and we respect that.

Write down two things from the announcement:
- the **date**, and the **exchange time** if one is shown ("Exchange Disseminated Time");
- the **link to the PDF**. The company's own copy is best because the link lasts longer.

Save the PDF, for example to `C:\Users\karta\Downloads`.

**Not the results.** DMart and Titan each publish a short "quarterly update" in the first week of
January. DMart's is standalone, Titan's gives growth only. Never enter either one.

## 3. Read the number

You always want the **Consolidated** statement of profit and loss, and the column headed
**"Quarter ended 31 December 2026"** (or "3 months ended"). Not standalone, not nine months.

| Company | Line to read | Last seen on | Printed in |
|---|---|---|---|
| DMart | "Revenue from operations" | PDF page 9 in Q2 FY27 | INR crore, 2 decimals |
| Eternal | row I, "Revenue from operations", in Annexure D of the shareholder letter | near the end | INR crore, whole numbers, in recent letters. Check the heading: if it says INR million, use `million` |
| Titan | **two** lines: "Sale of products/services" and "Other operating revenues" | PDF page 10 in Q2 FY27, page 14 in Q3 FY26 | INR crore, whole numbers |

- Never use "Total income", "Other income" or Eternal's "Adjusted Revenue".
- Titan prints no subtotal. Give both lines and the script adds them. Do not take out bullion.
- Page means the page number your PDF viewer shows, not the one printed on the paper.

## 4. Make the row

Change the path, link, page, date and amounts. DMart:

```powershell
uv run python scripts/grade_actuals.py row --ticker DMART --quarter Q3FY27 --pdf "C:\Users\karta\Downloads\dmart-q3fy27.pdf" --url "https://PASTE-THE-PDF-LINK" --page 9 --unit crore --filed 2027-01-09 --line "Revenue from operations=00000.00" --write
```

Eternal:

```powershell
uv run python scripts/grade_actuals.py row --ticker ETERNAL --quarter Q3FY27 --pdf "C:\Users\karta\Downloads\eternal-q3fy27.pdf" --url "https://PASTE-THE-PDF-LINK" --page 30 --unit crore --filed 2027-01-20 --line "Revenue from operations=00000" --write
```

Titan, with both lines:

```powershell
uv run python scripts/grade_actuals.py row --ticker TITAN --quarter Q3FY27 --pdf "C:\Users\karta\Downloads\titan-q3fy27.pdf" --url "https://PASTE-THE-PDF-LINK" --page 14 --unit crore --filed 2027-02-04 --line "Sale of products/services=00000" --line "Other operating revenues=000" --write
```

- `--filed` takes the date, or the exact time when the exchange shows one:
  `2027-01-09T19:42:00+05:30`.
- The script takes the SHA-256 of the PDF, converts to crore and adds the row to
  `data/actuals/actuals.csv` with `verified` = `N`. An `N` row is never graded.

## 5. Check it against three PDFs

Do this from the PDFs, not from what you typed.

1. **The new filing.** Close it, open it again, and read the number afresh. Consolidated? Quarter
   column, not nine months? The unit in the table heading?
2. **Last year's filing (Q3 FY26).** The new filing also prints a "31 December 2025" column. The same
   line there must match last year's filing.
3. **Last quarter's filing (Q2 FY27).** The new filing's "30 September 2026" column must match it.

The script prints both earlier figures from our own checked history:

| | Q3 FY26 | Q2 FY27 |
|---|---|---|
| DMart | 18,100.88 | 19,644.01 |
| Eternal | 16,315.00 | 24,138.00 |
| Titan (two lines added) | 25,416.00 | 20,614.00 |

If both match, you have the right table, line, column and unit. If one does not, look for a note about
"regrouped" or "restated" figures before you go on.

Links to the older PDFs are in `data/seed/quarterly_revenue.csv`, column `source_url`.

Then open `data/actuals/actuals.csv` in a text editor (Notepad, not Excel: Excel rewrites dates and
long numbers). At the end of the new row change `N,` to `Y,` and add your name. Save.

## 6. See the grade, then publish

```powershell
uv run python scripts/grade_actuals.py check
```

It prints CALLED IT or MISSED, the error, and which lock was graded. "REFUSED" means nothing will be
published until the named problem is fixed. Then look at the real page:

```powershell
uv run python site/build.py --out _site
```
```powershell
Start-Process _site\grading.html
```

Happy with it? Publish:

```powershell
git pull --ff-only
```
```powershell
git add data/actuals/actuals.csv
```
```powershell
git commit -m "actuals: DMART Q3FY27 first-reported revenue"
```
```powershell
git push
```

The site rebuilds by itself in about five minutes. **A miss is published exactly like a hit. Do not
wait, soften it or add an explanation to the row.**

## 7. What the paper will show

- **Front page:** the newest result leads: "WE SAID ₹… CRORE. THEY SAID ₹…. CALLED IT." (or
  "MISSED."), with the stamp beside it. That company's card gets its stamp, the reported number and
  the error. The scoreboard counts up.
- **Grading page:** the call, the reported number, the error to two decimals and its direction (over
  or under), a link to the filing, the lines as printed, and every earlier lock with its own error.
- **Other companies** keep saying "Awaiting results".
- "Inside interval" and "Beat baseline" say N/A, because every call so far is the baseline.

The call graded is the last valid lock. It will probably be the weekly lock of 29 December (DMart,
Titan) or 5 January (Eternal), not the one labelled "final". That is the rule, not a mistake.

## 8. If a company changes the number later

Do not touch the first row. Add a row to `data/actuals/restatements.csv` with the same columns, the
new figure and the later date. The paper prints it under the grade. The grade never changes.

---

# What could go wrong on results day

| What you see | Why | What to do |
|---|---|---|
| `REFUSED … available_at is not after the official lock` | Nearly always a wrong date, often the wrong year | Correct `available_at`. If the number really was public before our lock, see "Early result" below |
| `REFUSED … printed lines come to …` | Wrong unit, or a typing slip | Read the unit in the table heading. Million divides by 10 |
| `REFUSED … Titan needs exactly two lines` | One of the two is missing | Make the row again with both `--line` parts |
| `REFUSED … must be Y or N`, or a column count error | The file was edited in Excel or a comma is unquoted | `git restore data/actuals/actuals.csv` and make the row again. This drops your unsaved row, so keep the PDF |
| `CHECK THE PAGE: over 25% apart` | Often standalone, nine months or million | Repeat section 5. If the number is right, publish it: a big miss is still a miss |
| `FLAG revealed_before_earliest_plausible_reveal` | The company reported sooner than we planned for | Check the date. If it is right, publish; the paper says so |
| `is not a PDF file` | The site returned an error page instead | Open the link in the browser and save it from there |
| Comparison columns do not match | Wrong table, or the company regrouped old figures | Look for the note in the filing. Use the new quarter's figure as printed |
| Paper still says "Awaiting results" | The row is `N`, or the site is still building | Run `check`, then `gh run list --workflow site.yml --limit 3` |
| Site run is red, paper unchanged | A refused row, or Chrome failed to start on GitHub's machine | `gh run view RUN-ID --log-failed`. For "Chrome did not start", re-run the job from the Actions page. That is safe for the site only, **never for a lock run** |
| `git push` is rejected | A bot pushed first | `git pull --rebase`, then `git push`. Never force-push |
| You published a wrong number | It happens | Fix the row in a new commit, and say so on the corrections page. Never rewrite history |
| Exchange and company PDFs differ | Two copies of one filing, so two hashes | Fine. Use the link and the hash of the same copy |
| "No official call" on the page | We had no valid lock before the reveal | It is a published miss. Leave it |

**Early result.** If the number was public before one of our locks, add one line to
`data/actuals/reveals.csv` (company, quarter, date or time, what it was, link, `Y`, your name). Locks made
at or after that moment become VOID: greyed out, still visible, not counted. The one before them becomes
the official call. Do this only with a source link, and never to get rid of a bad call.

**Nothing in this guide writes to the ledger.** If a step ever asks you to edit `ledger/`,
`PREREGISTRATION.md` or `config/universe.toml`, stop.

# Rolling to Q4 FY27

Do this once, after **all three** companies have reported Q3 FY27 and been graded. Allow 30 minutes.

**The short version:** add three rows to the seed, wait until they are on `main` and public, then
change two repository variables together. In any other order the ledger gets permanent gaps.

## Why the order matters

A Q4 FY27 call needs the eight quarters Q4 FY25 to Q3 FY27. The seed stops at Q2 FY27. Recording a
result in `data/actuals/actuals.csv` grades the paper but does **not** feed the baseline: that reads
only `data/seed/quarterly_revenue.csv`. Tried on a scratch copy with made-up numbers:

| When the weekly lock ran as Q4 FY27 | What the ledger got |
|---|---|
| No Q3 rows in the seed | 3 gaps, red run |
| DMart and Eternal rows, Titan not yet | 2 calls, 1 Titan gap, red run |
| All three rows, but on the day Titan filed | 2 calls, 1 Titan gap: a date-only filing counts from 23:59:59 IST |
| All three rows, a later day | **3 calls, green** |
| `LOCK_QUARTER` still Q3FY27 | nothing added, green. Waiting is safe |

A gap can never be removed. It is not fatal: a later valid lock still becomes the official call.

## What PREREGISTRATION.md allows

- **Adding Q3 FY27 is expected.** Section 5 defines the window for any target quarter as Q-8 to Q-1,
  and every one of the eight must be present, public and verified. Nothing may be estimated.
- **The number** is the first-reported consolidated revenue from operations (section 3). Titan is its
  two lines added, bullion included. It must equal the figure you graded.
- **Never edit or delete an existing row.** Section 12 says a change to preregistered data needs a new
  rules record.
- **If a company restated an older quarter**, add a second row for that quarter with
  `vintage` = `restated` and the new filing's date. Section 5 says the baseline uses the latest version
  known at the lock. The Q3 grade never changes.
- **No new rules record is needed for new rows.** The rules record hashes only PREREGISTRATION.md and
  `config/universe.toml`. Edit neither: the next lock would refuse to run.
- Section 1 names Q3 FY27 as the Phase 1 scope, and no section names Q4. Our reading is that the
  section 5 rules cover it. If you want Q4 stated in writing, that is a dated amendment with a new
  rules record: a separate job, to finish before the first Q4 lock.
- **Eternal** still uses the single pair, now Q3 FY27 over Q3 FY26, still `least_straddling` and low
  confidence, because Q3 FY26 is inside the break. This happens by itself.

## Step 1. Add the three rows

Open `data/seed/quarterly_revenue.csv` in Notepad, not Excel. Paste one line per company at the end
and change every capital-letter placeholder, the amount, the page and the dates. Start with `N`.

```text
DMART,INE192R01011,Q3FY27,2026-12-31,consolidated,Revenue from operations,crore,00000.00,2027-01-09,rule:date_eod_ist,2027-01-02,rule:date_eod_ist,https://UPDATE-PDF,https://RESULTS-PDF,p9,first_reported,N,"Consolidated, quarter column, as printed."
ETERNAL,INE758T01015,Q3FY27,2026-12-31,consolidated,Revenue from operations,crore,00000.00,2027-01-20,rule:date_eod_ist,,,,https://RESULTS-PDF,p30,first_reported,N,"Annexure D, row I, quarter column, as printed."
TITAN,INE280A01028,Q3FY27,2026-12-31,consolidated,Revenue from operations,crore,00000.00,2027-02-04,rule:date_eod_ist,2027-01-05,rule:date_eod_ist,https://UPDATE-PDF,https://RESULTS-PDF,p14,first_reported,N,"Sale of products/services A + Other operating revenues B, as printed."
```

- `revenue_cr`: crore, exactly two decimals, no commas. **The same number as in `actuals.csv`.**
- DMart and Titan must also have the date and link of their early-January **quarterly update**. The
  file is refused without the date. Eternal leaves those three columns empty.
- If you have the exact exchange time, write `2027-01-09T19:42+05:30` with the basis
  `exchange_timestamp`. No seconds here, unlike `actuals.csv`.
- Links: `https://`, no spaces, no `#`. Replace a space with `%20`.

Check each row against the PDFs again (section 5 of this guide), then change `N` to `Y`. One `N` row
makes the whole load fail, so no company would be locked that week.

## Step 2. Test it on your own computer

This uses a throwaway database and touches nothing live.

```powershell
$env:CALLEDIT_ENV = "dev"; $env:DATABASE_URL = "sqlite:///build/q4-check.db"
```
```powershell
New-Item -ItemType Directory -Force build | Out-Null
```
```powershell
uv run alembic upgrade head
```
```powershell
uv run nowcast seed load --require-verified
```
```powershell
uv run nowcast baseline --quarter Q4FY27
```

You want `27 rows seen` (more if you added restated rows), then a point for all three companies and no
`REFUSED`. `REFUSED missing_seed_quarter: Q3FY27` on filing day means "try again tomorrow". Then:

```powershell
Remove-Item Env:CALLEDIT_ENV, Env:DATABASE_URL
```

## Step 3. Publish the rows

**Known problem, fix first:** some tests load the real seed with the clock frozen in 2026, so January
dates look like the future to them. Two cases in `tests/data/test_seed_loader.py` and all of
`tests/ledger/test_weekly_rehearsal.py` will turn CI red when these rows arrive. Locks and the site do
not wait for CI, but do not get used to a red CI: have those tests fixed before this step.

```powershell
git pull --ff-only
```
```powershell
git add data/seed/quarterly_revenue.csv
```
```powershell
git commit -m "seed: Q3FY27 first-reported revenue for all three companies"
```
```powershell
git push
```

The next lock run loads the rows into the live database by itself. Do not load them by hand, and do not
push on a Tuesday until that day's lock run has finished.

## Step 4. Move the two variables together

**Never before 6 January 18:30 UTC (7 January 00:00 IST).** Eternal can still be locked for Q3 until
then, and its final locks read this variable: too early, and they become Q4 locks.

**In practice: after step 3, the day after the last company filed or later, and before the next Tuesday
06:00 UTC.** Titan reported on 10 February last year and 4 February the year before. If it files on or
before Monday 8 February, the first Q4 lock is Tuesday 9 February. Otherwise use 16 February.

```powershell
gh variable set WEEKLY_LOCKS_FROM --body 2027-02-09
```
```powershell
gh variable set LOCK_QUARTER --body Q4FY27
```

`WEEKLY_LOCKS_FROM` is the Tuesday of the first Q4 lock. If you move only `LOCK_QUARTER`, the watchdog
looks for Q4 locks on every Tuesday since 15 December and raises 24 false `weekly_missing` alerts.
Leave `LOCKS_ENABLED` alone.

## Step 5. Check the first Q4 lock

On that Tuesday (the run can start many hours late):

```powershell
gh run list --workflow lock.yml --event schedule --limit 1
```
```powershell
git pull --ff-only
```
```powershell
uv run nowcast official --quarter Q4FY27
```

You want a green run and three new `Q4FY27` predictions. The front page then shows the Q4 calls. The
Q3 grades stay on the grading page. A red run with a gap means a row is missing: fix the row and let
the next Tuesday lock it. Do not re-run the job: every run appends new records.

## Before the end of March: final locks for Q4

`final-lock-a.yml` and `final-lock-b.yml` name December and January dates, so **they will not fire for
Q4**. The Tuesday locks still cover everyone:

| Company | Last moment to lock Q4 | Last Tuesday lock | Spare time |
|---|---|---|---|
| DMart | 31 March 18:30 UTC | 30 March 06:00 UTC | 36h 30m |
| Titan | 1 April 18:30 UTC | 30 March 06:00 UTC | 60h 30m |
| Eternal | 6 April 18:30 UTC | 6 April 06:00 UTC | **12h 30m**; if that run is later than this, the 30 March lock counts |

Without new dates the watchdog also raises `final_missing` from 27 March. Adding them is a workflow
change, so it needs your go-ahead.

## Checklist

- [ ] All three Q3 FY27 results graded and published
- [ ] It is after 6 January 18:30 UTC, and Eternal's last Q3 lock is on `main`
- [ ] Three seed rows added; no old row changed; restated quarters added as new rows
- [ ] Each amount equals `actuals.csv`; DMart and Titan have their update date and link
- [ ] Each row checked against its PDF and set to `Y`
- [ ] Local preview shows three Q4 points and no `REFUSED`
- [ ] The frozen-clock tests are fixed; seed pushed to `main`; CI and site green
- [ ] At least one day has passed since the last filing date
- [ ] `WEEKLY_LOCKS_FROM` and `LOCK_QUARTER` changed together, before Tuesday 06:00 UTC
- [ ] First Q4 lock green: three predictions, no gap
- [ ] PREREGISTRATION.md, `config/universe.toml` and `ledger/` never edited by hand
- [ ] Before late March: decide on final-lock dates for Q4
