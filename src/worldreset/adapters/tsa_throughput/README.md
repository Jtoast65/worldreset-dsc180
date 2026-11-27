# TSA checkpoint throughput (`tsa-throughput`)

TSA's daily count of travelers screened at its checkpoints, read from Wayback copies of TSA's
passenger-volume page and of its year pages. One Record is one checkpoint day in one printed
value. Archetype `numeric_releases`. Versions replace, named by `since`.

## Records

- `payload_kind` is `row`. The payload holds `date` (the America/New_York day, `YYYY-MM-DD`), `travelers`, `first_captured` and `since`.
- `logical_key` is the date. `vintage_key`, `native_order` and `since` are the time of the Wayback capture the value comes from (`2026-01-02T17:04:16Z`). `record_id` is `tsa-throughput:<date>:<since>`.
- For each day, the copies are read in capture order: the first copy that prints the day gives its first Record (`first_captured` true), and each later copy that prints a different value gives a new one. A copy that prints the same value adds nothing; a copy that does not print the day changes nothing. There are no tombstones: every row we saw leave the page left because the page shows a window of days, and TSA deletes no day.
- `first_captured` marks the earliest captured value, not TSA's first print: a day can be revised before any capture, and this Source cannot see that.
- `SPEC` declares `form: "table"`, `versions: "replace"` and `version_fields: ["since"]`: a search shows each day's latest value visible at the As-of time, and `until` an earlier one.
- Which day a cell counts. The table has a Date column and one or more count columns. A count in the column of year Y on the row dated D is the count of day D − 364 × (D.year − Y), the same weekday in year Y. The 2020 table names no years: its first column is D itself and its second ("1 Year Ago - Same Weekday") is year D.year − 1; `Numbers` (2025 on, and every year page) is D itself. (The first copy of the 2020 table, 2020-03-21, prints 2,439,912 in row 3/19/2020's second column; from 2020-04-02 on the same cell reads 2,513,231, today's `/2019` value for 2019-03-21: a revision of the same day.) From 2021 to 2023 the page is a rolling year: rows dated in the previous year leave the current-year cell blank, and their other cells are still the days of their column's year. Copy `20210115143158`, row `6/29/2020 | (blank) | 625,235 | 2,455,536`: 625,235 is 2020-06-29 and 2,455,536 is 2019-07-01. Checked against TSA's own prints over 29 copies of every layout, 2020-03 to 2026-09: of the 952 cells of previous-year rows whose target day TSA also printed in its own row, 951 equal that print; the one that does not is 2020-03-01, printed 2,280,522 by the 2020 table and 2,353,150 by every later table and by today's `/2020` page (a revision). The days only prior-year columns print (2019-01-04 to 2019-03-02, January 2020) carry the same value in every table from 2021 to 2024, although each table reaches them from rows of another year (D − 728, D − 1092, D − 1456); `/2019` and `/2020`, first captured in January 2024, print other values for them, which open then as revisions.
- A cell whose day falls outside its column's year is dropped. Only cells of rows dated Dec 29–31 do that, and there TSA's alignment is not stable: row 12/31/2021's "2020" cell is 2021-01-01's count (805,990) in the 2022 table but 2020-01-03's (2,311,732) in the 2021 table of 2022-01-01. Every such day is printed in another cell or on a year page.
- `SPEC.shape` is `values`; the public URL is the capture URL (`provenance.url`).

## Available-at

A value opens at the Wayback capture that first prints it for that day: the capture time of the copy the Archive served (`copy_time` of the copy's URL), never the time asked for and never the time we downloaded it. Precision `exact`, basis `exact_payload_capture`, reference the copy URL. There is no weekday estimate and no end-of-day gate.

Evidence (checked 2026-10-29 and 2026-11-13 on the copies named):

- The update time varies: capture `20241202140806` (09:08 ET) does not yet list 12/1/2024, and `20241202160832` (11:08 ET) lists it as 3,087,393; `20241224055122` shows it revised to 3,088,836.
- Over Christmas 2025 TSA did not update: the captures of 2025-12-24, 12-25 and 12-28 04:02 UTC still end at 12/22 (2,794,244), and the next capture of the page, 2026-01-05 21:15 UTC, holds only 1/1–1/4/2026. The days 12/23–12/31/2025 first appear on `/2025`, captured 2026-01-02 17:04:16 UTC (12/23: 2,822,653), which also prints 12/22 as 2,795,090. A weekday estimate would have opened 12/23 on 12/24.
- Nothing is in this Source before 2019: the tables start with a 2019 column.

Never the gate: the printed day; a guess that a weekday was published the next morning; the time WorldReset downloaded a copy; the origin's `Last-Modified`; a page read live today.

## Selection and Raw captures

- The selection names `captures`, a list of capture windows `[first, last]` (UTC days, both included), and `days`, a list of day ranges `[first, last]` from 2019-01-01 on. The full backfill: `{"captures": [["2020-03-21", "2026-09-14"]], "days": [["2019-01-01", "2026-08-31"]]}` (two weeks of captures past the last day, for a holiday delay).
- `acquire` saves, for each capture window, the Archive's listing (CDX) of each URL as a Raw capture (`wayback/cdx-<page>-<first>-<last>.json`, in `listings`) and captures the first copy of each run of equal content with `capture_copy` (`wayback/<served>/<page>.html` with its headers, in `copies`), checking the digest and that the page ends with `</html>`. A capture the Archive will not serve whole is listed in `unserved`. All requests go through `worldreset.adapters.wayback`, which paces them.
- URLs: `https://www.tsa.gov/coronavirus/passenger-throughput` (2020-03-21 to 2022-12-22 13:52 UTC; it redirects from 2022-12-22 16:17), `https://www.tsa.gov/travel/passenger-volumes` (from 2022-12-22), and the year pages `https://www.tsa.gov/travel/passenger-volumes/<year>` for each year of `days` that ends before the window does (a year page is first captured after its year: `/2019`–`/2023` in January 2024, `/2024` on 2025-01-06, `/2025` on 2026-01-02, no `/2026` by 2026-09-14).
- Layouts seen, all read by the one rule above: 2020, `Date | Total Traveler Throughput | Total Traveler Throughput (1 Year Ago - Same Weekday)` (200 rows from 2020-09, a window from then on); 2021, `Date | 2021 Traveler Throughput | 2020 … | 2019 …`; 2022, `Date | 2022 | 2021 | 2020 | 2019`; 2023, five year columns (still up on 2024-01-01 22:48 UTC); 2024, `Date | 2024 | 2023`; 2025 on and every year page, `Date | Numbers`. The Manifest's `extras.layouts` counts the headers read. A header or cell outside this is a Gap, not a guess.
- `SAMPLE` holds three capture windows: 2020-03-21 (the first table, three copies), 2021-01-15 (the rolling 2021 table) and 2025-12-28..2026-01-05 (the 2025 year end, with `/2025` and a `/2019` copy of 2025-12-30), and the days the examples above name.
- Size of the full backfill (listings of 2026-11-13): 7,457 and 2,097 captures of the two URLs and 22–101 of each year page; 2,896 + 1,164 + 375 runs of equal content to capture, at most 1.4 GB (many copies come gzip-encoded), about six hours at the shared module's pace, more with refusals.

## License and use

- `license_tag` is `tsa:public-passenger-volumes:attribute-tsa` on every Record.
- TSA publishes the counts at the URLs above. They are a work of the U.S. Government (17 U.S.C. §105), not under copyright; attribute TSA when the numbers are shown.
- Internal use: all seven uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) (public domain).
- Obligations: keep each version's capture URL and `since`; do not call the earliest capture the first print; do not fill 2017–2018 or a day no copy has shown.

## Gaps and limits

- `never_captured:<day>`: a day of `days` that no copy of the selection prints. With the year pages no day of the full window is missing: a run on 2026-11-13 over 82 of its captures (the first of every other month, both year ends of 2024 and 2025, the first and last copy of each year page) gave 5,098 Records covering all 2,800 days from 2019-01-01 to 2026-08-31 and no Gap; 2019-01-01..03 open with `/2019` (2024-01-03 18:08:04 UTC), 2020-01-01..02 with `/2020` (2024-01-06 02:48:53), 2024-12-31 with `/2024` (2025-01-06 21:53:59). In the sample, 2020-01-01 and 2020-01-02, whose only cells on the 2021 table are dropped Dec 30–31 cells (`/2020` was first captured 2024-01-06).
- `unknown_layout:<detail>`: a copy whose table cannot be read cell by cell: no single table headed Date, a header outside the layouts above, a row whose cells do not match the header, a cell that is neither blank nor a count, a count under a later year than its row, or two counts for one day. The copy gives no Record; the other copies still count.
- `capture_missing`: a listing or copy the selection names is not in the raw root. `copy_not_served`: the Archive would not serve a listed capture whole.
- A blank cell is no count and no Gap: it is how the rolling tables leave the current year empty.
- The first value of a day is as early as the selection's captures: a sparser selection opens days later, never earlier.
