# CDC NNDSS weekly tables (`cdc-nndss-weekly`)

## Records

One Source for CDC's weekly provisional notifiable disease tables. Historical 2017–2021
per-year Socrata tables and `x9gk-5huc` from 2022 are acquisition routes for the same product.
A Record is one disease × reporting area × MMWR year × MMWR week, at its evidenced publication
Vintage. Counts remain **provisional**, even when an annual finalized total later exists.
Weekly rows are presented as originally published, not a current reconstruction of prior weeks;
known exceptions are withheld below. Quarterly tuberculosis Table III and annual tables are
outside this Source. National, regional, state and territorial rows overlap: do not sum them.

The schema crosswalk uses retained **display labels**, not truncated Socrata field names.
It supports five wide-year schemas, the early national disease-row tables, and the long schema:
`m1` → current week, `m3` → cumulative YTD, `m4` → prior-year cumulative YTD, `m2` → 52-week maximum.
Early national Table I has neither a 52-week maximum nor comparable prior-year YTD; its prior
annual totals and five-year averages are not substituted. Missing metrics are null with
`not_in_schema`. The original schema ID/layout and metric-to-column mapping remain in payloads.

Field meanings:

| Field | Meaning |
|---|---|
| `disease` | Lowercase normalized native label; footnote marks removed; `Idigenousis` corrected to `indigenous`; measles imported, indigenous and total remain distinct |
| `area` | Normalized reporting area; punctuation/case and documented regional abbreviations reconciled; `US RESIDENTS` = `U.S. Residents`; historical `UNITED STATES` remains distinct |
| `year`, `mmwr_week` | CDC reporting period, using Sunday-start MMWR weeks rather than ISO weeks |
| `week_ending` | Observed Saturday, never a visibility gate |
| `current_week` | Provisional cases reported for this week |
| `cumulative_ytd` | Current MMWR-year cumulative count |
| `prior_year_ytd` | Comparable prior-year cumulative count, not finalized annual total |
| `maximum_52_weeks` | Maximum reported count in the preceding 52 weeks |
| `flags` | Original per-metric missing/status flags; `missing` if absent without explanation; `not_in_schema` if the table has no such metric |
| `provisional` | Always true |
| `original_schema`, `native_columns` | Original layout/year/dataset and the retained crosswalk back to its fields |
| `native_area`, `native_disease` | Pre-normalization labels (wide diseases come from column labels) |
| `publication_day`, `publication_rule` | Evidenced date and the rule that binds availability |

Flags `U` (unavailable), `N` (not reportable), `NN` (not nationally notifiable), `NP` (not
published), `NC` (not calculated), legacy `NA` (not available), and `-` (no reported cases) are
kept. A flagged missing value is **not zero**. Numeric `36.0` becomes integer 36; fractional,
negative and malformed counts become row-level Gaps. A numeric value accompanied by a long-schema
`-` flag retains that flag; it is a placeholder for duplicate comparison, not a missing count.

Duplicates are compared on normalized identity, four values and meaningful flags. The two
identical national week-2 rows in `kpbd-vsd5` collapse; the matching long-schema malaria row also
collapses despite its different flag placeholders. All captures stay in the Manifest. Conflicting
copies of a native identity/date become Gaps; neither arbitrary row order nor current API update
timestamps select a winner. One representative payload retains its native schema; all alternative
copies remain in Raw. Separate reporting weeks stay separate logical keys; a query should name
year and week. Different evidenced publication dates are separate Vintages, never overwrites.

## Available-at

End of the actual publication day in `America/New_York`, using each release's own evidence:

- **2017:** the matching MMWR `mm66WWmd.htm` page's `article:published_time`. Verify the page's
  week-ending date and MMWR week. Do not substitute `cdc:first_published` (which can describe a
  later site migration), last-updated or last-reviewed dates. Missing publication metadata is a Gap.
- **2018–2024:** the matching CDC Stacks page's `citation_publication_date`. Its title and linked
  PDF must name the same MMWR week/year; the PDF must cover the disease. Reject a citation date
  earlier than week end plus three days as implausible. This is an evidence check, **not** a rule
  that assigns every release a three-day delay. The sample's 2024 week-49 pertussis release is
  December 13, so it opens at **2024-12-14T04:59:59.999999Z**.
- **2025 onward:** the linked PDF's timezone-bearing `CreationDate`, converted to New York,
  plus **one calendar day**, then local day-end. This is the specified source-specific release
  rule, labelled `day / source_declared_time`, with `publication_rule=pdf_creation_local_day_plus_one`.
  Stacks citation dates in this era can be the observed week-ending day and are not used as release
  dates. The sample PDF was created **2025-01-09T21:21:15Z**, establishing January 10 under this rule:
  **2025-01-11T04:59:59.999999Z**. A missing timezone fails closed.

Each Record links its data, schema and publication captures. Capture checksums, requested/final
URLs and HTTP status are checked before parsing. PDF and page periods must agree. A publication
day after either evidence capture is rejected. Multiple matching witnesses use the latest day,
never the earliest contradictory citation. The parser checks disease headings, including nested
PDF headings; a disease name appearing only in an unrelated footnote is not sufficient.

Never use week end, `rowsUpdatedAt`, download time or week-end-plus-N to fill missing release
evidence. Late releases can appear out of week order; each keeps its own date. MMWR 2020 week 53
ends January 2, 2021; MMWR 2025 week 1 ends January 4, 2025. DST uses zoneinfo, not a fixed offset.
No forward fill or interpolation. The tests check exact times and invisibility one microsecond
before availability for all three evidence routes.

For the sample historical query, name `source: "cdc-nndss-weekly"` and
`filters: {"disease":"pertussis", "area":"US RESIDENTS", "year":2024, "mmwr_week":49}`
at `as_of: "2024-12-14T05:00:00Z"`. It returns one row: current week 533.
Use `versions: "all"` and an explicit `publication_day` when asking for a particular first print.
Do not treat a missing first print as today's corrected value.

## Selection and Raw captures

The declared full selection is `selection.full.json`: `2017-01-01` through `2026-08-31`.
The range selects MMWR weeks ending in that interval; only Records whose publication day is also
in the interval are emitted. Releases after the end remain outside the replay window.

```bash
uv run python scripts/acquire-samples.py --source cdc-nndss-weekly \
  --selection src/worldreset/adapters/cdc_nndss_weekly/selection.full.json \
  --raw-root data/nndss-full
uv run python scripts/run-adapter.py --source cdc-nndss-weekly \
  --raw-root data/nndss-full/cdc-nndss-weekly
```

Full discovery pages the Socrata catalog for CDC NNDSS table IDs tagged 2017–2021, excluding
quarterly tuberculosis, and uses `x9gk-5huc` for 2022 onward. Each dataset's `/api/views/<id>.json`
provides column labels. `/resource/<id>.json` requests the required fields with year/week filters,
a deterministic year/week/`:id` order and 10,000-row pages through the terminal short page.
All selected diseases and areas are fetched in a full run. Narrow `tables` entries with `weeks`,
`areas` or `diseases` are for samples and produce `selection_subsampled`.

For 2018 onward, Stacks discovery visits the NNDSS collection with volume/year and issue/week
filters, follows `nextPage` through all results, and retains the listings. It retrieves the matching
`https://stacks.cdc.gov/view/cdc/<id>` pages and their linked `cdc_<id>_DS1.pdf` files. The sample
pins a few release URLs to bound acquisition; the full selection needs no hand-built release map.
2017 requests `https://www.cdc.gov/mmwr/volumes/66/wr/mm66WWmd.htm`.

Raw data responses, release HTML/PDFs, listings and HTTP response proofs are immutable captures.
Socrata catalog and schema responses contain unrelated account identifiers: acquisition keeps
explicit field projections, with `#projection=catalog` or `#projection=schema` in their capture
URLs, the original response SHA-256 and a declared projection wrapper. These are **transformed
metadata captures**, not claims to preserve the full original JSON. Data and date evidence bytes
are unmodified. No owner/account names or geocodes are extracted into Records.

The downloader waits one second per attempt, retries 429/5xx and transport errors up to five
times with doubling delays and a capped numeric Retry-After, and reuses validated captures on
reruns. Terminal errors remain retained evidence, not successful data. The operational
`acquisition-report.json` is not publication evidence. Offline replay independently reconstructs
queries and rechecks capture bindings; no generated selection date can override a publication date.

The real sample is **1,508,458 bytes**, 13 Records, 4 collapsed duplicate copies and 10 Gaps.
It covers the wide-year layouts, national-row parser and long-schema route, API decimal spellings,
actual duplicate rows, ordinary Stacks dates and the 2025 PDF rule. The full-shaped acquisition
path is tested offline through Records, including catalog discovery and data pagination. The
complete remote historical backfill has not been run; publishing it on the server follows merge.

## License and use

Tag: `cdc-us-government:public-domain:attribution-no-endorsement`.
[CDC agency materials](https://www.cdc.gov/other/agencymaterials.html), read 2026-10-22, and the
Stacks public-domain designation support these CDC-produced counts and tables. All seven internal
uses are allowed: server storage; search/read by group agents; closed LLM reading; local-model
reading; training/RSI; student/group sharing; and hosted score-only runs. Credit CDC, keep provenance
and accuracy, state that CDC material is freely available on CDC.gov, and imply no CDC or US
Government endorsement. Logos and third-party linked material are not licensed or extracted here.

## Gaps and limits

The sample's 10 Gaps are: 2 `http_status_or_wrong_origin` (the 2017 MMWR response and one national
Stacks response were denied); 6 `publication_evidence_unrecovered` (the affected disease/week
rows and 2019 measles subtypes); 1 `known_revised_week_unrecovered`; and 1 `selection_subsampled`.
Missing evidence never becomes a count or a default publication date. The 2017 path is tested
with synthetic publication metadata; the real sample has no recovered 2017 publication date.

The [CDC notice to data users](https://www.cdc.gov/nndss/infectious-disease/notice-to-data-users.html)
and retained metadata/PDFs identify exceptions to frozen first prints. The 2019 week-52 measles
classification correction and California's 2020 week-29 issue are withheld without original-print
proof. The sample's 2020 week-1 PDF explicitly says measles classifications were updated February
28, 2020: these corrected rows are also withheld rather than attached to the January release.
Its malaria row remains usable. The 2019 PDF provides combined measles counts and directs readers
to week 52 for classification; it cannot witness the API's imported/indigenous rows separately.
We neither sum subtype counts into a new total nor silently replace one definition with another.

Other codes include `unknown_schema`, `ambiguous_schema_crosswalk`, `invalid_row_identity`,
`invalid_count`, `unknown_missing_flag`, `count_with_missing_flag`, `row_outside_selection`,
`capture_origin_mismatch`, `invalid_or_missing_data`, `invalid_or_missing_catalog`,
`invalid_or_missing_stacks_listing`, `invalid_or_missing_release`, `release_week_mismatch`,
`pdf_week_mismatch`, `implausible_publication_day`, `missing_or_ambiguous_pdf_creation_date`,
`missing_or_conflicting_publication_metadata`, `historical_week_data_unrecovered` and
`conflicting_native_identity`. A malformed disease projection does not discard valid neighboring
rows. Missing historical/publication evidence is located to the relevant observed MMWR week;
conflicting dated copies use the known publication day. A failed catalog query retains the full
requested interval as its discovery Gap. No complete-coverage frontier is asserted.
