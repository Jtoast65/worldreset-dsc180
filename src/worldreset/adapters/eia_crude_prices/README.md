# EIA WTI spot and NYMEX CL futures prices (`eia-crude-prices`)

Daily crude oil prices from the U.S. Energy Information Administration's data browser: the WTI spot price at Cushing, Oklahoma (`RWTC`) and the NYMEX light sweet crude oil futures settlements for contracts 1 to 4 (`RCLC1` .. `RCLC4`; EIA's CL series end on 2024-04-05). One Record is one series on one trading day, as printed in EIA's workbook. Archetype `numeric_releases`.

## Records

- `payload_kind` is `daily_price`. The payload holds `series`, `name` (EIA's series name), `trade_date` (`YYYY-MM-DD`), `value` (the printed number as text, e.g. `"83.71"`), `unit` (`dollars per barrel`), `release_day` (the WPSR release day that gates it, `YYYY-MM-DD`) and `flag` (`first_print_unverified` on every CL contract value, else null).
- An empty cell (no trading, e.g. Good Friday) gives no Record.
- No vintages (`versions: None`): 0 of 9,085 WTI days of today's file differ from Wayback copies (Xinyue's check, 2026-10-28). The CL values were not checked that way, hence their flag. `logical_key` is `<series>:<trade_date>`, `vintage_key` is `published`; `record_id` is `eia-crude-prices:<series>:<trade_date>`. `observed_at` is 14:30 New York on the trading day (NYMEX settlement time).
- Filters: `series` (upper-cased) and `trade_date` (a date). `form: "table"`, `SPEC.shape` is `values`. CL settlements after 2024-04-05 come from another Source (the FirstRate bundle), not this one.

## Available-at

- Rule (precision `day`, basis `source_declared_time`, zone America/New_York): the end of the first Weekly Petroleum Status Report release day on or after the trading day plus two days. EIA posts these daily series with its weekly petroleum data, so a day's price stays hidden until that release; the two days keep a price out of a release that went out before the trading day ended. Reference: `<WPSR archive URL>#wpsr_release=<day>;trade_date=<day>`.
- The release days are the regular issues the WPSR archive page lists (`archive/<YYYY>/<YYYY_MM_DD>/`, the folder named after its release day; `_eia/wpsr.py`). An off-schedule issue (`2022_06_17_data`, `2023_11_03_data`, named by its week ending) came out together with a regular one and adds no release day.
- The rule is late, never early: in October 2026 EIA's `RWTCd.xls` already carried the previous day's price (Release Date 10/28/2026, latest data 10/27/2026). Whether it did so throughout 2017–2026 is not checked, so the weekly rule of the Sources sheet stands.
- Never the gate: the workbook's Release Date (today's file only names today), its saved time, `Last-Modified`, or our capture time.

## Selection and Raw captures

- `EiaCrudePricesAdapter` reads `files` (workbooks under the raw root: `RWTCd.xls`, `RCLC1d.xls` .. `RCLC4d.xls`), `archive` (the capture of the WPSR archive page) and `start_day` and `end_day` (trading days, inclusive). No window, so no complete-coverage frontier; `discovery_cursor` is `end_day`; `expected_records` is unknown.
- `acquire.py` captures `https://www.eia.gov/dnav/pet/hist_xls/<file>` for each file and `https://www.eia.gov/petroleum/supply/weekly/archive/`. The backfill selection: all five files (`ALL_FILES`), `"archive": "wpsr-archive.html"`, 2017-01-01..2026-08-31.
- The sample (`SAMPLE`, in `samples/eia-crude-prices/`, captured 2026-10-28): `RWTCd.xls` (471 KB) for 2024-03-25..2024-04-05, 9 Records across Good Friday 2024 and two WPSR releases, and the archive page (175 KB).

## License and use

- `license_tag`: `us-eia:us-government-public-domain:cite-eia-as-source`, shared by every EIA Source (`worldreset/adapters/_eia/__init__.py`).
- EIA's [Copyrights and Reuse](https://www.eia.gov/about/copyrights_reuse.php) page (read 2026-10-28): "U.S. government publications are in the public domain and are not subject to copyright protection. You may use and/or distribute any of our data, files, databases, reports ..."; anyone who uses or reproduces them "should use an acknowledgment, which includes the publication date, such as: 'Source: U.S. Energy Information Administration (Oct 2008).'"
- Internal use: all seven uses in DATA-LICENSES.md are allowed. Obligation: acknowledge EIA as the source with the release date wherever values are shown outside the environment; each Record keeps the file URL and release day it came from.

## Gaps and limits

- Gap reasons: `release_days_unavailable:<error>` (the archive page missing, changed or listing no issue; no Records), `capture_unavailable:<error>` (a workbook missing, changed or not in the data browser layout) and `no_release_listed_after_day` (a trading day after the last issue the page lists; its locator is `<series>:<trade_date>`).
- CL first prints unverified (flagged). The rule's two-day offset is the Sources sheet's; it is not checked against archived copies.
