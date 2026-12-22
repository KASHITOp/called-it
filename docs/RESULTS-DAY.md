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

# After all three have reported

The Q4 FY27 calls need Q3 FY27 in the verified history (`data/seed/quarterly_revenue.csv` and the
database). Without it the baseline records a gap instead of a call. That is a separate job, and so is
moving `LOCK_QUARTER` to `Q4FY27`. Neither is part of this guide.
