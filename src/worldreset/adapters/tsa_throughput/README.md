# TSA checkpoint throughput (`tsa-throughput`)

TSA's daily traveler count, read from Wayback copies of both public pages. One Record is one checkpoint day in one version. Archetype `numeric_releases`. Versions replace, named by `since`.

## Records

- `payload_kind` is `row`. The payload holds `date` (the America/New_York day, `YYYY-MM-DD`), `travelers`, `first_captured` and `since`.
- `logical_key` is the date. `vintage_key` and `native_order` are the Wayback capture time. `record_id` is `tsa-throughput:<date>:<vintage_key>`.
- `first_captured` is true on the earliest captured value of that day and false on a later value. The catalog says earliest captured, not first print: a day can be revised before any capture, and this Source cannot see that.
- `SPEC` declares `form: "table"`, `versions: "replace"` and `version_fields: ["since"]`. A search shows the day as of the latest visible snapshot. `until` shows an earlier one.
- A column k places to the right of Date is the printed day minus 364 times k, the same weekday k years earlier. That cell is stored under its own date. It is not a second copy of that whole year, so it does not delete other days.
- The printed day's column is that year's table. `changes` runs once per year. A later page of another year does not delete the previous year. A day that leaves a later snapshot of the same year is a tombstone.
- `SPEC.shape` is `values`. The public URL is the capture URL.

## Available-at

A version opens at the Wayback capture that first holds that value. Precision `exact`, basis `exact_payload_capture`. There is no weekday fallback and no end-of-day gate. A prior-year cell opens at the capture of the page that prints it.

Checked 2026-10-29. Capture `20241202140806` (14:08 UTC, before 11:08 ET) does not yet list 12/1/2024. Capture `20241202160832` (`2024-12-02 16:08:32Z`, 11:08 ET) lists 12/1/2024 as 3,087,393. Capture `20241224055122` lists the same day as 3,088,836. Capture `20251224023408` uses the single Numbers column and its latest day is 12/22/2025 (2,794,244). 12/23/2025 is still absent on `20251228040213`. The 2020-03-21 page is the weekday-pair table: 3/19/2020 is 623,608, and the prior column is 2019-03-21.

Nothing here covers 2017 or 2018. Those years are not in the pages this Source reads.

Never the gate: the printed day; a guess that a weekday was published the next morning; the time WorldReset downloaded a file; a live or year page used as anything but a cross-check.

## Selection and Raw captures

- `snapshots` lists `filename`, `captured_at` (the Wayback timestamp, not the sidecar's download time) and `url`. Optional `dates` keeps only those ISO days, including days reached through a prior-year column.
- Pages are `https://www.tsa.gov/coronavirus/passenger-throughput` (2020-03 through 2022-12) and `https://www.tsa.gov/travel/passenger-volumes` (from 2022-12-22), always via Wayback. `acquire` downloads each URL. Wayback `id_` bytes are gunzipped before parsing.
- Six layouts, and a page that matches none is a Gap rather than a guessed table: the 2020 weekday pair (a table, or the same pair in prose); 2021 headers containing a year and "Traveler Throughput"; 2022 with four year columns; 2023 with five; 2024 with two (`Date`, `2024`, `2023`); 2025 with `Date` and `Numbers`.
- `SAMPLE` keeps 2020-03-19, 2024-12-01 and 2025-12-22 from the four captures above. The full year-to-date pages are saved; the date list is what the run emits.

## License and use

- `license_tag` is `tsa:public-passenger-volumes:attribute-tsa` on every Record.
- TSA publishes the counts at the two URLs above. Attribute TSA when the numbers are shown.
- Internal use: decision list v1 has no Table B row for `tsa-throughput`, so the seven uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are not marked allowed.
- Obligations: keep each version's capture URL and `since`; do not call the earliest capture the first print; do not fill 2017-2018 or a day no capture has shown.

## Gaps and limits

- `unknown_layout`: the page matches none of the six layouts. No rows are invented from it, and it is not a snapshot, so it deletes nothing. The synthetic test covers this.
- `snapshot_invalid`: the file is missing or cannot be read. The synthetic test covers a missing file. The sample's four files parse, so that run has no Gap.
- A day that leaves a later snapshot of the same year is a tombstone, not a Gap. The sample drops none: 12/1/2024 is on both 2024 pages.
- 12/23/2025 is not a Record in the sample. The 2025-12-24 page still ends at 12/22, and the 2025-12-28 capture still does. The synthetic test opens a day at the first later page that holds it.
- The sample is four pages and three dates, not every day, so the run states no complete-coverage frontier.
