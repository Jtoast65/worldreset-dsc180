# CDC H5 human case counter (`cdc-h5-counter`)

## Records

One Source, `cdc-h5-counter`, with two evidence roles. A `primary_count` Record is
one verified CDC page or CSV-module version containing the native US human case total.
A `supporting_report` Record is the H5-bearing paragraphs from a FluView report's
“Novel Influenza A Virus” section. Supporting reports never supply or supersede a cumulative
count. Animal outbreaks, specimens tested, deaths and non-H5 novel influenza are excluded.

The primary page's early 2024 total is **reported cases since 2022**; later 2024 tables are
**confirmed cases during the 2024 outbreak**. These have separate logical keys. The CSV label
“Cases in the U.S.” lacks an explicit window and case definition in its own bytes: retain
`module_native_total` / `module_cases_in_us`, rather than silently equating it with either table.
The module parser ignores “National Human cases” and “Targeted Human cases”: these are components,
not alternative cumulative totals. Versioned extractors handle the inline total, checked state
summary table, data-bites CSV and FluView novel-influenza paragraphs.

Fields: `evidence_role` distinguishes authority; `route` is page/module/fluview; `cumulative_cases`
is an integer present only for primary counts; `count_window` and `case_definition` preserve
native scope; `updated_on` is the 2024 page date; `first_published` is the FluView date; `vintage`
is the declared date or exact module capture timestamp; `mention` contains supporting text;
`native_label` preserves the CSV label; `extractor` names the parsing version; `value` displays the count with its scope or the supporting text; `capture_url`
locates the exact archived bytes. Provenance binds SHA-256, CDX SHA-1 digest, original URL and
archive timestamp to retained Raw. No person/account fields are extracted.

Use `filters: {"evidence_role": "primary_count", "route": "module"}` for the module series.
For a first print use `versions: "all"` with `filters: {"vintage": "20250218194824"}`;
its count is 68. At
2025-02-21T16:02:42Z the latest module version is 69. Query supporting reports separately,
e.g. `filters: {"route": "fluview", "first_published": "2025-01-31"}`. Different windows are not additive.

## Available-at

The approved split has distinct evidence rules:

- 2024 page: end of `cdc:last_updated` day in `America/New_York`, backed by exact-digest
  archived bytes captured on or after that local day. June 12, 2024 opens at
  **2024-06-13T03:59:59.999999Z**; December 30 opens at **2024-12-31T04:59:59.999999Z**.
  Evidence is `day / source_declared_time`. A later capture does not move that declared date.
- A missing 2024 update date produces `ambiguous_page_availability_interval`, bounded by the
  previous verified page capture and the current capture (selection start if none is known).
  Changes between versions are retained as weaker interval evidence, without inventing a precise
  release time. No Record is emitted for that ambiguous version.
- From 2025, the CSV's first selected same-digest capture establishes availability, with
  `exact / exact_payload_capture`. The sample's 68 opens at **2025-02-18T19:48:24Z**, and 69 at
  **2025-02-21T16:02:42Z**. There is no date in the CSV; a parent HTML date cannot backdate it.
  Later captures of adjacent identical bytes do not create a new Vintage.
- FluView reports beginning in 2025: New York end of `cdc:first_published`, with
  `day / source_declared_time`. January 31, 2025 opens at **2025-02-01T04:59:59.999999Z**.
  A capture preceding that local day is rejected. A known later `cdc:last_updated` fails closed:
  revised wording is not proof of first-publication wording. Conflicting text under the same
  report/date is also a Gap.

`og:updated_time`, review dates, download times and “as of” cutoffs never substitute for these
rules. Every archived response is checked for exact request/final origin, HTTP status, Raw
SHA-256 and CDX digest **before parsing**. Missing/changed proofs cannot create Records.

## Selection and Raw captures

Full selection (no hand-curated capture IDs needed):

```json
{"start":"2017-01-01","end":"2026-08-31"}
```

Discovery begins with the supported H5 era in 2024; earlier requested weeks remain Gaps.
An optional `capture_end` later than `end` allows late archive evidence for declared dates.
Discovery queries each calendar year for:

- `https://www.cdc.gov/bird-flu/situation-summary/index.html`
- from 2025, `https://www.cdc.gov/bird-flu/modules/situation-summary/h5-current-data-bites-text.csv`
- from 2025, `https://www.cdc.gov/fluview/surveillance/<year>-week-*`

Requests use `https://web.archive.org/cdx/search/cdx?url=<url>&from=<start>&to=<end>&output=json`
with pagination (`limit=10000`, `showResumeKey=true`). Retain every returned listing unchanged,
including rejected rows; use no server-side digest collapse. Replays use
`https://web.archive.org/web/<timestamp>id_/<original>`. Adjacent identical digests collapse
per original URL; A/B/A is retained. Redirects break a digest run. Malformed rows become individual
Gaps without discarding the valid remainder of a listing.

`acquire.py` exposes the repository acquisition API and `SAMPLE`. Run the retained full selection with:

```bash
uv run python scripts/acquire-samples.py --source cdc-h5-counter \
  --selection src/worldreset/adapters/cdc_h5_counter/selection.full.json \
  --raw-root data/h5-full
uv run python scripts/run-adapter.py --source cdc-h5-counter \
  --raw-root data/h5-full/cdc-h5-counter
``` All pages,
modules, listings and response metadata have capture sidecars; `acquisition-report.json` is only
an operational report. Requests are paced at one second per attempt, retry 429/5xx/transport
errors up to five times with doubling waits and capped Retry-After, and reuse checksum-verified
captures on reruns. No credentials or contact addresses are written to Raw.

`samples/cdc-h5-counter/` contains six exact capture selections: two page versions (4 and 66),
two valid CSV versions (68 and 69), one rejected CSV replay whose bytes do not match its CDX
digest, and one FluView report. It produces **5 Records and 2 Gaps** (`cdx_digest_mismatch`,
`capture_selection_subsampled`). The full-shaped discovery-to-Records path is tested offline;
the shipped sample is not a completed historical backfill.

## License and use

Tag: `cdc-us-government:public-domain:attribution-no-endorsement`.
[CDC agency materials](https://www.cdc.gov/other/agencymaterials.html), read 2026-10-22:
CDC-produced federal material is public domain unless otherwise indicated. For these CDC counts
and report paragraphs, all seven internal uses are permitted: server storage, agent search/read,
closed LLM reading, local-model reading, training/RSI, student/group sharing, and hosted score-only
runs. Credit CDC, preserve provenance and accuracy, note free availability on CDC's website, and
imply no CDC or US Government endorsement. This does not license logos or third-party content
linked from a report; none is extracted as a Record. Raw HTML is retained solely as evidence.

## Gaps and limits

H5 page captures in the inventory begin June 13, 2024; the module is sparsely archived from
February 2025. Weeks with no verified primary capture become `no_verified_capture_in_week`:
this measures archive coverage, not an assumed weekly publication schedule or zero cases.
FluView cannot fill those primary-count gaps. Post-2024 parent pages are Raw-only because they
load the count module separately. Measles pages and the revised weekly rash-onset JSON belong
to other Sources and are excluded here.

Other stable codes include `invalid_or_missing_cdx`, `invalid_cdx_listing`, `invalid_origin`,
`cdx_origin_mismatch`, `cdx_row_outside_query`, `cdx_resume_loop`, `cdx_page_limit`,
`archive_http_status`, `archive_redirect_or_wrong_origin`, `response_proof_mismatch`,
`cdx_digest_mismatch`, `invalid_or_missing_page`, `soft_404`, `soft_redirect`,
`missing_or_ambiguous_section`, `primary_table_total_mismatch`, `invalid_case_count`,
`missing_or_duplicate_module_total`, `unknown_module_schema`, `invalid_csv_row`,
`capture_before_declared_day`, `ambiguous_page_availability_interval`,
`fluview_revised_since_first_publication`, `no_h5_mention`, and `conflicting_native_identity`.
Gaps carry query, capture-day or declared-day intervals; ambiguous pages retain their real interval.
No complete-coverage frontier is claimed: even a complete CDX census cannot prove every CDC
publication was archived. A rejected first capture in a digest run can leave that version unrecovered;
retained evidence is never relaxed to make the sample or backfill pass.
