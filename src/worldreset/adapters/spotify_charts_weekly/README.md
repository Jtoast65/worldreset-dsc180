# Spotify weekly charts (`spotify-charts-weekly`)

Global weekly songs, albums and artists from Spotify's public charts payload. One Record is one chart week, one chart and one rank. Streams are not in this Source. Archetype `event_tables`. No vintages.

## Records

- `payload_kind` is `row`. The payload holds `week` (the date in `displayChart.date`), `chart` (`songs`, `albums` or `artists`), `rank`, `name` and `artist`.
- Songs use alias `REGIONAL_GLOBAL_WEEKLY` and `trackMetadata.trackName`. Albums use `ALBUM_GLOBAL_WEEKLY` and `albumMetadata.albumName`. Artists use `ARTIST_GLOBAL_WEEKLY` and `artistMetadata.artistName`. `entityType` is the fallback when the alias is absent.
- `logical_key` is `week|chart|rank`. `vintage_key` is `1`. `native_order` is the week date. `record_id` is `spotify-charts-weekly:<logical_key>:1`.
- `SPEC` declares `form: "table"` and `versions: null`. A later capture of a week already seen adds no Records, even when the names differ.
- `SPEC.shape` is `values`. The public URL is the capture URL.

## Available-at

A chart week opens at the earliest Wayback capture whose payload date is that week. Precision `exact`, basis `exact_payload_capture`. There is no end-of-posting-day rule.

Checked 2026-10-29. Capture `20211110164754` (`2021-11-10 16:47:54Z`) shows week `2021-11-04`: songs rank 1 is Easy On Me, albums rank 1 is `=` , artists rank 1 is Ed Sheeran. Capture `20240314225514` (`2024-03-14 22:55:14Z`) shows a different week, `2024-03-07`, so those rows open then. The split plan counted 625 captures on 525 days; this card does not re-count them.

Ask before adding dated `spotifycharts.com` weekly pages or kworb weekly pages. They are not this Source.

Never the gate: the week date alone; the time WorldReset downloaded a file; a second capture of a week already opened.

## Selection and Raw captures

- `captures` lists `filename`, `captured_at` (the Wayback timestamp, not the sidecar's download time) and `url`. The endpoint is `https://charts-spotify-com-service.spotify.com/public/v0/charts`.
- Optional `weeks` names chart dates that should exist. A listed week with no capture is a Gap.
- `acquire` downloads each URL. `SAMPLE` is the two captures above, with no `weeks` list, so a week that simply is not in those files is not a Gap.
- Wayback `id_` bytes are gunzipped before parsing.

## License and use

- `license_tag` is `spotify:public-charts:wayback-only` on every Record.
- The bytes are Wayback copies of Spotify's public charts response. Spotify's terms govern use of Spotify's service. This repository keeps the copies for internal research and does not grant a license Spotify did not.
- Internal use: decision list v1 has no Table B row for `spotify-charts-weekly`, so the seven uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are not marked allowed.
- Obligations: keep each row's capture URL; do not add streams; do not treat a later capture of the same week as a new Record.

## Gaps and limits

- `chart_not_captured`: a week listed in `weeks` never appears. The synthetic test covers that. The sample lists no weeks, and both files parse, so that run has no Gap.
- `snapshot_invalid`: the file is missing or is not a charts payload. The synthetic test covers a missing file.
- The sample is two weeks, not every week in the range, so the run states no complete-coverage frontier.
- Each chart in these captures has 50 ranks. A rank the payload omits is not a Record and not a Gap.
