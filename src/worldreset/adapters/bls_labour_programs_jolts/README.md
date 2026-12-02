# BLS Job Openings and Labor Turnover (JOLTS) news releases (`bls-labour-programs-jolts`)

The U.S. Bureau of Labor Statistics' monthly JOLTS news release: job openings, hires and separations (quits, layoffs and discharges, other separations) by industry, region and establishment size class. BLS keeps each release at `https://www.bls.gov/news.release/archives/jolts_MMDDYYYY.htm` and corrects it there in place, so one Record is one print of a release: its text, or one value of one of its tables. Archetype `numeric_releases`.

## Records

- `release`: the release text as printed (the page's `<pre>` blocks, without the two contact lines under the embargo line). Payload: `release_day`, `print`, `title` ("Job Openings and Labor Turnover, December 2025"), `reference_month`, `reissue_note` (the "(NOTE: This news release was reissued ...)" line, or null), `url`, `text`. `logical_key` is the release day, `vintage_key` the print.
- `release_table`: one cell of one numbered table (Table A, the summary, repeats Table 1 and is not read; "Change from" columns are differences BLS computes and are not read). Payload: `release_day`, `print`, `series`, `series_title` (e.g. "JOLTS quits rate, Total private, seasonally adjusted"), `measure`, `row` (the row as printed; size-class rows as "establishment size 1 to 9 employees"), `kind` (`level`, thousands; `rate`, %), `seasonal_adjustment`, `unit`, `period` (`YYYY-MM`, or `YYYY` for the annual tables of a March release), `preliminary` (the column is marked (p)), `table`, `value` (null for "-", the federal cells BLS suppressed in July and August 2018), `printed` and `url`. `series` is measure, section heading, row, kind and adjustment in lower case; a row is named by the section heading above it ("INDUSTRY", "REGION", "QUITS") and its own label, unique within a table on every release of 2017-2026 (checked on all 115 pages).
- `not_published`: one Record for the September 2025 release BLS did not publish (scheduled for 2025-11-04, cancelled in the 2025 lapse in appropriations). Its `text` is the sentence the October 2025 release (2025-12-09) prints: "Publication of the September 2025 JOLTS news release was canceled due to a lapse in appropriations."
- **Versions** (`versions: "replace"`, `version_fields: ["release_day", "print"]`): a table cell's `logical_key` is `<series>:<period>`, so each later release that reprints a month (JOLTS revises the previous month and, each March, five years) is a new version of it, and so is a reissue. `vintage_key` is `<release_day>:<print>`, `native_order` the release day and the print's position (`YYYYMMDD0` first print, `YYYYMMDD1` reissue). `print` is `first_print` or `reissue_<day>`.
- From the release of 2023-04-04 (not 2025, as the sheet said) a release has 14 tables instead of 12: tables 7 and 14 are by establishment size class. A March release adds the annual tables (22 or 26 in all).
- Search: documents; a search with `payload_kind="release_table"` lists the rows, and `naming` groups one series (`payload_kind`, `series`; label `{series_title}`).

## Available-at

BLS corrects archived releases in place: a reissued page prints a note and its footer's "Last Modified Date" moves, and sometimes only the date moves (2020-04-07, 2020-05-15 and 2020-06-09 were all last modified June 24, 2020, with no note). The rule (Xinyue, 2026-11-28), in `_bls_news_release/release.py`:

- The **first print** is a release-day copy of `https://www.bls.gov/news.release/jolts.nr0.htm` (a Wayback capture taken on the release day, Eastern, after the release time, that prints this release's day), or else today's archive page if it has no reissue note and its Last Modified Date is the release day. It opens at the release time the embargo line prints, "For release 10:00 a.m. (ET) Thursday, February 5, 2026" (precision `exact`, basis `source_declared_time`; reference the file read and its SHA-256).
- A **reissue** is today's archive page when it says something other than the first print (its text or any cell; page furniture alone is no print): it opens at the end of the later of the day its note prints and its Last Modified Date, America/New_York (precision `day`).
- With **neither**, the first print is a Gap and today's archive page opens at the end of its Last Modified Date.
- Of the 115 releases of 2017-01 to 2026-08 (archive pages read 2026-12-01), 108 are first prints from the archive page; 7 need a release-day copy: 2018-06-05 (reissued July 6, 2018, federal hires), 2020-04-07, 2020-05-15, 2020-06-09 (last modified June 24, 2020), 2020-10-06 (October 7), 2022-03-09 (reissued March 10, 2022, a reference month in the text) and 2025-04-01 (April 2).
- The September 2025 `not_published` Record opens with the first print of the 2025-12-09 release, the first release that says so. The December 2025 release moved from 2026-02-03 to Thursday 2026-02-05 (BLS's [2025-2026 lapse page](https://www.bls.gov/bls/2025-lapse-revised-release-dates.htm)); its embargo line prints the new day, which is what is read.
- Never the gate: the reference month, the schedule, the capture time of today's page, or Wayback captures of `jolts.htm` listings.

## Selection and Raw captures

- `acquire.py` (shared code in `_bls_news_release/acquire.py`) captures the listing `https://www.bls.gov/bls/news-release/jolts.htm` (`listing/jolts-<day>.htm`), every listed release between `start_day` and `end_day` (or only `days`) under `archives/`, and, for a release whose archive page is not the first print, the Wayback listing of `jolts.nr0.htm` for the release day and the first copy after the release time (`wayback/<served>/jolts.nr0.htm`, through `wayback.py`). `release_day_copies: false` skips the Wayback step (for a machine the Archive refuses).
- bls.gov refuses requests without a contact: run with `--contact-email`; the address is sent in the User-Agent only and never stored.
- The backfill is `{"start_day": "2017-01-01", "end_day": "2026-08-31"}`: 115 releases, about 450,000 table Records.
- The sample (`SAMPLE`, 1.5 MB in `samples/bls-labour-programs-jolts/`): 2020-06-09 and 2026-02-05, captured 2026-12-01 from the cloud with `release_day_copies: false`, since web.archive.org refuses the cloud host.

## License and use

- `license_tag`: `us-bls:us-government-public-domain:cite-bls-as-source`.
- BLS [copyright information](https://www.bls.gov/opub/copyright-information.htm): "everything that we publish ... is in the public domain ... we do ask that you cite the Bureau of Labor Statistics as the source." Read 2026-12-01. The Wayback copies are copies of the same public pages.
- All seven internal uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are allowed; cite BLS (each Record keeps the release's URL).

## Gaps and limits

- `first_print:<reason>`: no first print could be shown (`reissued_and_no_release_day_copy`, `last_modified_after_release_day_and_no_release_day_copy`, `release_day_copy_not_of_this_release`); the reissue is still emitted.
- `release_not_in_listing`, `listing_unavailable`, `archive_page_unavailable`, `release_day_copy_unreadable`, `release_not_recognised` (no embargo line, or a page printing another release day), and `print_not_recognised` (a table whose rows do not have one cell per column, an unknown caption, a cancelled release not stated where expected): the whole print is withheld, never part of it.
- The sample's 2020-06-09 first print is a Gap because the sample was taken without the Wayback step; on a machine the Archive answers, `acquire.py` looks for its release-day copy. The reissue and copy rules are checked with pages made from the sample.
- A release-day copy shows only that the Archive saw the page that day; a correction made the same day before the capture would be read as the first print.
