# EIA Short-Term Energy Outlook (`eia-steo`)

The U.S. Energy Information Administration's Short-Term Energy Outlook (STEO): a monthly forecast of U.S. and world energy markets (prices, production, consumption, inventories, generation) for the current and next calendar years, with recent history. One Record is one value of one table, series and month as printed in one issue's Excel file (`<mon><yy>_base.xlsx`). Archetype `numeric_releases`.

## Records

- `payload_kind` is `monthly_value`. The payload holds `table` (the workbook sheet, e.g. `2tab`), `table_title` (`Table 2. Energy Prices`), `series` (the STEO code in column A, e.g. `WTIPUUS`), `name` (the row label), `month` (`YYYY-MM`, the month the value is for), `issue_month` (`YYYY-MM`, the issue), `value` (the cached cell value as text, trailing `.0` dropped), `unit` (from the label's last parentheses, else the section heading's, e.g. `dollars per barrel`), `kind` (`value` up to the issue's "Last Historical Month" on its `Dates` sheet, `forecast` after it) and `flag` (`repost_after_correction_notice` or null).
- Every printed value of every issue is a Record (no compaction): about 56,000 per full issue (January 2025), about 6.5 million for 2017-01..2026-08. An empty cell gives no Record.
- `logical_key` is `<table>:<series>:<month>` (with `#2` when a code is printed twice in one table, as in `4btab`), `vintage_key` and `native_order` are the `issue_month`; `record_id` is `eia-steo:<logical_key>:<issue_month>`.
- The catalog declares `versions: "replace"` with `issue_month` as the version filter: a search shows each value as of the latest issue visible; a filter on `issue_month` shows one issue's numbers, so a forecast can be read as it was published. Other filters: `series`, `month`, `table`, `kind`. `form: "table"`, `SPEC.shape` is `values`.

## Available-at

- Regular issue (precision `exact`, basis `source_declared_time`): the release day at 12:15 America/New_York (Sources sheet: STEO is released at 12:15 ET). The release day is the archive table's "Release Date" on the STEO page (`outlook.php`); reference `<page URL>#release_date=<day>`.
- Reposted issue: an issue whose archive row links a correction notice (`archives/notice_data_MM_DD_YYYY.php`) may have had its file replaced; EIA overwrites reposts in place, so today's file is the corrected one. Its Records open at the end of the notice's day in New York (precision `day`, reference `<page URL>#correction_notice=<day>`) and carry `flag: repost_after_correction_notice`; the original file is a Gap (`original_before_repost_not_captured`) until a Wayback copy of it is captured. Late, never early: the Sources sheet counts 19 notices and 3 reposts in the window, so most of these issues open later than they could.
- Never the gate: the workbook's "Modeling and analysis completion" or "Dataprep timestamp", the PDF's dates, `Last-Modified`, or our capture time.

## Selection and Raw captures

- `EiaSteoAdapter` reads `issues` (file codes, `jan25`), `outlook` (the capture of the STEO page) and optional `tables` (sheet names; default every `*tab` sheet). Under the raw root each issue is `<code>_base.xlsx`. Each sheet must have the template: years in row 3 and month names in row 4 from column C, in whole years; anything else is a Gap for that sheet. No window, so no complete-coverage frontier; `discovery_cursor` is the last issue; `expected_records` is unknown.
- `acquire.py` captures `https://www.eia.gov/outlooks/steo/outlook.php` as `steo-outlook.html` and `https://www.eia.gov/outlooks/steo/archives/<code>_base.xlsx` per issue; a selection with `start_month` and `end_month` takes every issue the page lists in that range. The backfill selection: `{"start_month": "2017-01", "end_month": "2026-08"}`.
- The sample (`SAMPLE`, in `samples/eia-steo/`, captured 2026-10-29): the January 2025 issue (1.1 MB; it has a correction notice of 2025-01-15, so it shows the repost rule) and the STEO page (175 KB), reading table 2 only: 1,934 Records and the one Gap for the original. A revision between issues is shown by the test's synthetic workbooks.

## License and use

- `license_tag`: `us-eia:us-government-public-domain:cite-eia-as-source`, shared by every EIA Source (`worldreset/adapters/_eia/__init__.py`).
- EIA's [Copyrights and Reuse](https://www.eia.gov/about/copyrights_reuse.php) page (read 2026-10-28): "U.S. government publications are in the public domain and are not subject to copyright protection. You may use and/or distribute any of our data, files, databases, reports ..."; anyone who uses or reproduces them "should use an acknowledgment, which includes the publication date, such as: 'Source: U.S. Energy Information Administration (Oct 2008).'"
- Internal use: all seven uses in DATA-LICENSES.md are allowed. Obligation: acknowledge EIA as the source with the release date wherever values are shown outside the environment; each Record keeps the file URL and release day it came from.

## Gaps and limits

- Gap reasons: `archive_table_unavailable:<error>` (the STEO page missing; no Records), `issue_not_listed` (a code the archive table does not list), `capture_unavailable:<error>`, `no_last_historical_month` (no `Dates` sheet line to split history from forecast), `layout_unrecognised:<detail>` (a sheet off the template; the locator is `<file>#<sheet>`), `original_before_repost_not_captured`.
- The text of the PDF report is not read. Units come from labels and section headings; a row without either has a null `unit`. Which noticed issues were really reposted, and the originals' values, need the Wayback copies.
