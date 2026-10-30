# Spotify daily charts (`spotify-charts-daily`)

Daily Top 200 and Viral 50 rows. One Record is one chart date, region, chart and rank. Kaggle covers chart dates through 2021-12-31. kworb covers dates from 2022-01-01. The same date is never emitted twice. Archetype `event_tables`. No vintages.

## Records

- `payload_kind` is `row`. The payload holds `date`, `region` (`global` or `us`), `chart` (`top200` or `viral50`), `rank`, `track`, `artist`, `streams` and `track_id`. `streams` is null when the cell is empty, which is every viral50 row.
- `logical_key` is `date|region|chart|rank`. `vintage_key` is `1`. `native_order` is the chart date. `record_id` is `spotify-charts-daily:<logical_key>:1`.
- `SPEC` declares `form: "table"` and `versions: null`. A later capture of the same chart date does not add a Record and does not replace the first values.
- `SPEC.shape` is `values`. The public URL is the capture URL. A Kaggle row's URL is the cut file's URL. A kworb row's URL is the Wayback page.

## Available-at

A Kaggle row opens at the end of the UTC day after the chart date (`end_of_day` of D+1). Precision `day`, basis `source_declared_time`, zone `UTC`. The Kaggle dataset `dhruvildave/spotify-charts` says Spotify publishes a chart every 2-3 days. The split plan checked 49 of 49 global `spotifycharts.com` captures from 2017-09 through 2021-09: a capture on UTC day X shows a chart dated X-2 or later, and charts appear around D+1 13:00 UTC. End of D+1 is that evidence. This card does not re-count the plan's 1,210 captures of other regions' `latest` pages.

A kworb row opens at the Wayback capture time in the selection, the first capture whose page title shows that chart date. Precision `exact`, basis `exact_payload_capture`. Checked 2026-10-29: capture `20240316000224` (`2024-03-16 00:02:24Z`) is titled `Spotify Daily Chart - Global - 2024/03/13`. Rank 1 is Ariana Grande, "we can't be friends (wait for your love)", track `51ZQ1vr10ffzbwIjDCwqm4`, 9,247,060 streams.

When both routes have the same key, the earlier of those two times is kept. The later copy is dropped.

Never the gate: the chart date itself; the time WorldReset downloaded a file; a kworb page's capture used as the gate for a Kaggle row.

## Selection and Raw captures

- `start_day`, `end_day`, `regions` and `charts` name the window. Each date, region and chart in that window with no row is a Gap.
- `captures` lists `route` (`kaggle` or `kworb`), `filename` and, for kworb, `captured_at` (the Wayback timestamp, not the sidecar's download time) and `url`.
- `acquire` downloads each non-Kaggle URL. A selection with `kaggle_url` downloads `https://www.kaggle.com/api/v1/datasets/download/dhruvildave/spotify-charts` with no account, about 3.5 GB, and writes one CSV per date, region and chart under `kaggle/`. Each piece stays under 32 MB. The URL records the piece. `SAMPLE` does not download the zip.
- `SAMPLE` is global Top 200 for 2024-03-13 and 2024-03-14. The only file is the kworb page above. The 14th has no file. A backfill lists `global` and `us`. The adapter reads any region the file names.

## License and use

- A Kaggle row's `license_tag` is `kaggle:spotify-charts-odbl:attribute-share-alike`. The dataset page (read 2026-10-29) says `Database: Open Database, Contents: © Original Authors`, Kaggle's label for the Open Database License. Attribute the dataset and share derivatives alike.
- A kworb row's `license_tag` is `kworb:spotify-mirror:no-license-stated`. kworb.net states no license for these pages. The sample's rows are all kworb, so that run carries only this tag. The synthetic sample also emits the Kaggle tag.
- Internal use: decision list v1 has no Table B row for `spotify-charts-daily`, so the seven uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are not marked allowed.
- Obligations: keep the capture URL; do not treat a kworb mirror as Spotify's own publication; do not present a later capture as a revision of the same chart date.

## Gaps and limits

- `chart_not_captured`: a selected date, region and chart has no row. The sample's 2024-03-14 global Top 200 is this Gap. The split plan counted kworb daily pages on 718 of 1,704 days (global) and 600 (US) in 2022-26; this card does not re-count them. Those missing days are Gaps, about 60 percent of the kworb era.
- `snapshot_invalid`: the file is missing or is not the CSV or kworb page this adapter reads. The synthetic test covers a missing file.
- Dates through 2021-12-31 come from Kaggle and dates from 2022-01-01 from kworb, so a chart day is not stored twice. Viral 50 has no streams. This Source does not add a weekly chart.
