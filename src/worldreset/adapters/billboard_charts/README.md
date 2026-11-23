# Billboard Hot 100 and Billboard 200 charts (`billboard-charts`)

Billboard's weekly Hot 100 (songs) and Billboard 200 (albums) rankings, read from the utdata re-host of Billboard's charts (github.com/utdata/rwd-billboard-data). One Record is one chart row: one chart, one chart week, one rank, with title, performer, last week's rank, peak position and weeks on chart. Billboard corrects charts after posting, so a rank can have more than one version. Archetype `event_tables`.

## Records

- `payload_kind` is `chart_entry`. The payload holds `chart` (`hot-100` or `billboard-200`), `chart_week` (`YYYY-MM-DD`, the date Billboard prints on the chart), `rank` (integer, 1 is number one), `title`, `performer`, `last_week` (integer; null for a new entry), `peak_pos` and `wks_on_chart` (integers).
- The re-host marks a new entry's `last_week` as `-`, `NA` or `0` depending on the file; all three are stored as null, never as 0.
- `logical_key` is `<chart>:<chart_week>:<rank>`, so every version of one chart spot shares it. `vintage_key` is the first 7 characters of the re-host commit the version comes from, `native_order` is that commit's time (UTC, ISO 8601), and `record_id` is `billboard-charts:<logical_key>:<vintage_key>`, e.g. `billboard-charts:billboard-200:2023-12-09:200:a09071d`.
- A new Record is made only when a row is new or its values changed against the commit before it (`snapshot_rows.changes`). Only the columns above are compared, so a column the re-host adds later, or a commit that only changed its output format, makes no version.
- Search groups each song or album by chart, title and performer in the records vertical. Selecting the Source directly returns a table with filters for `chart`, `chart_week`, `rank`, `title` and `performer`. A search shows the latest version visible at the cutoff.
- Example of two versions: the Billboard 200 dated 2023-12-09, rank 200, was Metallica in commit `19017c2` and became Olivia Rodrigo's *Guts: The Secret Tracks* in commit `a09071d` a day later.

## Available-at

- **First copy of a chart week** opens at the end of its posting day in America/New_York (precision `day`, basis `source_declared_time`; reference `posting_calendar#chart=<chart>;chart_week=<week>`). The posting day:
  - normal weeks from 2018: the Tuesday, `chart_week` minus 4 days;
  - charts dated in 2017: `chart_week` minus 11 days, because until the end of 2017 Billboard dated each chart 11 days after it went up (Billboard announced the change on 2017-12-19);
  - after a Monday holiday (MLK, Presidents' Day, Memorial Day, July 4, Labor Day, Christmas, New Year, including when observed on a Monday; Juneteenth only in 2023): the Wednesday. Columbus Day, Veterans Day and Thanksgiving change nothing;
  - a few weeks that are Wednesdays for other reasons are listed in `posting_calendar.csv` with the reason: 2017-08-12, 2018-01-03 (posted Wed 2017-12-27), 2018-12-29, 2023-01-28, 2023-07-08 and 2023-08-05.
- **Safety check from 2022-07-26:** the re-host scrapes billboard.com on Tuesday to Friday mornings and commits each chart. If a chart's first commit comes after the end of its posting day, the chart opens at that commit time instead (precision `exact`, basis `exact_payload_capture`, reference the capture and commit). This catches delays no calendar knows about, e.g. the Billboard 200 of Labor Day 2025, which appeared on Thursday.
- **A fix** (a later commit that changed a row) opens at that commit's time, never before the first copy (precision `exact`, basis `exact_payload_capture`). Since mid-2022 the re-host's history shows 18 ranking fixes and 61 title or credit fixes, each one or two days after posting. Stamping the fixed file at the posting day would show a fix a day or two early.
- The [54-week posting evidence](billboard-posting-evidence.csv) records the last old chart and first new chart we found. On August 2, 2023 the August 5 Hot 100 appeared by 18:40 EDT. After the 2024 MLK holiday, the January 20 Hot 100 appeared by Wednesday, January 17 at 07:38 EST. [August 2 capture](https://web.archive.org/web/20230802224027/https://www.billboard.com/charts/hot-100/) · [January 17 capture](https://web.archive.org/web/20240117123830/https://www.billboard.com/charts/hot-100/)
- **Never the gate:** the chart date in the CSV (it is days after posting), the commit time of a first copy (except under the safety check), our download time, or the HTTP `Last-Modified` of any file.
- Earlier Hot 100 weekly files also preserve corrections. Rank 22 of the July 9, 2022 chart first credited “Charlie Puth & Jung Kook”. The credit changed to “Charlie Puth Featuring Jung Kook” at 2022-07-07T15:20:43Z. [First capture](https://github.com/utdata/rwd-billboard-data/blob/75c9393/data-download/hot100-scraped/2022/2022-07-09.csv) · [Correction](https://github.com/utdata/rwd-billboard-data/commit/17e7606293d4ecd6ac0d706a8f488b286c259c45)

## Selection and Raw captures

- A selection lists chart weeks, each with its commits, as `acquire.py` resolves and writes it: `{"weeks": [{"chart": "billboard-200", "chart_week": "2023-12-09", "commits": [{"commit": "19017c2", "committed_at": "2023-12-05T15:19:08Z", "filename": "billboard-200/2023-12-09@19017c2.csv"}, ...]}]}`. Before resolving, a selection may name weeks (`{"weeks": [{"chart", "chart_week"}]}`) or a range (`{"charts": [...], "start_week": ..., "end_week": ...}`).
- Each capture retains the original CSV bytes and its `.capture.json` sidecar. Acquisition follows `data-scraped/<chart>/<year>/<chart_week>.csv` and the older `data-download/hot100-scraped/<year>/<chart_week>.csv` under their actual paths at each change. A copy of the same blob during a move adds no version.
- Earlier weeks share `data-scraped/<chart>/previous_archive.csv`, the historical input utdata includes in its rolling combined CSV. The re-host imported both archives at `2ab43b6`. Range discovery and replay share one retained capture per archive revision. Later commits to other weeks leave earlier Records and their provenance intact. [Upstream combine notebook](https://github.com/utdata/rwd-billboard-data/blob/ae83eb8/02-combine-charts.qmd)
- `acquire.py` lists commits with `git log` on a history-only clone under `data/cache/` and downloads each file from raw.githubusercontent.com at its commit (about one request per second). It never visits billboard.com. No account is needed.
- The sample (`SAMPLE`, in `samples/billboard-charts/`, 35 KB): the Billboard 200 of 2023-12-09 at `19017c2` and `a09071d` (the ranking fix), and the Hot 100 of 2024-01-20 at `f1bf6cd` and `bf7aac8` (an MLK week posted on Wednesday, with a title fix). The backfill selection is `{"charts": ["hot-100", "billboard-200"], "start_week": "2017-01-01", "end_week": "2026-08-31"}`.

## License and use

- `license_tag`: `utdata-rwd-billboard:billboard-chart-facts:internal-research-only`.
- The rows are Billboard chart facts collected by utdata. The re-host's MIT licence covers its code only. The project reviewed Billboard's restrictions on automated access on 2026-10-10 and acquires the files exclusively from utdata. Each Record retains its upstream URL and revision. [Billboard terms of use](https://www.billboard.com/terms-of-use/)
- The project's 2026-10-10 decision approves all seven internal uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md), including training and scores-only hosted runs under the listed safeguards. Public materials may cite labels and individual chart facts. Publishing complete weekly charts requires separate legal review and approval.

## Gaps and limits

- A missing week such as the Hot 100 dated 2018-01-03 is a `not_in_rehost` Gap. A missing or unreadable capture is a `capture_unavailable` Gap. Invalid rows, duplicate ranks or an incomplete ranking (1–100 or 1–200) produce an `invalid_chart` Gap for that week and revision. For example, the September 26, 2026 Billboard 200 has only 100 ranks in its last capture.
- Both August 2, 2025 charts had unreadable scrapes before the redesign fix. Their first complete rankings open at the fix commit, 2025-08-02T14:19:37Z. A format-only change to a complete chart adds no Record. [Redesign fix](https://github.com/utdata/rwd-billboard-data/commit/e404fda)
- For the Hot 100 through 2021 and the Billboard 200 through 2020 the historical archives preserve a single edition per week. The calendar opens those rows on the posting day. Edits between first publication and archival collection cannot be reconstructed from that edition.
- Unverified: posting days before 2022-07-26 other than the 54 weeks in the evidence file follow the rule above and are not each checked.
