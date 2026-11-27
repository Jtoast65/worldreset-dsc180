# EIA WTI spot and NYMEX CL futures prices (`eia-crude-prices`)

Daily crude oil prices from the U.S. Energy Information Administration's data browser: the WTI spot price at Cushing, Oklahoma (`RWTC`) and the NYMEX light sweet crude oil futures settlements for contracts 1 to 4 (`RCLC1` .. `RCLC4`; EIA's CL series end on 2024-04-05). One Record is one series on one trading day, as printed in EIA's workbook. Archetype `numeric_releases`.

## Records

- `payload_kind` is `daily_price`. The payload holds `series`, `name` (EIA's series name), `trade_date` (`YYYY-MM-DD`), `value` (the printed number as text, e.g. `"83.71"`), `unit` (`dollars per barrel`), `release_day` (the WPSR release day that gates it, `YYYY-MM-DD`) and `flag` (`first_print_unverified` on every CL contract value, else null).
- An empty cell (no trading, e.g. Good Friday) gives no Record. EIA's CL files print the previous settlement on nine exchange holidays (2018-01-01, 01-15, 02-19, 05-28, 07-04, 09-03, 11-22, 12-25 and 2019-11-28); those cells are Records as printed: they were public with the release and repeat a real settlement.
- `license_tag` depends on the series (License and use below): RWTC carries the LSEG tag, RCLC1–RCLC4 the CME tag.
- No vintages (`versions: None`): 0 of 9,085 WTI days of today's file differ from Wayback copies (the maintainers' check, 2026-10-28). The CL values were not checked that way when the Source was built, hence their flag (Gaps and limits). `logical_key` is `<series>:<trade_date>`, `vintage_key` is `published`; `record_id` is `eia-crude-prices:<series>:<trade_date>`. `observed_at` is 14:30 New York on the trading day (NYMEX settlement time).
- Filters: `series` (upper-cased) and `trade_date` (a date). `form: "table"`, `SPEC.shape` is `values`. CL settlements after 2024-04-05 come from another Source (the FirstRate bundle), not this one.

## Available-at

- Rule (precision `day`, basis `source_declared_time`, zone America/New_York): the end of the first Weekly Petroleum Status Report release day on or after the trading day plus two days. EIA posts these daily series with its weekly petroleum data, so a day's price stays hidden until that release; the two days keep a price out of a release that went out before the trading day ended. Reference: `<WPSR archive URL>#wpsr_release=<day>;trade_date=<day>`.
- The release days are the regular issues the WPSR archive page lists (`archive/<YYYY>/<YYYY_MM_DD>/`, the folder named after its release day; `_eia/wpsr.py`). An off-schedule issue (`2022_06_17_data`, `2023_11_03_data`, named by its week ending) came out together with a regular one and adds no release day.
- The rule is late, never early: all 39 readable Wayback copies of `RWTCd.xls` 2017–2026 carry prices through two days before their Release Date, a listed WPSR day. From August 2026 EIA's Wednesday release already carries Tuesday's price (copies of 2026-08-19, 09-02 and 10-07), so under the d+2 rule Tuesday's price opens a week late.
- Never the gate: the workbook's Release Date (today's file only names today), its saved time, `Last-Modified`, or our capture time.

## Selection and Raw captures

- `EiaCrudePricesAdapter` reads `files` (workbooks under the raw root: `RWTCd.xls`, `RCLC1d.xls` .. `RCLC4d.xls`), `archive` (the capture of the WPSR archive page) and `start_day` and `end_day` (trading days, inclusive). No window, so no complete-coverage frontier; `discovery_cursor` is `end_day`; `expected_records` is unknown.
- `acquire.py` captures `https://www.eia.gov/dnav/pet/hist_xls/<file>` for each file and `https://www.eia.gov/petroleum/supply/weekly/archive/`. The backfill selection: all five files (`ALL_FILES`), `"archive": "wpsr-archive.html"`, 2017-01-01..2026-08-31.
- The sample (`SAMPLE`, in `samples/eia-crude-prices/`): `RWTCd.xls` (471 KB, captured 2026-10-28) and `RCLC1d.xls` (495 KB, captured 2026-11-08) for 2024-03-25..2024-04-05, the last days of CL at EIA: 18 Records across Good Friday 2024 and two WPSR releases, and the archive page (175 KB).

## License and use

- These prices are not EIA's own, so EIA's public-domain grant does not cover them. Its [Copyrights and Reuse](https://www.eia.gov/about/copyrights_reuse.php) page (read 2026-11-07) sets apart "information resources contributed or licensed by private individuals, companies, or organizations that may be protected by U.S. and foreign copyright laws", whose reproduction beyond fair use "requires the written permission of the copyright owners".
  - `RWTC`: EIA's spot price definitions page names the source "Refinitiv, an LSEG business" (`dnav/pet/TblDefs/pet_pri_spt_tbldef2.asp`, Wayback copy of 2026-09-30; today's page no longer has the Sources section). `license_tag`: `lseg-refinitiv-via-eia:third-party-not-public-domain:cite-eia-public-release-needs-lseg`.
  - `RCLC1`–`RCLC4`: the futures definitions page names "Crude oil futures: New York Mercantile Exchange (NYMEX)", the official 2:30 p.m. settlements (`dnav/pet/TblDefs/pet_pri_fut_tbldef2.asp`, read 2026-11-06); NYMEX is CME Group's. `license_tag`: `cme-nymex-via-eia:third-party-not-public-domain:cite-eia-public-release-needs-cme`.
- Internal use: yes, all seven uses in DATA-LICENSES.md (agreed in the split-plan review of 2026-10-22). Public release: conditional on the data owner, LSEG for RWTC and CME for the CL contracts. Obligation: acknowledge EIA as the source with the release date wherever values are shown outside the environment; each Record keeps the file URL and release day it came from.

## Gaps and limits

- Gap reasons: `release_days_unavailable:<error>` (the archive page missing, changed or listing no issue; no Records), `capture_unavailable:<error>` (a workbook missing, unreadable, changed or not in the data browser layout), `no_release_listed_after_day` (a trading day after the last issue the page lists; its locator is `<series>:<trade_date>`) and `printed_then_removed` (locator `<series>:<trade_date>`).
- `printed_then_removed`: EIA's release of 2019-11-14 printed prices for Veterans Day 2019, RWTC 56.61 and RCLC1 56.86 (Wayback copies `RWTCd.xls` 20191118214946 and `RCLC1d.xls` 20191118215010); by 2020 its files skip the day, so today's files give no Record for prices that were public, and the run names them as Gaps. The Archive has no copy of RCLC2–RCLC4 between 2017-06 and 2021-04, so they get none. Other values the copies show removed are CL1 holiday fills equal to the previous settlement (2019-01-01, -01-21, -02-18, -05-27, -07-04, -09-02): no trading, no Record, no Gap.
- CL first prints are flagged unverified, as agreed; the review of 2026-11-06 found 0 of 1,738 RCLC1 days (and 0 of 2,462 RWTC days) of today's files changed against 21 (39) archived copies since 2016-12, and has no copy of RCLC2–RCLC4 to check.
- The rule's two-day offset is the Sources sheet's. On all 39 RWTC copies the Release Date is a WPSR release day and the latest price is two days older (one from 2026-08), so no copy shows a price the rule had not yet opened; the CL copies carry the day before their Release Date, so the rule opens a settlement that went out the next day a week later (kept as agreed: late, not early).
