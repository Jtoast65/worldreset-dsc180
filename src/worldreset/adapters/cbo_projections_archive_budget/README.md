# CBO 10-year budget projections archive (`cbo-projections-archive-budget`)

CBO's 10-Year Budget Projections workbooks (`51118-YYYY-MM`), the data behind each baseline report: Table 1-1 (deficit, debt held by the public), revenues and outlays by category, in billions of dollars and as a percentage of GDP. CBO edits these files in place on cbo.gov, so this Source serves each file as the
Wayback Machine first archived it, with later corrections as versions. Archetype
`numeric_releases`, form `table`. Shared code: `src/worldreset/adapters/_cbo/`.

## Records

One Record (`payload_kind` `value`) per printed value. `logical_key` = vintage × table × section path × line label × unit × fiscal year (or a printed multi-year total). Labels repeat across tables and sections, and a dollar line and a %-of-GDP line can share a label, so all of them are in the key. The file
(`vintage`, YYYY-MM as CBO names it) is a plain filter in the key: a new projections file is a new
forecast, not a new value of the old one. `vintage_key` = `posted`, the day the value opened
(the report day, or the date of the repost note that changed it): `versions: "replace"`,
`version_fields: ["posted"]`, and `posted` is a filter. Each Record carries the report title
and day it supplements, the Wayback copy it was read from and the original cbo.gov URL. Only
cached cell values are read (openpyxl `data_only`); every sheet must fit its template
(`_cbo/workbook.py`) or it is a Gap, never guessed. `native_order` is unused.

## Available-at

- A file's values open at the end of the day (America/New_York) of the report it supplements,
  precision `day`, basis `source_declared_time`. The report is the one the file's Contents sheet
  names, which is not always the file month: economic 2021-02 belongs to the 2021-02-01 Overview,
  budget 2021-07 to the 2021-07-21 report and budget 2020-03 to the 2020-03-19 report. The
  selection names each file's report title and day (from the report's page); a Contents sheet
  that names another report is a Gap for the file.
- A repost note already in the first copy and dated after the report (budget 2020-01: "Tables 1-1,
  1-2, A-1 and 1-4 corrected Feb 4") opens the tables it names at the end of the note's day and
  the rest at the report day; a note that names no table moves the whole file. The values from
  before that correction are a Gap (`values_before_correction_not_archived`) unless an older URL
  holds them.
- Later copies are compared by value, never by bytes. A changed value is a new version at the end
  of the day of the note that explains it (51118-2019-08's later copy: "On September 24, 2019, CBO
  reposted the file again", so its Table 1-1 changes open at 2019-09-25T03:59:59.999999Z). A
  change no note explains is a Gap, never served. A line added later (51135-2025-01) is a new
  Record at its note's day, or at the copy's own Wayback time (basis `exact_payload_capture`).
  A change of label alone is not a new value.
- Never the gate: the file-name month, the upload folder, XLSX document properties, the Wayback
  time of the first copy, Last-Modified, or US-CBO/cbo-data (today's files, a cross-check only).
  US-CBO/eval-projections `baselines.csv` is validation only, never served.

Sample: the two copies of 51118-2019-08, 20190903135617 (the August file) and 20190930185047 (after "On September 24, 2019, CBO reposted the file again"). An As-of of 2019-09-01T00:00:00Z returns the August Table 1-1 values; the Example at 2019-09-25T04:00:00Z returns the reposted ones (84 on-budget and off-budget values; the totals did not change). The first copy already carries "On August 23, 2019, CBO reposted this file to correct a typographical error in the sheet Supplement to Table 1-4", so that table (`1-4 Supplement`) opens at the end of 2019-08-23 with one Gap for its values before the correction.

## Selection and Raw captures

`selection.json` lists `files`, each with `vintage`, the original `url`, `report` (`title`,
`day`) and `copies` (`wayback/<timestamp>/51118-<vintage>.xlsx`, first capture first), and may
name `data_page`, a Wayback copy of https://www.cbo.gov/data/budget-economic-data, the source of
the original URLs (file names before 2022-05 are irregular). `acquire.py` (`_cbo/acquire.py`,
`_cbo/wayback.py`) lists a file's captures in the CDX API and fetches each `id_` copy with
`Accept-Encoding: identity` from `iter_raw()`, saved with `record_capture`; the response headers
(`x-archive-orig-last-modified` ...) go next to it as `<name>.headers.json`. A copy counts only
when it parses to its end: some stop at exactly 1 MiB or 5 MiB and still match their CDX digest
(two of 51118-2024-02). web.archive.org refuses cloud hosts, so run it on a laptop:

```bash
uv run python scripts/acquire-samples.py --source cbo-projections-archive-budget --raw-root samples
```

Original URLs that differ from what the data page lists today: 51135-2017-06 is
`https://www.cbo.gov/sites/default/files/recurringdata/51135-2017-06-economicprojections.xlsx`
(Wayback 20170712003158; the listed `...projections2.xlsx` is an expanded repost), and
51118-2018-04 is `https://www.cbo.gov/system/files?file=2018-07/51118-2018-04-budgetprojections.xlsx`
(Wayback 20180910211911). cbo.gov itself is never fetched.

## License and use

`cbo:us-government-work-public-domain:cite-cbo`. CBO's publications are works of the U.S.
federal government and not subject to copyright in the U.S. (17 U.S.C. 105); CBO's
[About](https://www.cbo.gov/about/overview) and data pages ask that CBO be cited as the source.
The Internet Archive's copies are served for these public-domain files under its
[terms of use](https://archive.org/about/terms.php). All seven internal uses: yes. Cite
"Congressional Budget Office" with the file's vintage where values are shown outside the
environment.

## Gaps and limits

Gap reasons: `missing_copy`, `truncated_copy`, `no_complete_copy`, `missing_data_page_copy`,
`contents_names_other_report`, `template_mismatch`, `values_before_correction_not_archived`,
`changed_value_without_note`. All 37 files have a complete first copy, so none should be a Gap
once captured. Limits: the templates are checked against the real sample only (51118-2019-08 and
51135-2017-01); the full backfill may report `template_mismatch` for other years' layouts, to be
fixed in `_cbo/workbook.py` before publishing. Hidden sheets (tables left over from an earlier
report) are not read. Values are rounded to nine decimals, so float noise between two copies is
not a change. The backfill selection still needs each file's report title and day.
