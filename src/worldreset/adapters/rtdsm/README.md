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
  revision of the month before changes this month's growth). After each vintage the Adapter
  rebuilds the whole column from the Records and fails closed if it differs (round trip).
- **Change only inside one vintage.** The change uses the vintage's own previous observation,
  never another vintage's, so it has the same inputs and the same `available_at`.
- **`not_published`.** `#N/A` marks both "not yet released" (the tail of a column) and "never
  published". Only an interior `#N/A`, between the first and last printed observation of the
  same column, is a `missing` Record with flag `not_published`, opening with the first vintage
  that shows the hole. October 2025 is one for PCPI, PCPIX (opening with the `25M12` vintages
  at 2025-12-18T13:30:00Z) and RUC (with `RUC26Q1`), after the federal shutdown. A trailing
  `#N/A` gives no Record.
- **Vintage order** is by the expanded year (`yy` from 60 is 19yy) and month, with column
  position as the tie-break, never by the label text. An unknown label fails closed.

## Available-at

- **PCPI, PCPIX, EMPLOY, RUC:** the BLS release of the vintage's newest observation, 08:30
  America/New_York (precision `exact`). Evidence: the BLS release archive pages
  [cpi.htm](https://www.bls.gov/bls/news-release/cpi.htm) and
  [empsit.htm](https://www.bls.gov/bls/news-release/empsit.htm), copied into `bls_releases.py`
  on 2026-11-11 (each month's first release; a reissue never moves it later). The rule also
  holds for the quarterly RUC vintages. A vintage whose newest month is not in the table is a
  Gap, never guessed. A vintage that adds no new month (`PCPI25M11`, after October 2025 CPI
  was not collected) opens with the same release as the vintage before; it changes nothing, so
  it gives no Record.
- **ROUTPUT, NOUTPUT:** the end of the 15th of the vintage month, America/New_York (precision
  `day`): the Philadelphia Fed dates each vintage by the data available in the middle of the
  month, and BEA's GDP releases fall in the last week of the month.
- Never the vintage label alone (`PCPI25M10` opens 2025-10-24, after its mid-month date),
  the workbook's download time or its document properties.

## Selection and Raw captures

```json
{"variables": ["PCPI"], "first_vintage": "2025-10", "last_vintage": "2025-12",
 "first_observation": "2024:01", "check_files": {"PCPI": "pcpi_first_second_third.xlsx"}}
```

`variables` names the codes; `first_vintage`/`last_vintage` bound the vintage months;
`first_observation` (optional) keeps later observations only; `check_files` (optional) names
the first/second/third files of the diagonal check. `acquire.py` captures each workbook once
from `https://www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/real-time-data/data-files/xlsx/<file>`
(`BACKFILL` is the 2017-01..2026-08 selection with all six variables). The workbooks' document
properties do not load in openpyxl, so `xlsx.py` reads the cell values from the sheet XML.

**Diagonal check** (run extras `diagonal_check`, never served): each observation's change in
the first vintage that prints it as its newest point equals the first-release column of the
first/second/third file. The files leave cells empty on purpose after the shutdown
(ROUTPUT 2025:Q3-Q4, EMPLOY 2025:09-10, PCPI 2025:10-11); those are excluded. Backfill
selection, run 2026-11-11: PCPI 114/114 match (1 excluded: 2025:11; 2025:10 is never printed),
EMPLOY 114/114 (1 excluded: 2025:09; 2025:10 was first printed with November), ROUTPUT 37/38
(2 excluded; the mismatch is 2016:Q3, the first vintage in the window, whose previous quarter
was printed before it). The full backfill gives 10,851 Records and no Gaps.

## License and use

`frb-philadelphia:public-data-with-attribution:attribution`. The Philadelphia Fed publishes the
RTDSM free for research and asks users to cite Croushore and Stark, "A Real-Time Data Set for
Macroeconomists," Journal of Econometrics 105 (2001) (the RTDSM page, read 2026-11-11); the page
states no other reuse terms. We keep a copy, serve it to agents and let models read it, with
the Philadelphia Fed and the citation named on this card and each Record's URL kept. The BLS
release days are facts from public BLS pages (U.S. Government work).

## Gaps and limits

Gap reasons: `capture_unavailable:<error>` (a workbook not captured), `unreadable_matrix:<why>`
(unknown label, unexpected cell, a value that disappears from a later vintage, a failed round
trip), `empty_vintage`, `bls_release_unknown:<month>`, `check_file_unavailable:<error>`.
The sample is PCPI only (vintages 2025M10-2025M12, observations from 2024:01): 23 Records, the
October 2025 hole and one diagonal match. The ROUTPUT/NOUTPUT 15th-of-month rule is not checked
against BEA's release days vintage by vintage.
