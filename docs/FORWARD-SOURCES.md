# Forward sources

Research and educational use only. Nothing here is a buy or sell recommendation.

This note records, for every forward-only source that `nowcast collect --forward` reads, what is
requested, what the source's robots file and terms say, when a value counts as available, and what
happens when a day fails. It was written for Phase 2 (DATA-04 to DATA-07) and checked against the
live sources on 2026-11-27 and 2026-11-29. Phase 3 extends it into the full `data/SOURCES.md`
(DATA-09). The collector settings live in `config/sources.toml`, which is not hashed into the rules
record (editing it never stops an unattended lock); this file is documentation and is not hashed
either.

## What every source has in common

- **Availability basis.** Every forward row is `forward_collected` with availability basis
  `collector_fetch_time`. `available_at` is the real receipt time: the collector's clock is read
  immediately after the response body was fully read, never before and never taken from a header.
  `period_date` is the Indian Standard Time (IST) calendar date of that instant. The vintage is
  always `first_reported`. The store refuses a row whose receipt time is in the future or more than
  thirty minutes before its insert.
- **Fallback: none.** A failed day is a `failed` row in the run log (`nowcast runs`) with a fixed
  error code and zero observations. Nothing is carried forward from an earlier day, nothing is
  interpolated and nothing is synthesised. A source that is not collected by design or by its own
  rules is recorded `unavailable` (healthy to the watchdog), with the reason as the code.
- **Politeness.** Every request goes through one door: https only, only the hosts of the three
  fetched endpoints below, no redirects followed, a descriptive User-Agent that states research use
  and gives the repository URL, a 20 second timeout, a byte cap, and a retry (up to three, with
  backoff) only for timeouts, transport errors and 5xx answers. A 4xx answer, a block or a captcha
  page is requested exactly once and recorded; the project does not fight blocks. Before the first
  content request to a host in a run, that host's `robots.txt` is read and honoured (the protego
  matcher, which understands wildcards). An unreadable robots file fails closed: the source is
  `unavailable` and no content request is made to that host.
- **Missed days cannot be backfilled.** These signals exist only as the world looks on the day they
  are fetched. A day the collector does not run is lost for good.
- **There is no outside witness yet.** Forward rows live only in the Supabase store. Nothing outside
  that database attests to them until a lock's feature snapshot pins them (Phase 3), and no model
  reads them in Phase 2. The run log is append-only and the store refuses edits by trigger, but
  that is the operator's own database: until a lock pins a snapshot, these series have no outside
  witness and should be read as the project's own claim.

## Apple: India top-free chart and rating counts

| Item | Reading |
|---|---|
| Chart endpoint | `https://rss.marketingtools.apple.com/api/v2/in/apps/top-free/100/apps.json` (Apple's own marketing feed, JSON, no key). Limit 100 only: limits 50 and 200 answered 504 on 2026-11-27. |
| Lookup endpoint | `https://itunes.apple.com/lookup?id=<ids>&country=in`: one batched request per day for all six app ids (fewer than one request per app). |
| Robots, chart host | The file is a comment and no rule at all (checked 2026-11-29): everything is allowed. |
| Robots, lookup host | `User-agent: *` has `Disallow: /*/lookup?` (any path with a country segment before `lookup`). The documented form `/lookup?id=...` does not match that rule, and `/in/lookup?...` does. The collector uses exactly the documented form once per day and never the country-prefixed one. This is a reading of the wording, not a permission Apple stated; if Apple changes the file the gate refuses and the source turns `unavailable`. |
| Terms | The chart is Apple's official marketing feed. No terms review beyond the robots files was done for one ordinary request a day, so this is a judgement about volume and path, not a licence. The project names itself and states research use in the User-Agent. |
| Series | `apple.top_free_in.charted.<id>` (1 or 0, for every app every day), `apple.top_free_in.rank.<id>` (only when charted; not being in the top 100 is recorded as `charted` 0, never as a rank number), `apple.rating_count.in.<id>` (the iTunes `userRatingCount`). |
| Availability | `collector_fetch_time`, real receipt time, IST date as `period_date`. |
| Fallback | None. A failed chart request and a failed lookup are independent run rows (`apple_rss`, `apple_lookup`). |

## Play: app details only

| Item | Reading |
|---|---|
| Endpoint | `https://play.google.com/store/apps/details?id=<package>&hl=en&gl=in`: the public app-details page, one request per package per day, with a gap of 3 seconds between requests. |
| Packages | DMART: `in.dmart`. ETERNAL: `com.application.zomato` (Zomato), `com.grofers.customerapp` (Blinkit), `com.application.zomato.district` (District). TITAN: `com.titancompany.tanishqapp` (Tanishq), `com.caratlane.android` (CaratLane). All six answered with data on a live Play page on 2026-11-27; the guessed ids that answered NotFound are not used. The ids live in `config/sources.toml`, not in `config/universe.toml` (that file is hashed and `play_package_ids` there stays empty). |
| Robots | `play.google.com/robots.txt` disallows `/store/apps/datasafety*`, `/store/search`, `/store/xhr`, `/apps` and `/store/getreviews`, among others. `/store/apps/details` is not disallowed (checked 2026-11-27). The collector asks the robots gate about the exact details URL before the first request and requests nothing else. |
| Terms | Google's terms were not reviewed line by line for this project; the page is public and the only request is one ordinary page view per package per day. This is a judgement about volume and path, not a licence. If the gate or a 403 says no, the source records that and stops; there is no workaround. |
| What is NOT done | No chart or rank scraping, no search, no review pages, no data-safety pages, no private endpoints. Play has no official web chart endpoint, so the rank signal comes from Apple only. |
| Parser | The fetch is done by the project's own HTTP door (descriptive User-Agent, timeout, retry, robots gate, 8 MB cap, certificate verification on). The `google-play-scraper` library is used only as a parser on the page bytes (`parse_dom`) and only `collectors/play.py` imports it. The library switches off certificate verification process-wide when imported, so the setting is restored immediately after the import; a test proves it. The library is stale (last release June 2024) and reads undocumented structures in the page. |
| Validation | A score must be a finite number from 0 to 5 and a rating count a non-negative integer, both present; anything else, or any parser error, is `parse_error` with zero rows, so page drift shows up in `nowcast runs` the same day instead of as a quietly wrong number. |
| Series | `play.rating_count.<package>` and `play.score.<package>`. |
| Availability | `collector_fetch_time`, real receipt time, IST date as `period_date`. |
| Fallback | None. One run row per package (`play_details`). |

## Careers: three decisions, no collection

DATA-07 asks for daily open-role counts from each company's own careers page where robots and terms
allow it, and otherwise `unavailable`. All three companies are `unavailable`. The collector makes no
request of any kind for careers, not even for `robots.txt`; each day it writes one run row per
company (source `careers`, status `unavailable`, the reason code as the error, zero rows). There is
no open-role parser in the code, active or dormant, and no series name for open roles. Enabling a
company later is a new decision and a new plan. Naukri, LinkedIn and JobSpy are not used.

| Company | Careers page | Reason code | Decision (2026-11-27) |
|---|---|---|---|
| DMART | `https://www.dmartindia.com/careers` | `no_public_feed` | The page is a small JavaScript shell with no roles in its HTML and no machine-readable feed was found in its scripts. Its robots file allows everything, but there is nothing to read without rendering the page in a browser, which this project does not do. |
| ETERNAL | `https://www.eternal.com/careers/` | `terms_prohibit` | The page is static with no role data. The terms of service (`https://www.eternal.com/policies/terms-of-service`, section VII 2(d)) prohibit accessing the services by automated means. |
| TITAN | `https://careers.titan.in/in/en/search-results` | `terms_unverified` | The site shows an open-role count and its robots file allows the page, but no terms were found for that site, and the corporate-site terms forbid robots. Whether a count was collectable was a judgement call; the user decided on 2026-11-27 to treat it as unavailable. |

## Known limits

- The forward series are short: they start on the first day the collector ran and grow one day at a
  time. They cannot support a model until months of history exist.
- GitHub-hosted runner addresses may be treated differently from the developer machine on which the
  sources were probed. The first scheduled runs show which sources answer; a refusal is recorded
  as a failed or unavailable row, never hidden.
- Source formats are not contracts. A format change turns the affected source into `parse_error`
  rows; the other sources are not affected.
