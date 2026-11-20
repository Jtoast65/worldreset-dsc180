# CBO economic projections archive (`cbo-projections-archive-economic`)

CBO's Economic Projections workbooks (`51135-YYYY-MM`): GDP and its growth, inflation (CPI-U, PCE), unemployment, interest rates, incomes and the rest, by calendar quarter, calendar year and fiscal year, history and projection, as each file printed them; plus the report tables some files carry (51135-2023-12 is one table; 51135-2026-02 adds the report's Tables 2-1 to D-2). CBO edits these files in place on cbo.gov, so this Source serves each file as the Wayback Machine first archived it, with later corrections as versions. Archetype `numeric_releases`, form `table`. Shared code with `cbo-projections-archive-budget`: `src/worldreset/adapters/_cbo/`.

## Records

- One Record per printed number, of `payload_kind` `history` for a value the file shows as actual and `forecast` for a projected one (the same split as `kind`, below); a search for other people's forecasts finds the projections, and an Environment that hides forecasts hides them. `logical_key` = vintage | table | section | variable | unit | period. `vintage` (the file, YYYY-MM as CBO names it) is in the key: a new projections file is a new forecast, not a new value of the old one.
- The data sheets ("1. Quarterly", "2. Calendar Year", "3. Fiscal Year"): `table` and `frequency` are `quarterly`, `calendar year` or `fiscal year`; `period` is `2017Q1` or `2017`. Each variable's label sits on its first row; the rows under it with values and a unit but no label are more measures of the same variable ("Real GDP | Billions of 2009 dollars", then "| Percentage change, annual rate", "| Percentage of GDP"), so `variable` is the label above and `unit` the printed unit. `section` is the headings above ("Output", "Labor / Labor force, civilian, 16 years or older").
- Report tables (51135-2023-12's "Table 1", 51135-2026-02's "Table 2-1" ...): read as the budget Source reads its tables (`_cbo/workbook.py`): `table` is the table number, `period` a year, a quarter (`2023Q4` from "Q4 2023") or a span (`2029-2030`), `column` the header as printed ("Annual average 2029–2030"), `frequency` quarterly for a quarter, else fiscal or calendar year as the title says; the unit lines over groups of columns are each group's `unit` ("percentage change from previous quarter (annual rate)" over the quarters, "percentage change from fourth quarter to fourth quarter" over the years).
- `kind` is `actual` or `projected` as the workbook shows it. Each data sheet notes "Forecast values are shaded": a shaded cell is projected, an unshaded one actual, so one quarter can be actual for one variable and projected for another (51135-2026-02's 2025Q3: 26 actual, 120 projected). A report table's column is actual when its header says "Actual". A data sheet without that note is a Gap.
- `posted` (the day the value opened, New York) is the version field, `vintage_key` and `native_order`: `versions: "replace"`, `version_fields: ["posted"]`, so a later version replaces the earlier one in a search from its own `available_at` on. Each Record also carries `vintage`, `publication` (the report's id on cbo.gov), `report_day`, `column` and `table_title`; its provenance holds the Wayback copy, the original cbo.gov URL and the origin's Last-Modified.

## Available-at

The rules are the budget Source's (its card, "Available-at"; `_cbo/archive.py`):

- The report is the publication the first copy's first sheet names (economic 2021-02 belongs to 56965, the Overview of 2021-02-01); its day is the date the Archive's copy of its page prints. The first copy opens at the end of that day, New York, however late the Archive took it, unless a note or a later save shows a later version.
- A note on the first sheet dated after the report day opens what it names at the end of its day; one naming no table moves the whole file ("On February 4, 2020, CBO corrected values for the capital services index for the nonfarm business sector": all of 51135-2020-01 opens at 2020-02-05T04:59:59.999999Z, with a `values_before_correction_not_archived` Gap per sheet from the report day). A note of the report day itself is no correction ("On August 21, 2019, CBO reposted this file to correct a date that it mentions in footnotes").
- A file saved after the report day and every note's day opens no earlier than it was saved: the workbook's own save time (`dcterms:modified`) decides, and the opening is the later of it and the Last-Modified; a workbook without a save time goes by its Last-Modified. A later Last-Modified alone is the server's re-stamp: the 2018 site migration stamped 51135-2018-04, saved 2018-04-05, with 2018-07-09.
- A late first copy opens at the report day too; never at its capture. 51135-2018-04 (report 2018-04-09, first copy 2018-09-10, saved 2018-04-05), 51135-2025-09 (report 2025-09-12, first copy 2026-02-11, saved 2025-09-11) and 51135-2026-02 (report 2026-02-11, first copy 2026-08-02, saved 2026-02-11) have no note and were not saved again, so they open at the end of their report days. A copy without a Last-Modified or a save time opens at the report day: nothing shows a later version.
- Later copies are compared by value. 51135-2017-06's original (`...economicprojections.xlsx`, captured 2017-07-12) is the first print; its expanded repost (`...economicprojections2.xlsx`, captured 2018-03-05, its note dated 2017-10-12) adds the federal funds rate and other variables at the end of 2017-10-12; it also recases labels and renames the growth unit of the calendar- and fiscal-year sheets ("Percentage change" becomes "Percentage change, annual rate"), so the old names get 884 tombstones at that opening and a search shows each value once. 51135-2025-01's copy of 2025-05-08 adds the CPI-U for medical care and the PCE medical care price index at the end of 2025-04-30 ("On April 30, 2025, CBO updated this file to include ...").
- Never the gate: the file-name month, the upload folder, the XLSX document properties other than the save time above, US-CBO/cbo-data (today's files; its calendar-year CSV of 51135-2025-01 agrees with all 1,918 of its values and their actual/projected marks, the medical-care price indexes only in the copy of 2025-05-08) or US-CBO/eval-projections.

Sample: the first copy of 51135-2020-01 (20200405092712, the whole file opening at the end of its note's day) and of 51135-2025-09 (20260211073809, a first copy five months late, opening at the end of its report day).

## Selection and Raw captures

As the budget Source's (its card): `{"vintages": [...]}`, `FILES` in `_cbo/acquire.py` (with the `?file=2018-06/` and `?file=2018-08/` URLs 51135-2018-04 and -2018-08 had before the plain folders, and 51135-2017-06's two names under one prefix), prefix listings of each URL's folder, the picks captured through the shared Wayback module, the report pages.

```bash
uv run python scripts/acquire-samples.py --source cbo-projections-archive-economic --raw-root samples
```

## License and use

`cbo:us-government-work-public-domain:cite-cbo`. CBO's publications are works of the U.S.
federal government and not subject to copyright in the U.S. (17 U.S.C. 105); CBO's
[About](https://www.cbo.gov/about/overview) and data pages ask that CBO be cited as the source.
The Internet Archive's copies are served for these public-domain files under its
[terms of use](https://archive.org/about/terms.php). All seven internal uses: yes. Cite
"Congressional Budget Office" with the file's vintage where values are shown outside the
environment.

## Gaps and limits

Gap reasons: as the budget Source's. Layouts left out on purpose (`layout_not_read`): 51135-2026-02's "Box 2-1 Table" (imports by category of goods: no period columns).

Checked on the real copies of all 19 files (`FILES`, 2017-01..2026-02): 173,030 values and 884 tombstones; every visible sheet reads or is the Gap above; no two values share a key; no Record opens before the end of its report day; and at the end no variable a file's last copy no longer prints is still shown. 2019-08's note of the report day itself moves nothing; 2021-02 opens on 2021-02-01, the day of the Overview it names.
