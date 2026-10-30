# Rotten Tomatoes scores (`rotten-tomatoes-scores`)

Tomatometer and audience scores from Wayback copies of Rotten Tomatoes film pages. One Record is one page state: the scores extracted together. Critics' quotes and the consensus line stay in the Raw capture. Archetype `web_page_snapshots`. Versions replace, named by `since`. The live site is not a route.

## Records

- `payload_kind` is `score`. The payload holds `path` (the film's Rotten Tomatoes path), `title`, `tomatometer`, `review_count`, `audience_score`, `audience_count`, `certified`, `audience_verified` and `since`.
- `logical_key` is the path. Aliases in the selection map to that path. `vintage_key` and `native_order` are the capture time. `record_id` is `rotten-tomatoes-scores:<path>:<capture time>`.
- A new Record is written only when the extracted scores differ from the previous usable capture of that film. Two captures with the same scores are one version.
- The catalog declares `form: "table"`, `versions: "replace"` and `version_fields: ["since"]`. The score at a time is the latest version whose capture is at or before that time.
- `SPEC.shape` is `values`. The public URL is the Wayback capture URL.

## Available-at

`available_at` is the Wayback capture time of the page the scores were extracted from. Precision `exact`, basis `exact_payload_capture`.

Three extractors, and a page that matches none is rejected:

- 2017: plain HTML `meter-value` percents. The first is the Tomatometer, the next is the audience score. `Reviews Counted:` is the review count.
- 2023: a `<score-board>` tag (`tomatometerscore`, `audiencescore`, `tomatometerstate`, `audiencestate`) plus `ratingCount` in the page JSON.
- 2025: `<media-scorecard>` or `criticsScore` / `audienceScore`. `Popcornmeter` together with `verified` sets `audience_verified`.

Checked 2026-10-29 on `m/oppenheimer_2023`. The capture `20230721030529` (`2023-07-21 03:05:29Z`) has Tomatometer 93, `certified-fresh`, 215 reviews, and no audience score. The capture `20230901142805` (`2023-09-01 14:28:05Z`) still has Tomatometer 93 and adds audience score 91 (`audiencestate` `upright`, not verified) with 460 reviews.

Never the gate: today's page on rottentomatoes.com; the closest capture to a question's instant; a capture whose extracted scores match the previous one; WorldReset's download time.

## Selection and Raw captures

- `acquire(raw_root, selection)` reads `films` (`path`, optional `aliases`) and `captures` (`path`, `filename`, `captured_at`, `url`). It saves each URL, gunzipping Wayback `id_` bytes, one request every few seconds, and retries a refused lookup. An existing file is kept. The film list is selection data. The full list of Kalshi Rotten Tomatoes markets and US weekend box-office number ones is not fetched here; it goes to review before a backfill.
- The Adapter reads those captures. A missing file is a Gap. A redirect, bot wall, soft 404 or unknown layout is counted under `rejected_captures` and is not a Gap. A selected film with no usable capture in the run is a Gap (`no_usable_capture`).
- `SAMPLE` is the two Oppenheimer captures above. They are not every capture of the film, so the run states no complete-coverage frontier.

## License and use

- `license_tag` is `fandango:rottentomatoes-terms:wayback-only-no-training` on every Record.
- Rotten Tomatoes is a Fandango company. Its terms bar scraping the live site and bar using the content to train models (read 2026-10-29 at the Rotten Tomatoes terms of use). This Source reads Wayback copies only.
- Internal use: decision list v1 has no Table B row for `rotten-tomatoes-scores`, so the seven uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are not marked allowed.
- Obligations: do not fetch rottentomatoes.com itself; keep the Wayback URL on every score; do not put critics' quotes or the consensus line into Records; do not train on these pages.

## Gaps and limits

- `snapshot_invalid`: a named file cannot be opened.
- `no_usable_capture`: a selected film has no extracted score in this run. A rejected page is counted in `rejected_captures` instead, by reason (`bot_wall`, `soft_404`, `redirect`, `unknown_layout`).
- `audience_count` is null when the page does not print a separate audience rating count. The 2023 era's `audiencestate` is stored only as `audience_verified`.
- The sample is two captures of one film, not the film list.
