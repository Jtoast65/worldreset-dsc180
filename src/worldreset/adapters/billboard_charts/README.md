# Billboard Hot 100 and Billboard 200 charts (`billboard-charts`)

Billboard's weekly Hot 100 (songs) and Billboard 200 (albums) rankings, read from the utdata re-host of Billboard's charts (github.com/utdata/rwd-billboard-data). One Record is one chart row: one chart, one chart week, one rank, with title, performer, last week's rank, peak position and weeks on chart. Billboard corrects charts after posting, so a rank can have more than one version. Archetype `event_tables`.

## Records

- `payload_kind` is `chart_entry`. The payload holds `chart` (`hot-100` or `billboard-200`), `chart_week` (`YYYY-MM-DD`, the date Billboard prints on the chart), `rank` (integer, 1 is number one), `title`, `performer`, `last_week` (integer; null for a new entry), `peak_pos` and `wks_on_chart` (integers).
- The re-host marks a new entry's `last_week` as `-`, `NA` or `0` depending on the file; all three are stored as null, never as 0.
- `logical_key` is `<chart>:<chart_week>:<rank>`, so every version of one chart spot shares it. `vintage_key` is the first 7 characters of the re-host commit the version comes from, `native_order` is that commit's time (UTC, ISO 8601), and `record_id` is `billboard-charts:<logical_key>:<vintage_key>`, e.g. `billboard-charts:billboard-200:2023-12-09:200:a09071d`.
- A new Record is made only when a row is new or its values changed against the commit before it (`snapshot_rows.changes`). Only the columns above are compared, so a column the re-host adds later, or a commit that only changed its output format, makes no version.
- The catalog declares `versions: "replace"`, `form: "table"` and the filters `chart`, `chart_week`, `rank`, `title` and `performer` (the last two match any part of the text). `SPEC.shape` is `values`: a Record is a table row, found by naming the Source.
- Example of two versions: the Billboard 200 dated 2023-12-09, rank 200, was Metallica in commit `19017c2` and became Olivia Rodrigo's *Guts: The Secret Tracks* in commit `a09071d` a day later.

## Available-at

- **First copy of a chart week** opens at the end of its posting day in America/New_York (precision `day`, basis `source_declared_time`; reference `posting_calendar#chart=<chart>;chart_week=<week>`). The posting day:
  - normal weeks from 2018: the Tuesday, `chart_week` minus 4 days;
  - charts dated in 2017: `chart_week` minus 11 days, because until the end of 2017 Billboard dated each chart 11 days after it went up (Billboard announced the change on 2017-12-19);
  - after a Monday holiday (MLK, Presidents' Day, Memorial Day, July 4, Labor Day, Christmas, New Year, including when observed on a Monday; Juneteenth only in 2023): the Wednesday. Columbus Day, Veterans Day and Thanksgiving change nothing;
  - a few weeks that are Wednesdays for other reasons are listed in `posting_calendar.csv` with the reason: 2017-08-12, 2018-01-03 (posted Wed 2017-12-27), 2018-12-29, 2023-01-28, 2023-07-08 and 2023-08-05.
- **Safety check from 2022-07-26:** the re-host scrapes billboard.com on Tuesday to Friday mornings and commits each chart. If a chart's first commit comes after the end of its posting day, the chart opens at that commit time instead (precision `exact`, basis `exact_payload_capture`, reference the capture and commit). This catches delays no calendar knows about, e.g. the Billboard 200 of Labor Day 2025, which appeared on Thursday.
- **A fix** (a later commit that changed a row) opens at that commit's time, never before the first copy (precision `exact`, basis `exact_payload_capture`). Since mid-2022 the re-host's history shows 18 ranking fixes and 61 title or credit fixes, each one or two days after posting. Stamping the fixed file at the posting day would show a fix a day or two early.
- **Evidence:** Wayback Machine captures of Billboard's chart pages. The 54 weeks checked are listed in `billboard-posting-evidence.csv` (copy it next to `posting_calendar.csv`; TODO: add the file and name two example weeks with their capture links here).
- **Never the gate:** the chart date in the CSV (it is days after posting), the commit time of a first copy (except under the safety check), our download time, or the HTTP `Last-Modified` of any file.
- Before 2022-07-26 the re-host kept one copy of each chart, so the calendar rule is the only evidence there and a fix Billboard made before then is not visible.

## Selection and Raw captures

- A selection lists chart weeks, each with its commits, as `acquire.py` resolves and writes it: `{"weeks": [{"chart": "billboard-200", "chart_week": "2023-12-09", "commits": [{"commit": "19017c2", "committed_at": "2023-12-05T15:19:08Z", "filename": "billboard-200/2023-12-09@19017c2.csv"}, ...]}]}`. Before resolving, a selection may name weeks (`{"weeks": [{"chart", "chart_week"}]}`) or a range (`{"charts": [...], "start_week": ..., "end_week": ...}`).
- Raw captures are CSV files under the raw root, each with its `.capture.json` sidecar. From 2022 the re-host has one file per chart week, `data-scraped/<chart>/<year>/<chart_week>.csv`, and `acquire.py` saves it at every commit that changed it as `<chart>/<chart_week>@<sha7>.csv`. Earlier weeks exist only in the combined `data-out/<chart>-current.csv`: it is saved once as `<chart>/current@<sha7>.csv`, and the Adapter reads the selected week's rows from it.
- `acquire.py` lists commits with `git log` on a history-only clone under `data/cache/` and downloads each file from raw.githubusercontent.com at its commit (about one request per second). It never visits billboard.com. No account is needed.
- The sample (`SAMPLE`, in `samples/billboard-charts/`, 35 KB): the Billboard 200 of 2023-12-09 at `19017c2` and `a09071d` (the ranking fix), and the Hot 100 of 2024-01-20 at `f1bf6cd` and `bf7aac8` (an MLK week posted on Wednesday, with a title fix). The backfill selection is `{"charts": ["hot-100", "billboard-200"], "start_week": "2017-01-01", "end_week": "2026-08-31"}`.

## License and use

- `license_tag`: `utdata-rwd-billboard:billboard-chart-facts:internal-research-only`.
- The rows are Billboard's chart facts (ranks, titles, performers) as collected by the utdata re-host. The re-host's MIT licence covers its code only, not the data. We read the re-host's files and never visit billboard.com ourselves. Billboard's own terms for its chart data are not stated by the re-host and have not been read for this card.
- TODO before merging: which of the seven internal uses in DATA-LICENSES.md are allowed is not decided here; asked Xinyue in the pull request. Until answered, treat the data as internal research use only. Each Record keeps the URL of the file and commit it came from.

## Gaps and limits

- Gap reasons: `not_in_rehost` (the Hot 100 dated 2018-01-03 is not in the re-host) and `capture_unavailable:<error>` (a file the selection names is missing or changed). A Gap is never filled with another week's or a later commit's data.
- Before 2022 each week has one copy, read from today's combined file, so its values are Billboard's final ones: a correction Billboard made after posting cannot be seen, and a first print that was later fixed shows the fixed value from the posting day.
- Four re-host commits are skipped (`SKIP_COMMITS` in `adapter.py`) because their file is a scraper glitch, not a Billboard chart: `e404fda` (2025-08-02, reformatted two files after Billboard's redesign), `54a4e9d` (2023-07-05, the first copy of the 2023-07-08 charts, with a blank performer and shifted columns, fixed in `2bb1be8`), and `0f52a0e` and `e538bc1` (2026-09-22 and 2026-09-23, the first copies of the 2026-09-19 and 2026-09-26 charts, with the text "WEEKS ON CHART" in `wks_on_chart`, fixed in `9061d45`). The first usable copy of such a week opens at its fixing commit's time, later than the posting day, never earlier. Only the columns listed under Records are compared, so a column the re-host adds later makes no version.
- Unverified: posting days before 2022-07-26 other than the 54 weeks in the evidence file follow the rule above and are not each checked.