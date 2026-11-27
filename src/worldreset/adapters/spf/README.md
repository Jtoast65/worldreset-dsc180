# Philadelphia Fed Survey of Professional Forecasters (`spf`)

The Federal Reserve Bank of Philadelphia's quarterly Survey of Professional Forecasters: the
median forecasts of U.S. output, inflation, unemployment, jobs, interest rates and long-run
inflation, and the probability of a decline in real GDP. Archetype `numeric_releases`, form
`table`, one layer.

## Records

One Record per survey x variable x target period. Its `payload_kind` is `history` for an actual
the release printed (`kind` `actual_as_printed`) and `forecast` for every other row; a search
for other people's forecasts finds the forecasts, and an Environment that hides forecasts hides
them and keeps the printed actuals.

- `logical_key` = `<survey>|<variable>|<target>`, e.g. `2025Q1|RGDP|2025:Q2`. The survey is in the
  key and a plain filter: a new survey is a new forecast, not a new value for the old one.
- `vintage_key` = `revision`: `printed` (the release) or the ISO date of the erratum that changed
  the value. `versions: "replace"` with `version_fields: ["revision"]` covers erratum changes
  only; `native_order` is 0 for the print and 1 for the erratum version.
- Payload: `survey` (`2025:Q1`), `variable` (the workbook sheet) and its `label`, `target_period`
  (a quarter `2025:Q2`, a year `2026`, a span `2025-2034`, or `long run` for the natural rate),
  `horizon` (`quarterly`, `annual`, `long-term`), `value` (the median) and `unit`, `growth` with
  `growth_label`, `avg_monthly_change` (payrolls: thousands of jobs a month), `mean` (`RECESS`:
  the mean probability), `probabilities` (annual rows of RGDP, UNEMP, PGDP, CORECPI and COREPCE:
  the mean probability of each bin as `[label, percent]`, labelled as that survey's release prints
  them), `kind` (`forecast`, `actual_as_printed`, `missing`), `revision` and `flag`.
- Variables: every sheet of `medianLevel.xlsx` (the 19 of Table One, CPI, core CPI, PCE, core PCE,
  the four yield spreads, the 5- and 10-year inflation averages, the 5-year forward 5-year rates
  `CPI05YF05` and `PCE05YF05`, the 10-year averages `RGDP10`, `PROD10`, `STOCK10`, `BOND10`,
  `BILL10` of first-quarter surveys, the natural rate `UBAR` of third-quarter surveys, the 15
  implied real bill rates `RR{1,2,3}_TBILL_{PGDP,CPI,CCPI,PCE,CPCE}`) and `RECESS` from
  `Median_RECESS_Level.xlsx` (median, `value`) and `Mean_RECESS_Level.xlsx` (`mean`), targets the
  survey quarter and the next four. Labels and spans follow the SPF documentation's Tables 2 and
  2A. A variable a survey did not ask (`UBAR` outside the third quarter) gives no Record.
- `growth`: quarterly, the percent change at an annual rate from `medianGrowth.xlsx` (payrolls:
  `EMP_PCG`, with `EMP_AVG` as `avg_monthly_change`); annual, the change of the annual average
  that Table Two prints, which no workbook holds, so the print is its first print.
- `unit` carries the base year the release prints under the row: the GDP price index and
  industrial production as `index, 2017=100`, real GDP and its components as `billions of chained
  2017 dollars, SAAR`. Chained dollars share the price index's base year: BEA moves both at once,
  and the SPF documentation dates the moves (2018Q3: 2012, 2023Q4: 2017; industrial production
  2021Q3: 2017).
- Values come from the workbooks; each survey's release PDF is the proof. Every value the release
  prints is checked: Tables One to Three, the yield spreads (from 2018Q1), the decline
  probability (median and mean), the mean probability bins, the long-term tables and the natural
  rate's headline. Tables are found by title and read by their own headers; rows by their printed
  names. The workbook value, rounded to the printed decimals, must equal the printed number. A
  mismatch is a Gap and no Record, unless an erratum names that cell. A printed row the reader
  cannot find is a Gap (`printed_row_not_read`), never taken for "not printed".
- Not printed, served with flag `not_in_printed_tables`, all implied series the Fed computes from
  printed medians: the 15 real bill rates (TBILL minus an inflation rate; no table prints them),
  the yield spreads and 5-year forward rates of the 2017 surveys (whose releases print neither
  table), and the four forward rates added in July 2026 (`CPI02YF03`, `PCE02YF03`, `CPI07YF03`,
  `PCE07YF03`, 2026Q3 only). They cannot show a correction themselves, so each follows its
  parents (`DERIVED_FROM`): when a variable it is computed from differs from the print, was not
  read, or is named by an erratum in that survey (a corrected answer can move the series while the
  parent's median stays put), the series is a Gap `parent_unconfirmed`. An erratum on a series no
  table prints is refused (the run raises): its first print could not be read back.
- The workbooks' `<VAR>1` column is the panel's median view of the quarter before the survey,
  not the actual. The release prints the actual of that quarter and of the year before under an
  `ACTUAL` banner: those are Records of kind `actual_as_printed` with the PDF's value (none where
  it prints N.A.). In 2025Q4 the shutdown left 2025:Q3 without data: the release prints no
  `ACTUAL` over it and says the panel projected it, except for the interest rates and the CPI
  inflation rates, which it reports as actuals. So 2025:Q3 is a `forecast` from `<VAR>1`, checked
  against the print, for the other variables, and `actual_as_printed` for those six. The
  releases of 2026Q1-Q3 say their unemployment and CPI actuals that span October 2025 were
  computed from Haver's interpolated October values (the shutdown cancelled October's data):
  those 14 Records carry flag `interpolated_jump_off`.
- `#N/A` in an asked row is a Record of kind `missing`, flag `not_published`, never filled.

## Available-at

- Each survey: the end of its News Release Date in America/New_York (`spf-release-dates.txt`,
  the Philadelphia Fed's list of deadlines and release dates; the 39 dates equal the "Release
  Date" printed on each release). Precision `day`, basis `source_declared_time`; the reference
  names the list, the survey, the variable, the target and the rule.
- A value an erratum changed: the printed numbers open at the survey's release; the workbook
  values are a later version at the end of the erratum's day (New York). The only erratum in the
  window was posted 2025-05-16 (`spf-errata.pdf`): it removed one forecaster's 2025Q1 answers for
  2028, moving the real GDP median for 2028 from 25291 to 25297.09 and its probability bins (the
  bins of 2025 to 2027 are unchanged against the print). An As-of of 2025-05-10T00:00:00Z returns
  25291 and the printed bins; 2025-05-17T04:00:00Z returns 25297.09 and the workbook's bins. The
  later version carries no annual growth: the printed 2.0 belongs to the printed level, and none
  was published for the corrected one.
- `spf-errata.pdf` is captured each run. `ERRATA` is kept by hand from it, and so is the file's
  "Last Updated" heading (its ModDate does not follow it), so the file `ERRATA` was written from
  is pinned by its SHA-256: a run stops when the captured file is any other.
- The four forward rates added in July 2026 were public with their whole history only then:
  they are served from the 2026Q3 survey (released 2026-08-14) on, never for earlier surveys.
- Never the survey deadline, the survey quarter, a workbook's capture time or PDF metadata.

## Selection and Raw captures

`{"first_survey": "2017Q1", "last_survey": "2026Q3", "probabilities": ["PRGDP", "PRUNEMP",
"PRPGDP", "PRCCPI", "PRCPCE"]}`; `acquire.py` adds `pdfs`, each survey's release PDF among the Raw
captures, and `listings`, the Archive listings it read, by year. Under raw_root:
`spf-release-dates.txt`, `spf-errata.pdf`, `medianLevel.xlsx` and `medianGrowth.xlsx`
(`historical-data/`), `Median_RECESS_Level.xlsx`, `Mean_RECESS_Level.xlsx` and
`Mean_<name>_Level.xlsx` per probability name (`data-files/files/`), and each survey's PDF. The
workbooks are written by SAS and read with the shared `adapters/sas_workbook.py` (openpyxl
rejects the ones saved before 10:00); a workbook whose layout changed raises.

Each survey's printed proof is chosen on evidence. A PDF's save time is the later of its ModDate
and CreationDate (a date without a zone read at its latest instant, UTC-12), and for an Archive
copy the origin's Last-Modified too; an undated PDF proves nothing. The live PDF
(`pdf/spfqQYY.pdf`) is the first print when it was saved by the end of the release day in New
York. When it was saved later, the first print is the Archive's first whole copy captured before
that save, taken through `adapters/wayback.py` (`wayback/<served>/spfqQYY.pdf` with its headers): the
2017Q1-2022Q2 PDFs were re-saved in May 2022, and 2024Q1's on 2024-02-12, three days after its
release. Each year folder is listed by prefix under both paths the site used
(`research-and-data/real-time-center/...` until late 2020, `frbp/assets/...` after), which also
lists the `?la=en` and non-`www` spellings; the rows of one file are merged by time and each
fetched by its own `original`. A copy counts only if it ends with the PDF trailer and its last
page parses (the first copies of spfq319 and spfq420 are cut at 1 MiB). If the earlier captures
are all cut or refused, the survey has no PDF and a Gap, never a later copy. A PDF created by the
end of its release day and modified after it is, by its own dates, a later save of an earlier file
(the May 2022 re-saves): never the proof, whatever a listing shows. Any other PDF saved after its
release stands only on listings that each cover the release day through the save (read from the
request that fetched them), together hold a capture of this very file (its digest), and hold no
capture of other content (a revisit counts) before this file's first capture or its save; the Adapter checks the named PDF again the same way,
and evidence the selection names but the store lacks is a Gap. 2026Q3's only PDF was saved
2026-09-04, 21 days after its release, and the Archive's only copy (2026-10-13) is this file: a
re-save with no earlier copy, kept since nothing shows another print.

## License and use

- `license_tag`: `frb-philadelphia:public-data-with-attribution:attribution`.
- The Federal Reserve Bank of Philadelphia publishes the SPF files free of charge on its
  [SPF page](https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/survey-of-professional-forecasters)
  and asks that the survey be cited as its source. Its
  [Online Terms of Use](https://www.philadelphiafed.org/about-us/privacy-notice) (last update
  2026-04-01, read 2026-11-13) let the site's content be used "for informational, educational,
  and research purposes" and forbid using the Bank's name in advertising or as an endorsement. We
  keep a copy, serve it to agents and let models read it, citing the Philadelphia Fed; each Record
  keeps the URL of the file it came from. The first prints read from the Archive are the
  Internet Archive's copies of the same PDFs.
- Each release thanks its forecasters by name and employer on one page. Records carry only table
  cells, printed bin labels and unit lines, never that page; the sample's PDF is cut to the table
  pages.

## Gaps and limits

- Gap reasons: `capture_unavailable` (the release-date list, the errata list, a workbook, a RECESS
  file or a selected probability file missing; no period, so the frontier is held),
  `release_date_unknown:<survey>` (the list was captured before the survey's line; no period),
  `pdf_not_captured` (earlier captures exist but none is whole), `pdf_unavailable`,
  `first_print_unproven` (the named PDF is undated, or saved after its release day without listings
  that show it was the print), `printed_row_not_read` (a value the release prints that the reader did not
  find), `workbook_row_missing` (the release prints a variable the workbooks hold no row for),
  `workbook_differs_from_print:<measures>` (a cell no erratum explains), `parent_unconfirmed`
  (an implied series whose parent failed its check or is named by an erratum), `unknown_variable` (a workbook sheet this
  card does not name: never served until someone dates it, since a new sheet may carry a history
  published only now, as four did in July 2026). None of these gives a Record.
- A run raises on a workbook whose layout changed, a release-date line it cannot read, a survey
  listed twice, an errata list other than the one `ERRATA` was written from, or an erratum on a
  series no table prints.
- The individual and dispersion files, and the printed changes of rates, inventories and net
  exports in Table Two, are not used.
- Full window 2017Q1-2026Q3, run 2026-11-14 (16 Archive listings and 23 copies, 50 live files):
  12,606 Records, no Gap; 17,724 printed values compared, two differ (the 2025-05-16 erratum's
  real GDP 2028 median and bins). 2,667 Records are unchecked by design: 2,535 real bill rates,
  120 yield spreads and 8 forward rates of 2017, and the 4 July 2026 series of 2026Q3. First
  prints: 22 Archive copies for 2017Q1-2022Q2 (captured 2017-04-28 to 2022-05-13, before the
  re-save) and 2024Q1's of 2024-02-09; the other 16 surveys read live. The 23 copies read to the
  same cells as today's files.
