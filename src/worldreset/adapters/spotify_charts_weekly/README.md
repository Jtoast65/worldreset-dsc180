# Spotify weekly charts (`spotify-charts-weekly`)

Spotify's global weekly Top 50 songs, albums and artists, from the Wayback Machine's copies of Spotify's public charts endpoint (`https://charts-spotify-com-service.spotify.com/public/v0/charts`), captured from 2021-11-10 on. One Record is one chart week, one chart and one rank. No streams. Archetype `event_tables`. No vintages.

## Records

- `payload_kind` is `row`. The payload holds `week` (the Thursday that ends the chart week, the payload's `displayChart.date`), `chart` (`songs`, `albums` or `artists`), `rank`, `name`, `artist` (the credited artists, comma-separated; empty on the artists chart) and `uri` (the Spotify URI of the track, album or artist).
- Songs are the block with alias `REGIONAL_GLOBAL_WEEKLY` (`trackMetadata.trackName`, `trackUri`), albums `ALBUM_GLOBAL_WEEKLY` (`albumMetadata`), artists `ARTIST_GLOBAL_WEEKLY` (`artistMetadata`). A block with another alias is another chart and is not read.
- `logical_key` is `week|chart|rank`. `vintage_key` is `1`. `native_order` is the week. `record_id` is `spotify-charts-weekly:<logical_key>:1`.
- `SPEC` declares `form: "table"` and `versions: null`: a later copy of a week and chart already opened adds nothing, even when its names differ.
- `SPEC.shape` is `values`; the public URL (`provenance.url`) is the Wayback copy.

## Available-at

A chart week and chart opens at the first copy that shows it: `copy_time` of the copy's Raw capture URL, the capture the Archive served (it answers some requests with a later capture). Precision `exact`, basis `exact_payload_capture`. Each chart is tracked on its own, so a copy that shows this week's songs but last week's albums opens the songs, and the next copy that shows this week's albums opens them.

Checked: the copy of 2021-11-10 16:47:54 (the endpoint's first capture) shows the week ending 2021-11-04 (songs #1 Easy On Me, Adele; artists #1 Ed Sheeran), and the three copies of 2021-11-10 18:37 to 2021-11-11 12:07 show the same week. The week ending 2024-03-07 opens at the copy of 2024-03-08 22:05:00 and is still shown on 2024-03-14 22:55:14; the week ending 2026-08-27 opens at 2026-08-28 23:01:36. A week is posted the Friday after its Thursday and shown until the next replaces it.

Never the gate: the week date alone; the time we downloaded a copy; the time we asked the Archive for; a second copy of a week and chart already opened.

## Selection and Raw captures

- `start_week` and `end_week` are Thursdays; the Adapter reads them once and raises when one is missing or not a Thursday. Every Thursday from one to the other is expected, for each of the three charts.
- `listing` (written by `acquire`) names the Archive's listing of the endpoint; `copies` lists the copies, each `wayback/<served>/charts.json` with its saved headers (`charts.json.headers.json`); `unserved` lists captures the Archive would not serve whole.
- `acquire` saves the Archive's listing of the endpoint from `start_week` to 14 days after `end_week` (`wayback/cdx-charts-<from>-<to>.json`) and the first capture of each new content through `wayback.capture_copy`, with the listing's digest and a check that the body ends with `}`. The Archive stores these responses gzip-encoded and sends them so; the CDX digest is the SHA-1 of those bytes, which the copy keeps, and `read_copy` decodes them.
- The backfill selection is `start_week` 2021-11-04 to `end_week` 2026-08-27: about 600 copies (608 status-200 captures, 600 contents).
- `SAMPLE` is the weeks ending 2021-11-04 and 2021-11-11: the endpoint's first four copies (2021-11-10 and 11), which all show 2021-11-04. The next capture is 2022-01-04, so 2021-11-11 is a Gap for each chart.

## License and use

- `license_tag` is `spotify:public-charts:wayback-only` on every Record.
- The bytes are Wayback copies of Spotify's public charts response. Spotify's terms govern use of Spotify's service. This repository keeps the copies for internal research and does not grant a license Spotify did not.
- Internal use: decision list v1 has no Table B row for `spotify-charts-weekly`, so the seven uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are not marked allowed.
- Obligations: keep each row's capture URL; do not add streams; do not treat a later capture of the same week as a new Record.

## Gaps and limits

- `chart_not_captured:<week>|<chart>`: a selected week whose chart no copy shows. The 608 status-200 captures of 2021-11 to 2026-08 fall in about 196 of the 252 chart weeks, so about 56 weeks are Gaps, three each. The sample's Gaps are the three charts of 2021-11-11.
- `rank_missing:<week>|<chart>|<rank>`: a rank of 1 to 50 missing from a chart a copy shows.
- `copy_unreadable:<why>`: a copy that is not the charts payload (not JSON, a block or field missing, a chart date that is not a Thursday, a repeated rank). `capture_missing`: a listed Raw capture is not on disk. `copy_not_served`: the Archive would not serve a listed capture whole.
- Spotify's dated weekly pages (`spotifycharts.com/regional/global/weekly/...`, 2017 to 2021) and kworb's weekly pages are not routes of this Source; ask before adding them.
