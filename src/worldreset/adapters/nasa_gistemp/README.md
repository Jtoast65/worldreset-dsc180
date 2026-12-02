# NASA GISTEMP global temperature, every vintage (`nasa-gistemp`)

NASA GISS's Surface Temperature Analysis (GISTEMP) global land-ocean temperature index, `GLB.Ts+dSST`: each month's anomaly from the 1951-1980 mean, from 1880. GISS overwrites the table at every monthly release, so its vintages exist only as Wayback copies. This Source reads them in capture order and keeps every value as each release first printed it. Archetype `numeric_releases`, form `table`, `versions: replace`, `version_fields: ["vintage"]`.

## Records

- `anomaly`: one Record per month x vintage in which its value changed (or first appeared).
  - `anomaly_centi_c`: the value as printed in the txt, in 0.01 degC (the csv's degC values are read at the same scale). `anomaly_c` is it in degC.
  - `vintage`: the copy's latest month with a value (YYYY-MM). A change in a later copy of the same vintage (a correction) is `<vintage>@<capture time>`.
  - `table`: `v4`, or `v3` (read only before the first v4 copy, 2019-07-21). `file`: txt or csv. `sources`: the txt's "sources:" line.
- `logical_key`: the month. `vintage_key`: the vintage.
- Naming: `{key: [payload_kind], label: "GISTEMP global temperature anomaly (NASA land-ocean index)"}`.

## Available-at

- The first copy held (the last one before `start_day`, or today's file when there is no other) is the starting state: its months open at its capture time (precision `exact`, basis `exact_payload_capture`).
- After it, the values that change in the first copy of a new vintage V open at V's release time:
  - from the latest copy of `release_dates.html` that names the release ("October Release: Thu, 12 Nov 2026, 11:00 AM EST"; the "Annual Release" in January is December's). Precision `exact`, basis `source_declared_time`.
  - Later copies of the page override earlier ones (August 2025 moved from Sep 9 to Sep 11). A release the latest copy marks postponed or TBD has no time.
  - If there is no time, or a copy taken after the release time still lacks V, the values open at this copy's capture time.
- A change in a later copy of the same vintage opens at that copy's capture time.
- A month that first appears in a copy of a later vintage had no copy of its own release: its first print is a Gap, and its value is a Record of the later vintage.
- Never the gate: the files' HTTP Last-Modified, or the schedule alone.

## Selection and Raw captures

- Selection: `start_day`, `end_day`, `months` (or null for all), `today` (today's txt, csv and release-dates page), `copies` (kind and file of each Wayback copy), `release_dates` (Wayback copies of the page) and `listings`.
- `acquire.py`:
  - captures today's `tabledata_v4/GLB.Ts+dSST.txt` and `.csv` and `release_dates.html` from `https://data.giss.nasa.gov/gistemp/`;
  - unless `wayback` is false, saves the Archive's listings of the v4 txt and csv, the v3 txt and the release-dates page, with one copy of each content (`first_of_each_content`) from the last one before `start_day` on. A txt copy must end with its "Divide by 100" note and a csv copy hold its rows (the crawler cuts some bodies).
- `BACKFILL`: 2017-01-01 to 2026-08-31, all months, Wayback on (about 109 table copies, 2 MB).
- Sample (`SAMPLE`, 80 KB in `samples/nasa-gistemp/`): today's three files, captured 2026-12-02 with `wayback: false` from the cloud, which the Archive refuses. Read for 2019-06, 2023-07 and 2026-10: 3 Records, opening at the capture time of today's txt.
  - Rerun `acquire.py` with `wayback: true` where the Archive answers for the copies around the v3-to-v4 switch (2019) and a 2023 month with a release-dates copy.
  - The copy rules are tested with copies made from today's txt, cut back to earlier vintages.
- data.giss.nasa.gov drops some connections from the cloud: rerun `acquire.py`, which reuses what it saved. NASA asks for no contact header.

## License and use

- `license_tag`: `nasa:us-government-public-domain:cite-gistemp-team`.
- GISTEMP is a work of the U.S. Government (NASA) and not subject to copyright in the U.S. (17 U.S.C. 105). GISS asks users to cite "GISTEMP Team, 2026: GISS Surface Temperature Analysis (GISTEMP), version 4. NASA Goddard Institute for Space Studies. Dataset accessed 20YY-MM-DD at https://data.giss.nasa.gov/gistemp/" and their latest paper, Lenssen et al. (2024) ([GISTEMP page](https://data.giss.nasa.gov/gistemp/)). Read 2026-12-02.
- All seven internal uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are allowed; cite the GISTEMP Team.

## Gaps and limits

- `no_table_copy`, `table_unreadable:<kind>:<error>`, `release_dates_unavailable`.
- `first_print_not_held:<month>`: no copy of the month's own release. In 2017-01 to 2026-08 these are expected for 2017-11, 2018-01, 2018-02, 2018-04, 2018-07, 2019-05, 2020-01, 2020-02, 2020-07, 2021-09, 2021-11, 2025-09 and 2026-07 (the csv copies close 2020-07, 2021-11 and 2026-07).
- A month printed "****" is no value. A value that a later copy drops is not tombstoned.
- No personal data.
