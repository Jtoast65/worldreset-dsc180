# CDC measles cumulative case counter (`cdc-measles-counter`)

## Records

One Record is the national cumulative measles count in one CDC page version, keyed by
reporting year and page update day. It is **not** a state count, outbreak count, weekly
rash-onset observation, or a retrospective annual table row. The logical key is the reporting
year; each update day is a Vintage. Counts may decrease. First prints remain queryable.

The table exposes `reporting_year`, `cumulative_cases` (people/cases, not outbreaks), `as_of`
(the reporting cutoff), `updated_on`, and the exact `capture_url`. `extractor` identifies the
versioned parser, and `unit` is `cases`. Four extractors cover:

- 2017–2018: the Year/Cases table's current-year row, bound to its starred cutoff footnote;
  the narrative, when present, must agree. Older annual rows are not emitted.
- 2019: “From January 1 to … individual cases of measles … confirmed”.
- 2020–2024: “As of … there have been … confirmed cases” or “a total of … measles cases”.
- 2025 onward: “As of … confirmed* measles cases”. The national total is used, including
  visitors when CDC includes them; a following jurisdiction-only subtotal is not substituted.

Each parser ignores scripts and external chart modules. Unknown or ambiguous layouts fail
closed. Byte-identical adjacent CDX entries collapse; nonadjacent A/B/A remains discoverable.
Different HTML bytes with the same year/update/count/cutoff collapse as copies of the same
Record. Conflicting values under one year/update day are all withheld, because the page supplies
no separate update day for the rewrite. A later, explicitly dated correction is a new Vintage.

## Available-at

The approved rule is **23:59:59.999999 on the page's update day in America/New_York**,
converted to UTC. Precision is `day`, basis `source_declared_time`. The page must come from
an exact `id_` Wayback capture on or after that day **in New York**, whose bytes have the SHA-1
Base32 digest in the retained CDX listing. SHA-256 and length also verify every local capture.
The timestamp, original CDC URL, request URL, final URL, HTTP status and CDX query range are
checked before parsing. Redirects, including a replay redirected to a nearby capture, are refused.

Read “Updated on” or the older “Page last updated” field. CDC's explicit `cdc:last_updated`
property represents the older template's update field when no visible update label exists;
if multiple update fields disagree the page is a Gap. Never use `last_reviewed`,
`og:updated_time`, the “As of” date, download time, or a later capture time as the gate.
A same-day capture still opens at day-end, as the approved Source rule specifies.

For example, the [2019-06-01 archived page](https://web.archive.org/web/20190601182201id_/https://www.cdc.gov/measles/cases-outbreaks.html)
reports 940 cases through May 24, with `cdc:last_updated` May 27: it opens at
**2019-05-28T03:59:59.999999Z**. The [June 10 page](https://web.archive.org/web/20190610171734id_/https://www.cdc.gov/measles/cases-outbreaks.html)
is a later Vintage, not a replacement of the retained May 27 first print. Winter day-end is
04:59:59.999999Z on the next UTC day; summer day-end is 03:59:59.999999Z.

A Question must name its update and counting rule. To read first prints across updates, use
`versions: "all"`; `versions: "latest"` returns only the newest visible update for the year.
With `versions: "all"`, filtering by `updated_on` selects that Vintage. A sample historical query is:

```json
{"context":{"as_of":"2019-06-11T04:00:00Z"},"source":"cdc-measles-counter",
 "filters":{"reporting_year":2019},"versions":"all"}
```

## Selection and Raw captures

Acquisition discovers capture timestamps itself; no prebuilt full capture list is needed.
`selection.full.json` selects update days 2017-01-01 through 2026-08-31 and permits supporting
captures through 2026-09-30. This explicit lookahead can recover late evidence but never emits
September updates. Extending `capture_end` can recover additional evidence in a new raw root.
The two measles paths, old `cases-outbreaks.html` and new `data-research/index.html`, are queried
for each calendar-year slice. Both HTTP/HTTPS and www/non-www original variants returned by
CDX are checked against the exact allowed CDC path.

```bash
uv run python scripts/acquire-samples.py --source cdc-measles-counter \
  --selection src/worldreset/adapters/cdc_measles_counter/selection.full.json \
  --raw-root data/raw/full
uv run python scripts/run-adapter.py --source cdc-measles-counter \
  --raw-root data/raw/full/cdc-measles-counter
uv run python scripts/build-mini-world.py --data-root /tmp/measles-mini-world
```

CDX requests use `https://web.archive.org/cdx/search/cdx?url=...`, JSON output, bounded dates,
and `showResumeKey=true`. Resume keys are followed; **no server-side digest collapse or status
filter** removes evidence. Store each response unchanged in `cdx/`. For adjacent equal digest
runs, fetch the first candidate as `https://web.archive.org/web/<timestamp>id_/<original>`;
keep bytes in `pages/`, HTTP status and selected response headers in `.response.json`, and
checksum/acquisition sidecars for both. Failed proofs are Gaps, not silently repaired with
another capture. All evidence read by the Adapter is listed in its Manifest.

Requests are sequential, paced at least one second apart, with five retries for transport
errors, 429 and 5xx: waits double from 2 seconds to 60, honor `Retry-After` up to 300 seconds,
and retain completed captures across reruns. `--contact-email` optionally sets a User-Agent;
it is not stored. Permanent errors are retained for diagnosis. Exhausted transient failures
remain missing and are retried on rerun. `acquisition-report.json` lists failures; it is an
operational report, never availability evidence. Use a new raw root to refresh a CDX census.

The full selection also retains CDX listings for the requested H5 situation page, H5 CSV and
weekly measles JSON as **inventory only**. They cannot create measles Records or inflate
measles coverage. H5 from 2025 belongs to FluView's novel-influenza section and requires its
own approved product/time rule. Weekly rash-onset JSON is excluded from v1: it is a separate
revised series with reported Wayback coverage beginning in January 2025. H5 module bytes
would require their own archive proof, never a parent-page replay. No live module is loaded.

The committed sample is eight complete, unmodified page captures and eight exact-timestamp
CDX listings, plus their response captures and sidecars. It exercises all four parsers and
two 2019 Vintages: seven Records, one real digest mismatch Gap, and one explicit sample-range
Gap. It is a subset, not a claimed historical backfill. Synthetic tests cover a true same-cutoff
correction, DST, conflicts, missing evidence and a full-shaped date-range acquisition.

## License and use

Records carry `cdc-us-government:public-domain:attribution-no-endorsement`. The scope is CDC's
own national numerical counter. [CDC's Use of Agency Materials](https://www.cdc.gov/other/agencymaterials.html)
(read 2026-10-22) permits reuse of public-domain agency material, with attribution,
non-endorsement, faithful content, and notice that it is available free from CDC. This tag
does not extend to third-party images, credited third-party content, or CDC logos. Those are
not Record fields. Archived HTML is retained as evidence, not presented as an agency-branded UI.

For these federal numerical data, all seven internal uses in DATA-LICENSES.md are supported:
server retention, agent retrieval, closed-API model reading, local model reading, training and
evaluation, group sharing, and safeguarded hosted runs. Preserve CDC attribution, the capture
URL, the historical update date, and the free-availability/non-endorsement notice carried in
provenance. Do not present a historical count as current advice. Public redistribution remains
a separate project-owner decision; the tag is fixed by this Source's scope, not a selection field.

## Gaps and limits

- `invalid_cdx_row`, `invalid_timestamp`, `invalid_origin`, `cdx_origin_mismatch`,
  `cdx_row_outside_query`: one CDX row is unusable; other rows are still processed. CDX
  canonicalization can return malformed original URLs; never fetch these.
- `invalid_or_missing_cdx`, `invalid_cdx_listing`, `cdx_resume_loop`, `cdx_page_limit`: discovery
  could not establish the selected listing/range. A missing page is `invalid_or_missing_page`.
- `archive_http_status`, `archive_not_html`, `archive_redirect_or_wrong_origin`,
  `response_proof_mismatch`, `cdx_digest_mismatch`: archive evidence is unusable.
- `missing_or_conflicting_update_day`, `invalid_page_date`, `capture_before_update_day`,
  `cutoff_after_update`: the time rule cannot be established.
- `unparsed_2017_2018_table`, `ambiguous_table_cutoff`, `table_narrative_conflict`,
  `unparsed_2019_narrative`, `unparsed_2020_2024_as_of`, `unparsed_2025_onward_confirmed`,
  `invalid_case_count`, `invalid_html_encoding`, `unsupported_page_era`, `not_measles_page`,
  `soft_redirect`, `soft_404`: unsupported or unreliable page content.
- `conflicting_native_identity`: different count/cutoff payloads share the year/update day.
- `no_verified_capture_in_week`: no usable proof in that Monday–Sunday interval, clipped to
  the requested window. It describes archive coverage, not an assumed release frequency.
  The sampled 2017–2018 pages explicitly say monthly; later schedules also changed.
- `capture_selection_subsampled`: sample capture lists do not cover the whole declared window.

Gaps carry the affected query interval, capture day, or known update day. Excluded inventory
failures appear in Manifest extras and do not create false measles Gaps. Missing archive weeks
are never filled with later counts. A CDX census cannot prove every CDC publication was
archived, so no run claims a complete-coverage frontier. The source-sheet capture-week counts
are planning context, not verified coverage assertions of this Adapter.

The 2026-06-01T20:06:29 replay in the sample returns SHA-1 Base32
`Z53WEBNFXTXX3D744WUYVSGGU4PFVPYG`, whereas its CDX row declares
`PR6VLPMT5C37WC6D7K7TROL3MZSFI4XY`. It therefore emits **no** Record, even though its
HTML contains a plausible count and date. Retaining both witnesses makes this failure auditable.
