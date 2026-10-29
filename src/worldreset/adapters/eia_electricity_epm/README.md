# EIA Electric Power Monthly (`eia-electricity-epm`)

The U.S. Energy Information Administration's Electric Power Monthly (EPM): monthly statistics of U.S. electricity generation, capacity, retail sales and prices, about two months after the data month (the issue released 2026-10-23 has data for August 2026). Each issue's tables come as one ZIP of Excel files. One Record is one printed cell (row x column) of a matrix table in one issue, or one listed generating unit of a listing table. Archetype `numeric_releases`.

## Records

- Scope of the first version (Xinyue's review, 2026-10-28), the tables the questions use; the rest come later:
  - prices: 5.3 (average retail price by sector, monthly and annual), 5.6.A (by state, the data month and a year earlier), 5.6.B (by state, year to date);
  - sales: 5.4.A (by state and sector, the month), 5.4.B (year to date);
  - generation: 1.1 (net generation by energy source, all sectors);
  - capacity: every 6.x table: 6.1 (summer capacity changes), 6.1.A/B (solar capacity), 6.2.A/B/C (capacity by state and source), 6.3 (new units), 6.4 (retired units), 6.5 and 6.6 (planned additions and retirements), 6.7.A/B/C (capacity and usage factors).
- `payload_kind` `table_cell`: `table` (`5.6.A`), `table_title` (the title lines), `row` (the stub, qualified by its section: `California`, `Year 2026 | July`, `Annual Totals | 2025`, `Onshore Wind (Summer Capacity) | Utility Scale Facilities`), `column` (the header rows joined with ` / `, merged headers spread over their columns: `Residential / August 2026`), `value` (the cell as printed: a number without a trailing `.0`, or EIA's `NM`, `W`, `NA`), `period` (`2025` for an annual row, `2026-07` for a month row), `observed_month` (the single month the cell is for, from its row or column; null for annual, year-to-date and rolling rows), `issue_month`, `data_month` (the "Data for" month of the dating page, else null) and `flag`.
- `payload_kind` `listed_unit` (6.3 to 6.6): one Record per unit, `listed` holding every printed column (`Entity Name`, `Plant Name`, `Plant State`, `Plant ID`, `Generator ID`, `Net Summer Capacity (MW)`, `Technology`, ...); `row` is `<YYYY-MM>:<Plant ID>:<Generator ID>` (a planned unit with no month: `<YYYY>`), `column` and `value` null.
- `logical_key` is `<table>:<row>[:<column>]` (with `#2` when a label pair repeats in one table); `vintage_key` and `native_order` are the `issue_month` (`YYYY-MM`, the month EIA released the issue in, as its archive name says: `october2026.zip`); `record_id` is `eia-electricity-epm:<logical_key>:<issue_month>`. The catalog declares `versions: "replace"` with `issue_month` as the version filter: the first print of a month is the first issue carrying it, and each later issue that prints it again is its revision. Other filters: `table`, `row`, `column`, `observed_month`. About 12,500 Records per issue (january2025), about 1.4 million for 2017-01..2026-08.

## Available-at

- With a dating copy (precision `day`, basis `source_declared_time`): the end of the release day in America/New_York. The day is the "Release Date" a copy of `https://www.eia.gov/electricity/monthly/` states ("Data for August 2026 Release Date: October 23, 2026"), matched to the issue released that month; reference `<copy URL>#release_date=<day>`. acquire.py captures today's page (it dates the current issue) and, with `"wayback": true`, for each issue the Wayback copy that dates it (`dating_copies`: one CDX listing, then the month's copies from its last day backwards and the next month's forwards, at most six fetches an issue).
- An issue no copy dates is a Gap, `release_day_unknown`, and has no Records. Only a development selection with `"release_day_fallback": "end_of_issue_month"` opens it at the end of its release month (precision `month`, flag `release_day_from_issue_month`): late, never early, since the archive names each issue by the month it came out. The backfill selection never sets it.
- Never the gate: the ZIP members' file times, the PDF, `Last-Modified`, or our capture time.

## Selection and Raw captures

- `EiaElectricityEpmAdapter` reads `issues` (archive names: `january2025`), `pages` (captures of the EPM page) and optional `release_day_fallback`. Under the raw root each issue is `<name>.zip`; only the scoped members are read. Each table's layout must be one the reader knows: title lines, then header rows whose first column names a known stub (`Period`, `Year/Month`, `Census Division and State`, `Technology`), or the listing header `Year, Month, Entity ID`; anything else is a Gap for that table (drift fails closed). Checked on january2017, july2020, january2025 and september2026. No window, so no complete-coverage frontier; `discovery_cursor` is the last issue.
- `acquire.py` captures the page as `page/live-<YYYYMMDD>/monthly.html` and each ZIP from `https://www.eia.gov/electricity/monthly/archive/<name>.zip` (the current issue from `current_month/<name>.zip`); `start_month` and `end_month` select issues by release month; `tables` saves filtered copies holding only those members (URL fragment `#filtered=members=...`). The backfill selection: `{"start_month": "2017-01", "end_month": "2026-10", "wayback": true}`.
- The sample (`SAMPLE`, in `samples/eia-electricity-epm/`, captured 2026-10-29): the September 2026 and October 2026 issues cut to tables 5.3, 5.6.A and 6.4, and today's page (132 KB), which dates October. September has no copy here, so it is the Gap and opens by the development fallback, showing July 2026's first print and its revision in October. 1,788 Records.

## License and use

- `license_tag`: `us-eia:us-government-public-domain:cite-eia-as-source`, shared by every EIA Source (`worldreset/adapters/_eia/__init__.py`).
- EIA's [Copyrights and Reuse](https://www.eia.gov/about/copyrights_reuse.php) page (read 2026-10-28): "U.S. government publications are in the public domain and are not subject to copyright protection. You may use and/or distribute any of our data, files, databases, reports ..."; anyone who uses or reproduces them "should use an acknowledgment, which includes the publication date, such as: 'Source: U.S. Energy Information Administration (Oct 2008).'"
- Internal use: all seven uses in DATA-LICENSES.md are allowed. Obligation: acknowledge EIA as the source with the release date wherever values are shown outside the environment; each Record keeps the file URL and release day it came from.

## Gaps and limits

- Gap reasons: `page_unavailable:<error>`, `no_release_date_on_page`, `release_day_unknown` (an issue no copy dates), `capture_unavailable:<error>` (a ZIP missing), `no_scoped_tables`, `layout_unrecognised:<detail>` (locator `<zip>#<member>`).
- Until the Wayback copies are captured (they cannot be reached from the cloud environment), every archived issue is a Gap in the backfill. Units are in the table titles, not split out. The other EPM tables, and the PDF, are not read yet.
