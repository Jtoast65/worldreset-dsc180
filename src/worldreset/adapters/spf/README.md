# Philadelphia Fed Survey of Professional Forecasters (`spf`)

The Federal Reserve Bank of Philadelphia's quarterly Survey of Professional Forecasters: the
median forecasts of U.S. output, inflation, unemployment, jobs and interest rates, and the
probability of a decline in real GDP. Archetype `numeric_releases`, form `table`, one layer.

## Records

One payload kind, `median_forecast`: one Record per survey x variable x target period.

- `logical_key` = `<survey>|<variable>|<target>`, e.g. `2025Q1|RGDP|2025:Q1`. The survey is in the
  key and a plain filter: a new survey is a new forecast, not a new value for the old one.
- `vintage_key` = `revision`: `printed` (the release) or the ISO date of the erratum that changed
  the value. `versions: "replace"` with `version_fields: ["revision"]` covers erratum changes
  only; `native_order` is 0 for the print and 1 for the erratum version.
- Payload: `survey` (`2025:Q1`), `variable` (the workbook code) and its readable `label`
  ("Real GDP"), `target_period` (a quarter `2025:Q2`, a year `2026`, or `next 10 years`),
  `horizon` (`quarterly`, `annual`, `long-term`), `value` (the median level or rate) and `unit`,
  `growth` (the printed growth rate, % change at an annual rate, from `medianGrowth.xlsx`) with
  `growth_label`, `probabilities` (annual rows of RGDP, UNEMP, PGDP, CORECPI and COREPCE: the
  mean probability of each bin as `[label, percent]`, in that survey's bin labels), `kind`
  (`forecast`, `actual_as_printed`, `missing`), `revision` and `flag`.
- Values come from the workbooks; each survey's release PDF is the proof. Every workbook value,
  rounded to the decimals the PDF prints, must equal the printed number (tables found by title,
  rows by name, columns by each table's own header). A mismatch is a Gap and no Record, unless an
  erratum names that survey and variable.
- The workbooks' `<VAR>1` column is the panel's median view of the last quarter, not the printed
  actual, so it is never served. The actual the PDF prints for the quarter before the survey is a
  Record of kind `actual_as_printed`, with its printed growth rate.
- `#N/A` or an empty cell is a Record of kind `missing`, flag `not_published`, never filled.
- The probability of a decline in real GDP is the variable `RECESS` (target: the survey quarter
  and the next four).

## Available-at

- Each survey: the end of its News Release Date in America/New_York (`spf-release-dates.txt`,
  the Philadelphia Fed's list of deadlines and release dates). Precision `day`, basis
  `source_declared_time`; the reference names the file, survey, variable, target and rule.
- A value an erratum changed: the printed number opens at the survey's release; the workbook
  value is a later version at the end of the erratum's day (New York). The only erratum in the
  window was posted 2025-05-16 (`spf-errata.pdf`): it removed one forecaster's 2025Q1 real GDP
  level, moving the median from 25291 to 25297.09, and moved the real GDP probabilities for
  2027-2028. So an As-of of 2025-05-10T00:00:00Z returns 25291 and 2025-05-17T04:00:00Z returns
  25297.09.
- Never the survey deadline, the survey quarter, a workbook's capture time or PDF metadata.

## Selection and Raw captures

`{"first_survey": "2017Q1", "last_survey": "2026Q3", "probabilities": ["PRGDP", "PRUNEMP",
"PRPGDP", "PRCCPI", "PRCPCE"]}`. Under raw_root: `spf-release-dates.txt`, `medianLevel.xlsx`,
`medianGrowth.xlsx`, `Mean_<name>_Level.xlsx` per probability name, and `pdf/spfq<q><yy>.pdf` per
survey. `acquire.py` captures them. The PDFs of 2017Q1-2022Q2 were re-saved in May 2022, so their
first print is the first Wayback copy (2017-2020 under
`https://www.philadelphiafed.org/-/media/research-and-data/real-time-center/survey-of-professional-forecasters/YYYY/spfqQYY.pdf`);
the first copies of spfq319 and spfq420 are cut at 1 MiB, so the next ones (20201027113306,
20210315211156) are used. Wayback copies are fetched with `Accept-Encoding: identity`, saved as
sent, kept only if the PDF parses to its last page, and their response headers saved beside them.

## License and use

- `license_tag`: `frb-philadelphia:public-data-with-attribution:attribution`.
- The Federal Reserve Bank of Philadelphia publishes the SPF files free of charge on its
  [SPF page](https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/survey-of-professional-forecasters)
  and asks that the survey be cited as its source; its
  [terms of use](https://www.philadelphiafed.org/terms-of-use) govern the site. We keep a copy,
  serve it to agents and let models read it internally, citing the Philadelphia Fed; each Record
  keeps the URL of the file it came from. The terms were not re-read from the cloud environment
  on 2026-11-10 (the site is not reachable there); check them before publishing.

## Gaps and limits

- Gap reasons: `capture_unavailable:<error>` (release dates or a workbook missing: no Records),
  `release_date_unknown`, `pdf_unavailable:<error>` (no proof, so the survey gives no Record),
  `workbook_differs_from_print` (a cell whose workbook value no erratum explains),
  `unknown_variable` (a workbook sheet with no label here), `bin_labels_unknown` and
  `bin_count_differs_from_era` (probability bins of a survey outside the listed bin eras: the row
  is served without `probabilities`, flag `probabilities_not_served`).
- A workbook cell the PDF's tables do not print is served with flag `not_in_printed_tables`.
- Not yet done: `BIN_ERAS` in `adapter.py` lists no era yet (PRUNEMP's eras included), so
  probabilities are not served until the bin labels are filled from the SPF documentation and
  checked against the printed tables. The erratum's first-print probabilities are not read
  (flag `probabilities_first_print_not_read`). The PDF row names and table titles in
  `adapter.py` are checked only on synthetic captures so far. The individual and dispersion files
  are not used.
