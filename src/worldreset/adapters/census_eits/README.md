# Census advance monthly retail and food services sales (MARTS) (`census-eits`)

The Census Bureau's Advance Monthly Retail Trade Survey reports (`advYYMM.pdf`), from December 2016 (released 2017-01-13) to July 2026 (released 2026-08-14): 116 reports. Each report's Table 1 prints sales by kind of business in millions of dollars, not adjusted and seasonally adjusted, for the advance month, the two months before it and the same two months a year earlier. Table 2 prints percent changes. Archetype `numeric_releases`, form `table`.

## Records

- `retail_sales`: one Record per report x line x reference month x adjustment. A report has 10 month columns (5 not adjusted, 5 adjusted) and 34 to 38 lines, so one report gives 340 to 380 Records.
- Fields:
  - `report`: the advance month, `YYYY-MM`; `adv2004` is `2020-04`.
  - `release_day`.
  - `line`: the kind of business as printed, without its leaders or footnote marks ("GAFO4…" becomes "GAFO").
  - `naics_code`: the printed code, or null for a total.
  - `naics`: the code ("4411,4412"), or a slug for a total line ("retail-food-services-total", "gafo"). In 2017-2018 code 4521 is printed twice; its second line is `4521:department-stores-incl-l-d`.
  - `reference_month`.
  - `adjusted` and `adjustment`.
  - `sales`, with `printed` as it is printed and `mark` for "(*)", "(S)" or "(NA)". When there is a mark, `sales` is null.
  - `estimate`: advance, preliminary or revised, from the column's flag (a)/(p)/(r). It is null for the not-adjusted months a year earlier, which carry no flag.
  - `print`.
  - `unit`: millions of dollars.
- From Table 2, on the adjusted advance and preliminary months:
  - `pct_change_prior_month` and `pct_change_year_ago`.
  - On the advance month only: `pct_change_3_months_prior_period` and `pct_change_3_months_year_ago`.
- On the not-adjusted advance month: `months_to_date`, `sales_to_date` and `pct_change_to_date_year_ago` (the "n Month Total" columns).
- Keys:
  - `logical_key` is `<naics>:<reference month>:<sa|nsa>`.
  - `vintage_key` is the report, so each later report that reprints a month is a version of it (`versions: "replace"`, `version_fields: ["report", "print"]`).
  - Archive numbers that differ from the release day's copy have `vintage_key` `<report>:archive_revised`.
- Naming: one card per `naics`, labelled `{line}`.

## Available-at

- A report opens at the time its PDF prints ("FOR RELEASE AT 8:30 AM EDT, FRIDAY, MAY 15, 2020"), on its release day, in America/New_York. Precision is `exact`, basis `source_declared_time`. The evidence is the PDF read and its SHA-256.
- The release day must equal the day `MARTSreleasedates.xlsx` gives the report, and the PDF must name the report's month. Otherwise the report is a Gap.
- How the schedule maps reports to days: it lists one day per report, in order, from 2017-01-13 for December 2016. It lists two days in April 2019 and April 2026, and none in January 2019 or October 2025 (shutdowns).
  - From 2017-01-13 to 2026-08-14 the schedule lists 116 days, one for each of the 116 reports.
- First prints: Wayback's first copies of the archive PDFs come months after release, so `acquire.py` also looks for a copy of `marts_current.pdf` taken on the release day at or after 8:30 that names the report.
  - With no such copy, or with a copy that prints the archive's numbers, the archive PDF is the first print.
  - When the copy prints other numbers, the copy is the first print, and the archive's numbers are a version (`archive_revised`). That version opens at the archive file's first Wayback capture (basis `exact_payload_capture`).
- Never the gate: the archive files' HTTP Last-Modified, capture times of today's files, or the schedule's own "Last Revised".

## Selection and Raw captures

- Selection: `first_report` and `last_report` (`YYYY-MM`). `acquire.py` writes `listing`, `release_dates` and `reports`, which maps each report to `pdf`, `twin`, `copy` and `archive_listing`. `release_day_copies: false` skips the Wayback step.
- `acquire.py` saves these files:
  - `listing/historic_releases-<day>.html`, which links every PDF and twin. URLs are read from its links, never built.
  - `listing/MARTSreleasedates-<day>.xlsx`.
  - `reports/advYYMM.pdf`.
  - The twin `reports/rsYYMM.xls` (up to 2022-05; rs2201-rs2205 were also posted as `.xlsx` on 2022-07-15) or `rsYYMM.xlsx` (from 2022-06).
  - Through `wayback.py`: `wayback-listings/marts_current-<day>.json`, the copy `wayback/<served>/marts_current-<day>.pdf`, and, when the copy differs, `wayback-listings/advYYMM.pdf.json`.
- The twin check: the twin gives each table's rows and columns, and the PDF gives the numbers. Each twin row must match the PDF's row in the same place, number for number, in Table 1 and Table 2. Otherwise the report is a Gap. A print's values are always read from the PDF itself.
- pypdf sometimes runs numbers together or splits them ("4,214,16 9", "85,77684,406" in 2020-09), so a row is compared as its numbers with spaces removed. A copy's row that differs from the twin is read only if there is exactly one way to read it as the table's columns (whole numbers, or percents with one decimal).
- All 116 reports of the backfill were read on 2026-12-02: every twin matches its PDF.
- Backfill: `BACKFILL` (`2016-12` to `2026-07`).
- Sample (`SAMPLE`, 5.0 MB in `samples/census-eits/`): the reports of March 2020 and April 2020 (the COVID drop) with their twins, 740 Records. Most of the size is the two PDFs (charts) and the 1.4 MB listing. It was captured 2026-12-02 with `release_day_copies: false`. The Census Bureau asks for no contact header.

## License and use

- `license_tag`: `us-census:us-government-public-domain:cite-census-bureau`.
- Census Bureau data are works of the U.S. Government and not subject to copyright (17 U.S.C. 105). The Bureau asks that "data users who create their own estimates using data from disseminated tables and other data should cite the Census Bureau as the source of the original data only" ([Citing our data](https://www.census.gov/about/policies/citation.html)). Read 2026-12-02.
- All seven internal uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are allowed; cite the Census Bureau (each Record keeps its file's URL).

## Gaps and limits

- Missing or unreadable inputs:
  - `release_dates_unavailable:<error>`: nothing is emitted.
  - `report_not_captured:<report>`, `report_unreadable:<error>`.
- Checks that fail:
  - `report_not_confirmed:title_month:<m>`, `report_not_confirmed:release_day:<d>!=schedule:<d>`.
  - `report_not_confirmed:table1_rows:<n>!=<m>` or `...:table1:<naics>`: the twin disagrees with the PDF.
- Release-day copies:
  - `release_day_copy_unreadable:<error>`, `release_day_copy_not_of_this_report`.
  - `first_print:release_day_copy_not_read_in_layout`: a copy whose rows cannot all be read in the twin's layout (a row missing, or numbers run together that read two ways). The first print is a Gap; the archive version is still emitted.
  - `archive_version:no_first_capture`.
- `first_print:table2_row_not_in_table1`, `first_print:not_read_in_layout`.
- The sample was captured from the cloud, which web.archive.org refuses. The copy rules are tested with copies made from the sample.
- The reports name no people beyond the press contacts on page 1, which are not kept.
