# Philadelphia Fed Real-Time Data Set (RTDSM) (`rtdsm`)

The Federal Reserve Bank of Philadelphia's
[Real-Time Data Set for Macroeconomists](https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/real-time-data-set-for-macroeconomists)
publishes, per variable, a vintage matrix: one row per observation, one column per vintage,
each column the series as it stood in the middle of that month (quarterly RUC vintages: the
middle month of the quarter). This Source serves six variables, so agents can ask what was
known about inflation, jobs, unemployment or GDP at the time. Archetype `numeric_releases`,
form `table`.

| Code | Label | Workbook | Change computed inside each vintage |
|---|---|---|---|
| `PCPI` | CPI-U, all items (headline inflation) | `pcpiMvMd.xlsx` | % change from the previous month, and y/y % |
| `PCPIX` | Core CPI-U, less food and energy | `pcpixMvMd.xlsx` | % change from the previous month, and y/y % |
| `EMPLOY` | Nonfarm payroll employment | `employMvMd.xlsx` | change from the previous month, thousands |
| `RUC` | Unemployment rate (quarterly vintages) | `rucQvMd.xlsx` | none (a rate already) |
| `ROUTPUT` | Real GDP | `routputMvQd.xlsx` | q/q % change at an annual rate, as BEA prints it |
| `NOUTPUT` | Nominal GDP | `noutputMvQd.xlsx` | q/q % change at an annual rate |

`cpiQvMd` is not served: each of its columns equals the PCPI vintage with the same newest month.

## Records

One payload kind, `observation`: one variable x observation as one vintage prints it.
`logical_key` = `<variable>:<observation>` (`PCPI:2025:10`), `vintage_key` = the vintage label
(`PCPI25M12`), `native_order` = the vintage month (`2025-12`). `versions: "replace"` with
`version_fields: ["vintage"]`: a later vintage that prints a new value replaces it, and a
filter on `vintage` shows that vintage. Payload: `variable`, `variable_label`, `observation`
(`2025:10` or `2025:Q3`, as printed), `vintage`, `vintage_month`, `value`, `unit`, `change`,
`change_label`, `change_yoy` (PCPI, PCPIX), `kind` (`value` or `missing`) and `flag`
(`revision`, `not_published` or none).

- **LOCF compaction.** An observation is a Record at the first selected vintage that prints it,
  and again only when a later vintage prints a different value or a different change (a
  revision of the month before changes this month's growth). Such a later version is flagged
  `revision` only when its value moved; one that only recomputes the change carries no flag
  (418 of them in the backfill). After each vintage the Adapter rebuilds the whole column from
  the Records and fails if it differs (round trip).
- **Change only inside one vintage.** The change uses the vintage's own previous observation,
  never another vintage's, so it has the same inputs and the same `available_at`.
- **Real GDP's base year.** BEA re-bases chained dollars at its comprehensive updates, and every
  level of the vintage moves: 2009 dollars in vintages 13M8-18M7, 2012 dollars from `ROUTPUT18M8`
  (about +5.5%, 285 observations flagged `revision`), 2017 dollars from `ROUTPUT23M10` (about
  +8%, 306 observations). Each Record's `unit` names only its own vintage's base year
  (`billions of chained 2012 dollars, SAAR`), never a later re-basing, which was not public
  when it opened. The unit is part of what a vintage prints, so a re-basing re-issues every
  value, and the table shows it as a column. The growth rates are unaffected.
- **`not_published`.** `#N/A` marks both "not yet released" (the tail of a column) and "never
  published". Only an interior `#N/A`, between the first and last printed observation of the
  same column, is a `missing` Record with flag `not_published`, opening with the first vintage
  that shows the hole. October 2025 is one for PCPI, PCPIX (opening with the `25M12` vintages
  at 2025-12-18T13:30:00Z) and RUC (with `RUC26Q1`, 2026-02-11T13:30:00Z), after the federal
  shutdown; its evidence reference cites BLS's archive line, "October 2025 Consumer Price Index
  – Not published because of 2025 lapse in federal government appropriations" (Employment
  Situation for RUC). A trailing `#N/A` gives no Record.
- **Vintage order** is by the expanded year (`yy` from 60 is 19yy) and month, with column
  position as the tie-break, never by the label text. An unknown label fails the run.

## Available-at

- **PCPI, PCPIX, EMPLOY, RUC:** the BLS release of the vintage's newest observation, 08:30
  America/New_York (precision `exact`). Evidence: BLS's release archive pages
  [cpi.htm](https://www.bls.gov/bls/news-release/cpi.htm) and
  [empsit.htm](https://www.bls.gov/bls/news-release/empsit.htm), read at run time from a
  Wayback copy (bls.gov refuses scripts). Each release file is named by its day
  (`cpi_10242025.htm`), and a month's first release is the earliest day named for it.
  `bls_releases.py` drops the page's HTML comments, where the empsit page keeps the next
  scheduled releases (a schedule is not a release). A vintage whose newest month the copy does
  not date is a Gap, never guessed. The gate is right only when that release is the first
  that could have published everything the vintage adds or changes. BLS publishes revisions
  with the release of a new month, so a vintage opens only when it equals the last vintage that
  opened, or prints a newer month than it. One that changes values without a newer month is a
  Gap (`revision_without_new_month`), and so is every later vintage that carries the change
  without a newer month; the change opens with the first vintage that prints one. The check
  walks the whole matrix, so a selection starting inside such a run is caught too. No vintage
  of the four BLS workbooks (back to 1965) has one. `PCPI25M11`, which adds no month after October
  2025 CPI was not collected, is unchanged from `25M10`: no Gap and no Record. The `25M12`
  vintages, which jump from September to November, open at November's release, which also
  first published October's payrolls.
- **ROUTPUT, NOUTPUT:** the end of the 15th of the vintage month, America/New_York (precision
  `day`). The Philadelphia Fed's
  [NIPA documentation](https://www.philadelphiafed.org/-/media/FRBP/Assets/Surveys-And-Data/real-time-data/data-files/documentation/gen_doc_NIPA.pdf)
  dates a vintage "in the middle of the month, before BEA releases its next report at the end
  of that month". Compared on 2026-11-13 for every GDP vintage month 2016-11..2026-11
  (`GDP_CHECKED`): each vintage's newest quarter is the quarter of the latest BEA GDP release
  made by its 15th, and a vintage that changes values has a release since the 15th before. Of
  the release days compared, 2019-02-28 was confirmed on BEA's release page and the 2026 days
  on BEA's schedule; the others are BEA's usual late-month days for the advance, second and
  third estimates, not each confirmed.
  The rule held for each, including BEA's mid-month releases of 2026-03-13 (in `26M3`) and
  2026-04-09 (in `26M4`) and the 2025 shutdown (`25M11` and `25M12` unchanged, 2025:Q3 first in
  `26M1`), with one exception (below). The Adapter refuses GDP vintage months outside that
  range until they are compared the same way.
  - **February 2019** (`BEA_LATE`): the Philadelphia Fed held `ROUTPUT19M2` and `NOUTPUT19M2`
    for BEA's 2018:Q4 "initial" estimate, delayed by the shutdown to 2019-02-28. These vintages
    open at the time on
    [BEA's release page](https://www.bea.gov/news/2019/initial-gross-domestic-product-4th-quarter-and-annual-2018),
    "EMBARGOED UNTIL RELEASE AT 8:30 A.M. EST, Thursday, February 28, 2019" (2019-02-28T13:30:00Z,
    precision `exact`), read from the page's Raw capture. Without that capture the vintage is a
    Gap, and its new values open with `19M3`.
- Never the vintage label alone (`PCPI25M10` opens 2025-10-24, after its mid-month date),
  the workbook's download time or its document properties.

## Selection and Raw captures

```json
{"variables": ["PCPI"], "first_vintage": "2025-10", "last_vintage": "2025-12",
 "first_observation": "2024:01", "check_files": {"PCPI": "pcpi_first_second_third.xlsx"},
 "bls_pages": {"cpi": "wayback/20261101113853/cpi.htm"}}
```

`variables` names the codes; `first_vintage`/`last_vintage` bound the vintage months;
`first_observation` (optional) keeps later observations only; `check_files` (optional) names
the first/second/third files of the diagonal check; `bls_pages` is written by `acquire.py`.
`acquire.py` captures:

- each workbook once from `https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/real-time-data/data-files/xlsx/<file>`;
- for the BLS variables, through `worldreset.adapters.wayback`, the newest Wayback copy of each
  program's archive page made after the last selected vintage month (the pages only grow, so it
  lists every release the selection needs), checked against its CDX digest, as
  `wayback/<timestamp>/<program>.htm` with its headers;
- for the GDP variables, the BEA release page of each `BEA_LATE` month in the window, as
  `bea/<page name>.html`.

`BACKFILL` is the 2016-11..2026-08 selection with all six variables: it starts two months early
so that an As-of time early in January 2017 sees the vintages then current (`RUC16Q4` is the
2016-11 vintage). The workbooks are written by SAS, whose document properties openpyxl rejects,
so the shared `adapters/sas_workbook.py` reads the cell values from the sheet XML.

**Diagonal check** (run extras `diagonal_check`, never served): each observation's change in
the vintage that first prints it as its newest point equals the first-release column of the
first/second/third file. The files leave cells empty on purpose after the shutdown
(ROUTPUT 2025:Q3-Q4, EMPLOY 2025:09-10, PCPI 2025:10-11); those are excluded. Backfill
selection, run 2026-11-13: PCPI 116/116 match (1 excluded), EMPLOY 116/116 (1 excluded),
ROUTPUT 38/38 (2 excluded). The full backfill gives 10,867 Records and no Gaps.

## License and use

`frb-philadelphia:public-data-with-attribution:attribution`. The Philadelphia Fed publishes the
RTDSM free for research and asks users to cite Croushore and Stark, "A Real-Time Data Set for
Macroeconomists," Journal of Econometrics 105 (2001) (the RTDSM page, read 2026-11-11); the page
states no other reuse terms. We keep a copy, serve it to agents and let models read it, with
the Philadelphia Fed and the citation named on this card and each Record's URL kept. The BLS
archive pages and BEA's release page are U.S. Government works; we keep them as evidence of
release times.

## Gaps and limits

Gap reasons: `capture_unavailable` (a workbook, a BLS page copy or a BEA page not captured; for
a BEA page, the vintage it dates), `empty_vintage`, `bls_release_unknown:<month>` (the copy of
BLS's page does not date the vintage's newest month; it reads only file names with a four-digit
year, so months before May 1999), `revision_without_new_month:<month>` (above),
`check_file_unavailable`. A workbook that does not read as a
vintage matrix (an unknown label, an unexpected cell, a value that disappears from a later
vintage, a failed round trip) fails the run rather than ship part of a variable. The sample is
PCPI only (vintages 2025M10-2025M12, observations from 2024:01): 23 Records, the October 2025
hole and one diagonal match.
