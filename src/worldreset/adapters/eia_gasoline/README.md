# EIA weekly retail gasoline prices (`eia-gasoline`)

The U.S. Energy Information Administration's weekly retail gasoline prices ("Gasoline and Diesel Fuel Update"), collected every Monday from retail outlets and published as averages by grade (regular, midgrade, premium, all grades), formulation (conventional, reformulated, all) and area (U.S., PADD regions, states, cities). One Record is one series in one survey week, as printed in EIA's data browser workbooks. Archetype `numeric_releases`.

## Records

- `payload_kind` is `weekly_price`. The payload holds `series` (EIA's series id, e.g. `EMM_EPMR_PTE_NUS_DPG`, U.S. regular all formulations), `name` (EIA's series name, whitespace collapsed), `week` (the survey Monday, `YYYY-MM-DD`), `value` (the printed number as text, e.g. `"3.256"`), `unit` (from the name, `dollars per gallon`), `release_day` (the day the week was released, `YYYY-MM-DD`) and `flag` (`release_day_from_calendar` when no archived copy states the release day, else null).
- An empty cell (a series not yet started, discontinued, or not printed that week) gives no Record; `extras.blank_cells_in_range` counts them.
- No vintages (`versions: None`): EIA does not revise these prices; 0 of 369,617 cells of today's `pswrgvwall.xls` differ from its Wayback copies (Xinyue's check, 2026-10-28). `logical_key` is `<series>:<week>`, `vintage_key` is `published`, `native_order` is null; `record_id` is `eia-gasoline:<series>:<week>`. `observed_at` is 08:00 New York on the survey Monday.
- Filters: `series` (upper-cased), `week` (a date) and `name` (any part of it, e.g. `Colorado`). `form: "table"`, `SPEC.shape` is `values`.

## Available-at

- Rule (precision `exact`, basis `source_declared_time`): the week's release day at 17:00 America/New_York for survey weeks before 2025-04-07, at 10:00 from the week of 2025-04-07 on (EIA moved the release from Monday 5:00 p.m. to Tuesday 10:00 a.m.; Sources sheet, mechanism column).
- The release day is read from the evidence, in this order: (1) an archived copy of the workbook whose latest week (`Latest Data for` on its `Contents` sheet) is the week states the day in its `Release Date` cell; the earliest such copy wins, and today's workbook counts as one for its own latest week. The Gasoline and Diesel Fuel Update kept publishing through the October–November 2025 federal shutdown (Wayback copies show Release Dates of Oct 28, Nov 4, Nov 25 and Dec 2), so those weeks need no special rule. Reference: `<copy URL>#release_date=<day>`. (2) A week that no copy names gets the day the schedule implies: the survey Monday, or the next business day when Monday is a federal holiday; from the week of 2025-04-07 the business day after that (Tuesday, Wednesday after a holiday Monday). These Records carry `flag: release_day_from_calendar` and the reference `<file URL>#week=<week>;release_day_from_calendar`. Holidays and whole-day closures are in `_eia/calendar.py`.
- Never the gate: the workbook's `Next Release Date`, its saved time, the HTTP `Last-Modified`, or our capture time.

## Selection and Raw captures

- `EiaGasolineAdapter` reads `file` (today's workbook: `pswrgvwall.xls`, every series, or one series workbook `dnav/pet/hist_xls/<id>w.xls`, the same layout), optional `copies` (archived copies of the same workbook, read only for their release dates), and `start_day` and `end_day` (survey weeks, inclusive). There is no window, so no complete-coverage frontier; `discovery_cursor` is `end_day`; `expected_records` is unknown.
- `acquire.py` captures `file` from `https://www.eia.gov/petroleum/gasdiesel/xls/pswrgvwall.xls` (or `https://www.eia.gov/dnav/pet/hist_xls/<file>`). With `"wayback": true` it also lists the distinct archived copies of that URL from the start of the range to a week after its end (Wayback CDX API, `collapse=digest`), saves each unmodified (`id_`) as `wayback/<timestamp>/<file>`, and writes them into the selection as `copies`. The backfill selection: `{"file": "pswrgvwall.xls", "wayback": true, "start_day": "2017-01-01", "end_day": "2026-08-31"}`. web.archive.org refuses the cloud host the sample was made from: run the backfill where it answers, or save the copies from a browser into `wayback/<timestamp>/pswrgvwall.xls`.
- The sample (`SAMPLE`, in `samples/eia-gasoline/`): the U.S. regular series workbook `EMM_EPMR_PTE_NUS_DPGw.xls` (128 KB, captured 2026-10-28), weeks 2025-03-17..2025-06-02: the change to Tuesday releases and Memorial Day 2025. It holds no archived copy, so all 12 Records carry `release_day_from_calendar`.

## License and use

- `license_tag`: `us-eia:us-government-public-domain:cite-eia-as-source`, shared by every EIA Source (`worldreset/adapters/_eia/__init__.py`).
- EIA's [Copyrights and Reuse](https://www.eia.gov/about/copyrights_reuse.php) page (read 2026-10-28): "U.S. government publications are in the public domain and are not subject to copyright protection. You may use and/or distribute any of our data, files, databases, reports ..."; anyone who uses or reproduces them "should use an acknowledgment, which includes the publication date, such as: 'Source: U.S. Energy Information Administration (Oct 2008).'"
- Internal use: all seven uses in DATA-LICENSES.md are allowed. Obligation: acknowledge EIA as the source with the release date wherever values are shown outside the environment; each Record keeps the file URL and release day it came from.

## Gaps and limits

- Gap reasons: `capture_unavailable:<error>` (today's workbook missing, changed or not in the data browser layout; no Records) and `copy_unavailable:<error>` (an archived copy that cannot be read; its week falls back to the calendar).
- Weeks without a copy are flagged; the calendar can be a day late on a shortened week (for example a release brought forward), never knowingly early. The Tuesday-release era's start (week of 2025-04-07) is from the Sources sheet; the archived copies, once captured, check it.
