# Netflix weekly Top 10 (`netflix-top10`)

Netflix's weekly Top 10, global and by country, read from Wayback copies of the public TSVs. One Record is one row: a week, a list, a rank and a country. `most-popular.tsv` has no week dates and is not this Source. Archetype `event_tables`. Versions replace, named by `since`.

## Records

- `payload_kind` is `row`. The payload holds `week` (the Sunday the week ends, `YYYY-MM-DD`), `category`, `weekly_rank`, `country` (`Global` for the global file, otherwise `country_iso2`), `show_title`, `season_title`, `hours_viewed`, `views`, `cumulative_weeks`, `since` and `revised_not_first_print`.
- `views` is null for every week before `2023-06-18`, even when a later file prints a number. From that week on it is the integer in `weekly_views`, or null when the cell is empty.
- `logical_key` is `week|category|rank|country`. `vintage_key` and `native_order` are the snapshot's capture time. `record_id` is `netflix-top10:<logical_key>:<vintage_key>`.
- The catalog declares `form: "table"`, `versions: "replace"` and `version_fields: ["since"]`. A search shows the row as of the latest visible snapshot; `until` shows an earlier one.
- `SPEC.shape` is `values`. The public URL is the capture URL.

## Available-at

The week label is the Sunday. The first version opens at the end of the Tuesday after that Sunday, America/Los_Angeles (`end_of_day` follows Pacific time, including the March daylight-saving change). Weeks whose Tuesday is before the site launch open at the end of `2021-11-16` instead: `max` of those two instants. The values are the ones in the earliest snapshot that contains the week.

`revised_not_first_print` is true when that snapshot was taken more than one Pacific day after the Tuesday. A later snapshot that changes the row is a new version and opens at that capture time.

A week in 2025 or 2026, or a week whose earliest TSV is already late, opens at the first Top 10 page in the selection that contains the week's ISO date, when that capture is later than the Tuesday gate. With no such page, the Tuesday gate stands.

Global files and country files are separate snapshot series, so a global file does not delete country rows. A row that a later snapshot of the same series no longer holds is a Gap (`row_left_file`), listed under `deleted_rows` for review. Weeks are not supposed to leave the file.

Checked 2026-10-29. CDX HTTP 200 counts: `top10.netflix.com/data/all-weeks-global.tsv` 47 captures (`2021-11-16`..`2023-05-29`); the Tudum global TSV 34 (`2023-06-09`..`2026-09-23`); countries 48 + 39. The launch file's week `2021-10-31`, Films (English), rank 8 is Bloodshot at 5,590,000 hours. The capture `20211208043357` (`2021-12-08 04:33:57Z`) has 5,600,000. The `2023-06-21` capture, the Pacific day after the Tuesday of week `2023-06-18`, is the first in this sample to carry `weekly_views`. Headers on the 2023 and 2024 copies also include `is_staggered_launch` and `episode_launch_details` (a layout era; those columns are not filters). The countries file has no hours or views columns.

Never the gate: the Sunday label; `most-popular.tsv`; the time WorldReset downloaded a file; a views number on a week before `2023-06-18`.

## Selection and Raw captures

- `acquire(raw_root, selection)` reads `snapshots` (each `series` `global` or `countries`, `filename`, `captured_at`, `url`) and optional `pages`. Optional `weeks` and `countries` cut the saved TSV to those rows; a backfill leaves them off and keeps every row. The countries file is about 33 MB, so the download allows 40 MB. An existing file is reused. Wayback `id_` bytes are gunzipped before the cut.
- The Adapter reads `snapshots`, optional `pages`, and optional `weeks` and `countries`. A missing or unreadable file is a Gap and is left out of the comparison.
- `SAMPLE` is weeks `2021-10-31`, `2023-06-18` and `2024-03-10`, US rows from the countries file, and the four global captures plus the `2024-03-19` countries capture named above. Captured into `samples/netflix-top10/`. The saved files are those weeks only; each sidecar URL records the cut.

## License and use

- `license_tag` is `netflix:tudum-top10:counsel-before-public-release` on every Record.
- Netflix publishes the TSVs at `https://www.netflix.com/tudum/top10/data/`. The Tudum terms URL linked from the product has returned 404 (checked 2026-10-29). This repository keeps the tables for internal research. Public release is a decision for the project owners and counsel, not a use this tag grants.
- Internal use: decision list v1 has no Table B row for `netflix-top10`, so the seven uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are not marked allowed.
- Obligations: keep each row's capture URL and `since`; do not present a late copy as the Tuesday's first print when `revised_not_first_print` is set; do not ship the tables outside the project until counsel says so.

## Gaps and limits

- `snapshot_invalid`: the selection names a file `RunRecorder.load` cannot open, or the file is not a TSV. The synthetic test covers a missing file. The sample's five files are present, so that run has no Gap.
- `row_left_file`: a key that a later snapshot of the same series drops. The sample drops none. Such a key is also listed in `deleted_rows`.
- The sample is three weeks, not every week in the range, so the run states no complete-coverage frontier.
- `most-popular.tsv` is out of this Source until it carries week dates.
