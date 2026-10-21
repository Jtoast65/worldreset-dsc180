# UCDP quarterly events (`ucdp-quarterly`)

Uppsala Conflict Data Program event tables, Archetype `event_tables`.

## Records

One `row` Record per changed event Vintage, with persistent `logical_key=ucdp:{id}`,
provider release as `vintage_key` and numerically padded release order as `native_order`.
Monthly files retain every observation without inferring deletions. Complete annual tables
are compared with snapshot_rows; complete quarterly tables are compared only within one year.
New-year quarterly coverage resets, so it cannot delete the previous year's events.
Partial samples never establish deletions. Whole captures are validated before any row emits.
Payload preserves native fields, typed counts/coordinates, date intervals, source_headline as
`text`, and quality flags; `since` names the release where a value changed. Search is table-form
with exact BM25 over values. Counts use best fatalities once per event in the chosen settling
release; do not sum Vintages or prorate imprecise date intervals. No ISO3 mapping is invented.

## Available-at

Local download/retention times never gate Records. Public evidence is mandatory; otherwise
the Adapter emits historical_availability_unrecovered and no Records for that capture.
The approved monthly bound is the next month's 20th at 23:59:59 Europe/Stockholm (DST-aware),
raised to a later verified public archive time. Annual and quarterly sample times are their
verified Wayback observation times. Provider extraction/release context is at
https://ucdp.uu.se/downloads/ and the Candidate codebook
https://ucdp.uu.se/downloads/candidateged/ucdp-candidate-codebook1.5.pdf .
File dates, event dates, source_date, inferred labels, and local capture sidecars are never
substituted for public evidence. The archive bound proves existence by then, not first upload.
Unrecovered first-print/earlier intervals remain explicit Gaps.

Archive evidence is verified in two forms. The January monthly sample retains its complete
small compressed archive payload and CDX response; the Adapter rechecks its CDX SHA-1,
decompressed full SHA-256 and every selected row. Other samples use a cut manifest: acquisition
first verifies the complete archive payload against CDX and derives the selected native rows;
the manifest records wire/full/cut hashes, public timestamp, origin and event IDs. The Adapter
verifies retained capture checksums, the cut/full hash bindings and the CDX entry. This mirrors
the repository's large-file sample manifest workflow: full large payload membership is checked
during acquisition, not independently recomputed from the compact manifest on every run.
The downloaded full archive inputs used for these samples remain in local ignored data/.

Monthly provider release order and archive observation order can differ. Both retain their
own public bounds; native_order chooses the newest eligible provider Vintage. For complete
tables, non-monotone public evidence emits public_evidence_order_conflict instead of changing
timestamps or inferring deletions across an unsafe comparison.

## Selection and Raw captures

selection.json holds inclusive start_day/end_day and releases. Each release has release,
filename, original_filename, complete, and optional event_ids. Evidence-backed selections also
have archive, naming its timestamp, cdx_filename and either a full archive filename or a
cut_manifest; full_capture_sha256 binds the complete upstream payload. SAMPLE declares tiny
real examples. selection.full.json lists the intended full event window/release range; a
listed release with no verified public archive proof yields a Gap, not a download-time Record.
Supplement that selection with recovered proof before claiming complete historical coverage.

Acquisition uses the original archived bytes when producing a cut manifest, not today's file.
Each small CSV has an origin URL fragment identifying its event_ids and its own digest; proof
manifests name the exact archive URL and full/cut hashes. Local sidecar captured_at records
acquisition only. Full captures, archive inputs and indexes stay under ignored data/; only
small cuts and their evidence are committed. Existing older cuts remain unused provenance;
selection.json identifies exactly which captures this run reads.

Historical formats include shortened GED schemas, ZIP metadata files, Boolean active_year,
January 2024's headerless 49-column table and October 2024's extra index. Native counts stay
unchanged; inconsistent fatality bounds and replacement characters are flagged. Text is NFC
normalized with zero-width spaces/BOM, ASCII controls and outer whitespace removed. Later
date corrections to already-selected IDs are retained even if they move outside the initial
event window, so an older incorrect date cannot stay visible indefinitely.

## License and use

`license_tag`: `ucdp:CC-BY-4.0:attribution`. The provider's current
https://ucdp.uu.se/downloads/ identifies its datasets as CC BY 4.0:
https://creativecommons.org/licenses/by/4.0/ . Internal storage, serving and derived research
are consistent with that license when attributed, license-linked and changes identified.
No endorsement or additional restrictions; no separate AI-training-specific statement was
verified. Ask Xinyue about unclear intended use or historical notices before expanding it.
Do not fetch linked full news articles under this dataset license. Small samples are CSV
subsets (a modification); the provider is UCDP, Uppsala University. Cite Hegre, Croicu, Eck
and Högbladh (2020), doi:10.1177/2053168020935257 for Candidate; Sundberg and Melander (2013)
and each annual release's listed organized-violence publication for GED. Contemporary license
notices for every historical release still need review. Public full-data redistribution is
decided separately by project owners; full data stays out of Git.

## Gaps and limits

invalid_or_missing_capture covers missing/tampered captures, invalid archive evidence, duplicate
IDs, bad CSV/ZIP or unsupported native formats. historical_availability_unrecovered marks an
unproved public interval/first print; without archive proof it suppresses the release entirely.
release_subsampled declares incomplete row coverage. public_evidence_order_conflict blocks an
unsafe whole-table comparison. No complete-coverage frontier or verified first print is
claimed. Monthly/partial captures never infer deletions. The six real samples now all have
public archive evidence; earlier unknown intervals, 2022 rewrites, other releases and original
first prints still require recovery. Passing tests does not turn these Gaps into coverage.
