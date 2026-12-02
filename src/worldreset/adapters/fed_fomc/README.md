# FOMC statements, Implementation Notes, projections and minutes (`fed-fomc`)

The Federal Open Market Committee's policy documents as the Federal Reserve Board publishes them: each statement, the Implementation Note it links to, the Summary of Economic Projections, the minutes, and for each statement one row with the federal funds target range it sets. Items come from the Board's press-release listing `https://www.federalreserve.gov/json/ne-press.json`, and every page read is one a listed page links to (`/newsevents/pressreleases/20170201a1.htm`, `fomcprojtable20220316.htm`: never built URLs). Archetype `text_documents`.

## Records

- `statement`: the 79 items titled "Federal Reserve issues FOMC statement" (2017-02-01 to 2026-07-29, unscheduled 2020-03-03 10:00, Sunday 2020-03-15 17:00 and 2020-03-23 08:00 included) and the statement of 2019-10-11 11:00 after the unscheduled meeting of 2019-10-04. The items of 2020-03-19 (swap lines) and 2020-03-31 (FIMA repo facility) are not FOMC statements and are not read.
- `implementation_note`: the page each statement links to (`monetaryYYYYMMDDa1.htm`; none on 2019-10-11 or 2020-03-23).
- `sep`: the projection tables and dot plot an "...release economic projections..." item links to (`fomcprojtablYYYYMMDD.htm`, 37 in all); and, 2017-03 to 2020-09, the full projections addendum a minutes page links to (`fomcminutesYYYYMMDDep.htm`), released with the minutes. July 2019 had no projections.
- `minutes`: the page a "Minutes of the Federal Open Market Committee, ..." item links to.
- Every document's payload: `meeting` (the meeting's last day, from the page name; 2019-10-04 for 2019-10-11), `doc_type`, `scheduled` (false for 2019-10-04, 2020-03-03, 2020-03-15, 2020-03-23), `print`, `title`, `released` (the listing time, New York), `url` and `text` (the page's content block to its Last Update line: no navigation, share menu or scripts; table cells separated by " | "). `logical_key` is the page name (`monetary20220615a`), `vintage_key` the print.
- `target_range`: one row per statement. `lower`, `upper` and `range_printed` from the Implementation Note's directive, or from the statement when there is no note (2019-10-11, 2020-03-23); `reserve_rate` and `reserve_rate_name` (IOER up to 2021-06-16, IORB from 2021-07-28, when the Board renamed it) and `on_rrp_rate` from the note; `action` (raise, lower, maintain) from the statement's decision sentence; `change_bp` as the decision prints it ("by 1/2 percentage point"), 0 for "maintain"/"keep", or else the move from the previous statement's range when that statement was read in the same run (`change_bp_from`: `statement` or `previous_statement`). A dissent ("preferred ... to raise the target range ... by 0.5 percentage point", 2022-03-16, 2022-06-15) is never the change. Fractions are read with the U+2011 hyphen the Board prints ("1‑1/2"). `logical_key` `target_range:<meeting>`.
- **Versions** (`versions: "replace"`, `version_fields: ["print"]`): a page the Board changed after release is a new print (`revised_<Last Update day>`); see Available-at.
- Search: documents; a search with `payload_kind="target_range"` lists the rows; `naming` groups them as one measure, "Federal funds target range".

## Available-at

- Every document opens at its listing item's time, read in America/New_York ("6/15/2022 2:00:00 PM"; precision `exact`, basis `direct_public_time`; reference the page read and its SHA-256). A statement page that prints a release time ("For release at 2:00 p.m. EDT") must agree with the listing, or the item is a Gap. Linked pages (notes, projection tables, minutes) open with the item that links them.
- First prints (Xinyue, 2026-11-28): the first print is the earliest Wayback copy taken on the release day (New York) at or after the listing time, or today's page if its "Last Update" is the release day. Today's page, if it says something other than that first print, is a version opening at the end of its Last Update day (precision `day`). With neither, the first print is a Gap and today's page opens at the end of its Last Update day.
- Of the 288 documents of 2017-2026 (read 2026-12-02), 16 were last updated after their release day and need a release-day copy: Implementation Notes of 2017-12-13, 2018-03-21, 2018-06-13, 2018-09-26 and 2019-10-30, the statements of 2018-01-31 and 2019-10-11, minutes of 2018-11-08 and 2021-09-22, and the projection tables of 2020-12-16, 2021-03-17, 2021-06-16, 2021-09-22, 2022-09-21, 2023-06-14 and 2025-09-17.
- A `target_range` row opens at the later of its statement's and note's first prints.
- Never the gate: `fomccalendars.htm` (no Wayback copies of it are read), meeting dates, the listing's own "Last update", or capture times.

## Selection and Raw captures

- `acquire.py` saves the listing under a name of its own (`listing/ne-press-<UTC time>Z.json`), chooses the items as the Adapter does (`chosen_items`), captures each item's page and the pages it links to under `pages/<site path>`, and for a page whose Last Update is not its release day the Wayback listing for that day and the first copy after the listing time (`wayback/<served>/<page>`, through `wayback.py`; `release_day_copies: false` skips this). The Board asks for no contact header.
- The selection's `pages` maps each site path to its `file` and `copy`; `days` (optional) keeps only items released on those days.
- The backfill is `{"start_day": "2017-01-01", "end_day": "2026-08-31"}`: 368 documents and rows.
- The sample (`SAMPLE`, 2.1 MB in `samples/fed-fomc/`, most of it the 1 MB listing): the minutes released 2019-08-21, 2020-03-15 (Sunday 17:00), 2022-05-04 and 2022-06-15 (75 bp, with projections), captured 2026-12-02 with `release_day_copies: false`. All of its pages were last updated on their release day.

## License and use

- `license_tag`: `us-frb:us-government-public-domain:cite-federal-reserve-board`.
- The Board's [website policies](https://www.federalreserve.gov/disclaimer.htm): "Unless otherwise indicated, information on Board's website is in the public domain and may be copied and distributed without permission. Please cite to the Board as the source of the information." Read 2026-12-02.
- All seven internal uses in [DATA-LICENSES.md](../../../../DATA-LICENSES.md) are allowed; cite the Board (each Record keeps its page URL).

## Gaps and limits

- `first_print:last_update_after_release_day_and_no_release_day_copy`, `first_print:copy_not_of_the_release_day`: no first print could be shown; the revised page is still emitted.
- `listing_unavailable`, `page_not_captured`, `page_unavailable`, `page_not_read:<error>`, `printed_release_time_disagrees_with_listing`, `no_sep_page_linked`, `no_minutes_page_linked`, `target_range_not_recognised:<error>`.
- Statements name the voting members, who are public officials acting in office; no other personal data is kept.
- The sample was captured from the cloud, which web.archive.org refuses; the copy and revision rules are checked with pages made from the sample.
