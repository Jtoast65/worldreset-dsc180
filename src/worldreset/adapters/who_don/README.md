# WHO Disease Outbreak News, Emergency Committee items and DG speeches (`who-don`)

WHO's Disease Outbreak News listing, plus the Emergency Committee and PHEIC items named in the selection, read from WHO's public listing APIs. One Record is one item: its heading, display date, DonId when WHO prints one, UrlName and the WHO page URL. The item body is not in this Source. Archetype `event_tables`. Items are not revised: `vintage_key` stays `1`.

## Records

- `payload_kind` is `notice`. The payload holds `url_name` (WHO's `UrlName`), `don_id` (WHO's `DonId`, or null when the route has none; not unique), `title`, `item_type`, `published` (the UTC display date, `YYYY-MM-DD`) and `who_url`.
- `item_type` is `disease-outbreak-news` (the DON listing), `emergency-committee` (a news item) or `speech` (a Director-General speech).
- `who_url` is `https://www.who.int/emergencies/disease-outbreak-news/item/{url_name}` for a notice, `https://www.who.int/news/item` plus `ItemDefaultUrl` for a news item, and `https://www.who.int/news-room/speeches/item/{url_name}` for a speech (checked 2026-10-29: that speech path returns 200; `/director-general/speeches/detail/{url_name}` returns 404).
- `title` is `OverrideTitle` when that field is non-empty, otherwise `Title`. A non-empty `TitleSuffix` that is not already in that heading is appended. Checked 2026-10-29: on `2026-DON622` the page `h1` is OverrideTitle and the `<title>` is Title; on `2022-DON352` OverrideTitle is empty, so the Record keeps Title (an en-dash) while the `h1` uses a hyphen; on `2020-DON236` TitleSuffix is `(ex-China)` and Title is `Novel Coronavirus – Japan` (the live `h1` has since been rewritten to `COVID-19 - Japan - (ex-China)`).
- `logical_key` is `UrlName`. `vintage_key` is `1`. `native_order` is `None`. `record_id` is `who-don:<UrlName>:1`.
- The catalog declares `form: "table"` and `versions: None`. Filters: `url_name`, `don_id`, `title` (`contains`), `item_type` and `published` (a date).
- `SPEC.shape` is `values`: no body. The public URL is `who_url`, then the capture URL.

## Available-at

The display day D is the UTC date of `PublicationDateAndTime`. Lag is the number of UTC days from D to `DateCreated`'s UTC date. News items have no `DateCreated`. Speeches have one; this Source ignores it. A first capture is the earliest HTTP 200 the Wayback CDX API returns for `who_url` (`limit=1`, which is the earliest). "Near D" means that capture's UTC date is D or the next day.

- No `DateCreated`, or a DON item with lag 0 or less: the end of D (`<day>T23:59:59.999999Z`). Precision `day`, basis `source_declared_time`.
- DON lag 1–7: the earlier of `DateCreated` and the first capture, and not before the end of D. Precision `exact`. Basis `direct_public_time` when the bound is `DateCreated`, otherwise `exact_payload_capture`.
- DON lag over 7, D before 2021-06-01: the end of D. `DateCreated` on these notices falls on a few CMS import days.
- DON lag over 7, D on or after 2021-06-01: the end of D when a capture is near D. Otherwise the earlier of `DateCreated` and the first capture, and the UrlName is listed in the run's extras under `recreated_not_on_display_day` (a limit, not a Gap).
- A news item or speech: the end of D. A PHEIC start or end (a UrlName in the selection's `pheic_url_names`) stays there only when the first capture is near D; otherwise it opens at that capture instant and the UrlName is listed under `pheic_opened_at_first_capture`.

Checked against the DON listing of 3,201 notices (same request as `acquire.py`, ordered by `PublicationDateAndTime`, 2026-10-29): 284 with lag 0 or less, 4 with lag 1–7 (`cholera-togo` lag 6, `2022-DON409` lag 2, `2026-DON602` lag 1, `2026-DON603` lag 1), 2,911 with lag over 7 and a display day before 2021-06-01, 2 with lag over 7 and a later display day (`2022-DON352` lag 372, `2024-DON514` lag 235). No notice lacked `DateCreated`. Among the pre-June-2021 notices, `DateCreated` clusters on 2021-07-04 (2,013), 2021-06-03 (475), 2024-05-21 (100), 2024-05-20 (90) and 2022-07-28 (61). Every `UrlName` in that listing was unique. `DonId` is not: `2019DON` names 27 items. The one pair this Source collapses is `2020-DON286` (below).

The migration rule is evidenced by an old URL, not by `DateCreated`. `2019-DON113` (display 2019-01-04, not in the sample) has current-URL first capture `20211031062627`. Its pre-migration URL `https://www.who.int/csr/don/04-january-2019-ebola-drc/en/` was first captured `20190116184319` (2019-01-16 18:43:19 UTC), reconfirmed 2026-10-29. The listing does not carry that URL, so the Adapter cannot gate on it and the Record would open at the end of the display day, twelve days before that capture. No `csr/don` URL was found for the sample's `2020-DON286` notice (CDX prefix queries for `08-july-2020` and `09-july-2020` returned no row, and the live page has no `csr/don` link). Its current URL was first captured `20240731190416`.

The sample, captured 2026-10-29:

- `influenza-a(h1n2)-variant-virus-brazil` (DonId `2020-DON286`, the earlier row). Display `2020-07-08T22:00:00Z`, `DateCreated` `2021-03-01T18:06:57Z`, lag over 7 before June 2021. Opens at the end of 2020-07-08.
- `2020-DON286` (the later row of the same DonId). Display `2020-07-09T18:00:00Z`. Same native identity as the row above, so it is a duplicate copy, not a Record. The run's `duplicate_copies` is 1.
- `2024-DON514` (lag 235, re-created). Display `2024-04-19T18:00:00Z`, `DateCreated` `2024-12-10T09:25:14Z`. First capture `20240419210908` (2024-04-19 21:09:08 UTC), on D, after the display time. Opens at the end of 2024-04-19.
- `2026-DON602` (lag 1). Display `2026-05-16T22:00:00Z`, `DateCreated` `2026-05-17T09:35:15Z`. First capture `20260517103121` (2026-05-17 10:31:21 UTC), later than `DateCreated`. Opens at `DateCreated`.
- The Ebola DRC PHEIC declaration (news). Display `2019-07-17T17:00:00Z`. First capture `20201021040703` (2020-10-21 04:07:03 UTC), not near D. Opens at that capture. Listed under `pheic_opened_at_first_capture`.
- The 5 September 2025 briefing (speech). Display `2025-09-05T16:30:13Z`. First capture `20250905173038` (2025-09-05 17:30:38 UTC), on D. Opens at the end of 2025-09-05. `DateCreated` on the speeches API is ignored.

Never the gate: `LastModified`; `PublicationDate`; WorldReset's capture time; `DateCreated` on a news item or a speech; `DateCreated` when lag is 0 or less, or when lag is over 7 and D is before 2021-06-01.

## Selection and Raw captures

- `acquire(raw_root, selection)` reads `start_day` and `end_day` (inclusive UTC display days) and optional `page_size` (1–100, default 100). Disease Outbreak News is every notice in that range unless `don_url_names` is set. News items and speeches are fetched only when `news_url_names` or `speech_url_names` is set (the hand-checked list; not the whole corpus). `pheic_url_names` names the PHEIC starts and ends, whose time rule is above.
- Listings: `https://www.who.int/api/news/diseaseoutbreaknews`, `https://www.who.int/api/news/newsitems` and `https://www.who.int/api/news/speeches`, with `$orderby=PublicationDateAndTime` and `$skip` advancing by the page size until a short page. Files are `don/page-<skip>.json`, `newsitems/page-<skip>.json` and `speeches/page-<skip>.json`. The speech request does not select `Content`.
- After the pages, each item's earliest CDX row is saved as `cdx/<url_name>.json` (timestamp and status only). A lookup Wayback refuses is retried with a doubling wait and is not saved until it returns, so a later run can resume. An existing file is reused.
- `WhoDonAdapter` reads `captures` (`route`, `filename`, and `url_name` on a CDX row) and `pheic_url_names`. `RunRecorder.load` checks each file. A route other than `don`, `newsitems`, `speeches` or `cdx` raises `ValueError`.
- Emergency Committee and PHEIC items were found by a case-insensitive match of `Emergency Committee`, `public health emergency of international concern` or `determined a public health emergency` over the news and speeches listings, then checked by hand. The regex is how they were found. The selection's UrlName list is what the Adapter keeps. The 5 September 2025 briefing does not match the regex; it is included because the determination is on that page.
- Checked 2026-10-29 for the window 2017-01-01..2026-08-31. Each of these has a Record when that UrlName is in the capture: Ebola DRC start `2019-07-17` and end `2020-06-26` (`final-statement-on-the-8th-meeting-of-the-international-health-regulations`); COVID start `2020-01-30` and end `2023-05-05`; mpox 2022 start `2022-07-23` and end `2023-05-11`; mpox 2024 start `2024-08-14` and end `2025-09-05` (the briefing above; the meeting report of `2025-10-30` only records that decision); Bundibugyo Ebola start `2026-05-17` (`epidemic-of-ebola-disease-in-the-democratic-republic-of-the-congo-and-uganda-determined-a-public-health-emergency-of-international-concern`). Polio's PHEIC began `2014-05-05`, before the window. The forty-fifth meeting, published `2026-08-25`, still continues it, so the window has no polio start or end.
- `SAMPLE` is the six rows above (five Records). Captured 2026-10-29T15:00:35Z through 2026-10-29T15:00:57Z into `samples/who-don/`. A backfill is the same call with a wider range, no `don_url_names`, and the news and speech UrlNames for that range (2017-01-01..2026-08-31 is the server window; the DON listing itself runs from 1996-01-22). Checked 2026-10-29: a date filter plus `$skip=100` on 2017–2018 returned the 101st notice.

## License and use

- `license_tag` is `who:website-terms-of-use:acknowledge-WHO-per-item` on every Record. It names WHO's website terms of use, and the obligation to acknowledge WHO and cite the item URL.
- Terms: [Terms of use of the WHO website](https://www.who.int/about/policies/terms-of-use), read 2026-10-29. Extracts may be reviewed, reproduced or translated for research or private study, not for sale or for use with commercial purposes. Any use is to acknowledge WHO as the source and cite the article URL. Reproduction of substantial portions, or any use other than educational or other non-commercial purposes, needs WHO's explicit prior written authorization.
- This Source keeps listing fields and `who_url`. It does not keep the item body. The 2022 Disease Outbreak News annual compendium is published under CC BY-NC-SA 3.0 IGO; this Source does not read that PDF, so that licence is not this tag. A CDX file is a Wayback timestamp and status, not WHO text.
- Internal use: decision list v1 has no Table B row for `who-don`, so the seven uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are not marked allowed. The website terms allow extracts for research or private study, with the acknowledgement above, and not for sale or commercial purposes.
- Obligations on that use: acknowledge WHO and keep `who_url` with every item; do not imply that WHO endorses WorldReset; do not use the WHO emblem. Uses beyond educational or other non-commercial purposes need written authorization.

## Gaps and limits

- `missing_file`: the selection names a file `RunRecorder.load` cannot open (`OSError`, including a missing file). The synthetic test covers this. The sample's files are present, so that run has no Gap.
- `bad_capture`: the file opens but is not the listing or CDX JSON (`ValueError` or `TypeError` around the load: not JSON, a sidecar mismatch, or no `value` list).
- An item missing `UrlName`, `Title` or `PublicationDateAndTime` raises. It is not a Gap.
- `pheic_opened_at_first_capture` and `recreated_not_on_display_day` are lists of UrlNames on the Adapter-run Manifest, not Gaps. The sample lists the Ebola DRC declaration in the first. Its re-created notice (`2024-DON514`) was captured on the display day, so the second list is absent.
- The migration rule opens the kept `2020-DON286` row at the end of 2020-07-08. The first capture found of its current URL is 2024-07-31, and no pre-migration URL was found for it. The `2019-DON113` old-URL capture above is the evidence for the rule. The Adapter does not move that bound.
- Bundibugyo's second meeting, published `2026-08-28`, says the PHEIC continues, so there is no end Record before `2026-08-31`. Polio has no start or end inside the window (above).
- The later `2020-DON286` row is one duplicate copy. Other shared DonIds, including the 27 items named `2019DON`, stay separate Records because their UrlNames differ.
- The sample is these items, not a contiguous window of every item in the range, so the run states no complete-coverage frontier.
