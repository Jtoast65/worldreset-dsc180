# BLS Occupational Employment and Wage Statistics (OEWS) releases (`bls-labour-programs-oews`)

The U.S. Bureau of Labor Statistics' annual OEWS news release ("Occupational Employment and Wages -- May 2024", `https://www.bls.gov/news.release/archives/ocwage_MMDDYYYY.htm`) and the national estimates published with it (`national_M<year>_dl.xlsx` in `https://www.bls.gov/oes/special-requests/oesm<yy>nat.zip`): employment and wages for about 830 detailed occupations and their groups. One Record is the release text, or one measure of one occupation. Archetype `numeric_releases`.

## Records

- `release`: the release text as printed (the page's `<pre>` blocks, without the contact lines). Payload: `release_day`, `print` (`first_print` or `reissue_<day>`), `estimate_year`, `title`, `reissue_note`, `url`, `text`. `logical_key` is the release day.
- `release_table`: one measure of one occupation in the national cross-industry file. Payload: `release_day`, `estimate_year`, `occupation_code` (SOC), `occupation_title`, `occupation_group` (`total`, `major`, `minor`, `broad`, `detailed`), `measure` (`tot_emp`, `emp_prse`, `h_mean`, `a_mean`, `mean_prse`, `h_pct10`, `h_pct25`, `h_median`, `h_pct75`, `h_pct90`, and the `a_` annual percentiles), `measure_label` (the file's own description), `value`, `printed`, `mark` (what a printed `*`, `**`, `#` or `~` means; `#` is a wage at or above the file's top-code, $115.00 an hour or $239,200 a year for May 2024), `unit`, `annual_only`, `hourly_only` and `url`. The `JOBS_1000`, `LOC_QUOTIENT`, `PCT_TOTAL` and `PCT_RPT` columns, empty for the national total, are not read.
- `logical_key` is `<estimate_year>:<SOC>:<measure>`, `vintage_key` `may-<year>`; `versions: None`: each release is a new May estimate, not a revision of the last one (Xinyue, 2026-11-28).
- The files' layout: May 2016-2019 print `OCC_CODE`, `OCC_TITLE`, `OCC_GROUP` (2016-2018) and the measures; from May 2019 the file adds area, industry and ownership columns, and each row must be the U.S. cross-industry estimate (`AREA` 99, `NAICS` 000000) or the file fails closed.
- Search: documents; a search with `payload_kind="release_table"` lists the rows, and `naming` groups one occupation (`payload_kind`, `occupation_code`; label `{occupation_title}`).

## Available-at

- The release text follows the first-print rule of `_bls_news_release` (Xinyue, 2026-11-28; the JOLTS card has it in full): today's archive page is the first print when it has no reissue note and its Last Modified Date is the release day, and opens at the embargo line's time, 10:00 a.m. Eastern (precision `exact`, basis `source_declared_time`). All ten releases of 2017-2026 qualify (read 2026-12-01): 2017-03-31, 2018-03-30, 2019-03-29, 2020-03-31, 2021-03-31, 2022-03-31, 2023-04-25, 2024-04-03, 2025-04-02, 2026-05-15.
- The estimates open with the release, at 10:00 a.m. Eastern on the release day, when every file in the zip was written no later than the release day by the zip's own entry dates (2017-02-24 to 2026-04-30 for May 2016 to May 2025, each before its release). A zip with a file written after the release day opens at the end of that day, America/New_York (precision `day`): the file was rebuilt. The zip's HTTP Last-Modified is not evidence: bls.gov re-stamped every zip 2026-05-15.
- Never the gate: the reference month (May), the file's `UpdateTime` sheet (it reads 09MAR2021 in the May 2024 file), or the download time.

## Selection and Raw captures

- `acquire.py` (shared code in `_bls_news_release/acquire.py`) captures the archive listing `https://www.bls.gov/bls/news-release/home.htm` (`listing/home-<day>.htm`), each release's archive page under `archives/`, a release-day Wayback copy of `ocwage.nr0.htm` where the archive page is not the first print, and the zip of the May estimates the release heading names (`data/oesm<yy>nat.zip`). `groups` (optional) keeps only those occupation groups.
- bls.gov refuses requests without a contact: run with `--contact-email`; the address is sent in the User-Agent only and never stored.
- The backfill is `{"start_day": "2017-01-01", "end_day": "2026-08-31"}`: 10 releases, about 210,000 Records.
- The sample (`SAMPLE`, 790 KB in `samples/bls-labour-programs-oews/`): the release of 2025-04-02 and the whole `oesm24nat.zip`, read for the total and the 22 major groups (346 Records).

## License and use

- `license_tag`: `us-bls:us-government-public-domain:cite-bls-as-source`.
- BLS [copyright information](https://www.bls.gov/opub/copyright-information.htm): "everything that we publish ... is in the public domain ... we do ask that you cite the Bureau of Labor Statistics as the source." Read 2026-12-01.
- All seven internal uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are allowed; cite BLS (each Record keeps the page's or zip's URL).

## Gaps and limits

- `first_print:<reason>`, `release_not_in_listing`, `listing_unavailable`, `archive_page_unavailable`, `release_day_copy_unreadable`, `release_not_recognised`: as in the JOLTS Source.
- `release_announces_may_<year>_not_<selected>`: the release heading names other estimates than the selection's zip.
- `national_file_unreadable:<error>`: no `national_M<year>_dl.xlsx` in the zip, a missing column, a row that is not a SOC code or not the national cross-industry estimate; no estimate of that release is emitted.
- The national file is today's: if BLS replaced a file without changing its entry date, the change would be read as the release's. The state, metropolitan and industry files are not read.
