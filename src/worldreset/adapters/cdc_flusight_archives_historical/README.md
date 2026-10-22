# FluSight historical forecasts (`cdc-flusight-archives-historical`)

## Records

One numeric forecast row from a named contributing model, with original row values and native units.
These are model submissions, not CDC-authored forecasts. The historical Source covers the legacy
ILI and 2021–2023 hospitalization archives; the hub Source covers Hubverse submissions from 2023.
The approved two-Source boundary is retained. Distinct ILI/hospitalization layouts are named by
`product` and `schema`; a further Source split remains a review topic for Xinyue.

Identity includes repository, model, product, native issue label, location, target, horizon,
output type and quantile/bin. Repository identity deliberately prevents an archive copy from
silently replacing the same model's submission in another repository. Cross-repository duplicate
provenance is retained pending a reviewed equivalence mapping. Each changed file contributes a
Vintage; same-commit rename copies collapse. Original rows are retained. Row removals do not yet
emit Tombstones: a historical backfill must establish comparable submission scope first.

## Available-at

Use first-parent default-branch commit times only when retained GitHub API evidence identifies a
verified PGP-signed GitHub forge commit. The real sample uses signed merge commits on the captured
default-branch first-parent chain. Commit timestamps from a client alone are insufficient.
Otherwise use exact payload capture as a conservative upper bound; this does not recover historical
visibility. Never gate on forecast_date, reference_date, filenames, S3 LastModified or page dates.
No repository-specific day fallback has been established; none is fabricated.

Evidence: the commit URLs and verification-only API projections retained with each sample.
[Historical archive](https://github.com/cdcepi/Flusight-forecast-data) and
[Hub](https://github.com/cdcepi/FluSight-forecast-hub) describe the data products.
A signature establishes forge creation, not independently observed push time; this follows the
assignment's forge-created-commit rule and still needs maintainer review for publication.

## Selection and Raw captures

`acquire.py` reads explicit pinned versions and a configurable local full-mirror root. Every
selection carries the requested date range; versions explicitly select recovered forecast files.
`sample-selection.json` names two complete CSV files, per-model license-only metadata projections,
and verification-only commit API projections. Projections remove personal contributor identities;
full unmodified Git objects and API evidence belong under ignored data/, not samples/.

Run from the repository root:
`uv run python scripts/acquire-samples.py --source cdc-flusight-archives-historical`.
The same acquisition accepts a wider explicit versions selection; a complete range discovery and
historical evidence review are required before full backfill. `data/raw/flusight/repos/` contains
full mirrors; inventory JSONL follows first-parent commits and records renames, blob IDs and
committer times. Git objects preserve all reachable file versions and license/metadata revisions.
S3 copies are recovery artifacts and never independently establish historical publication time.

## License and use

`flusight:CC-BY-4.0`: attribution required; retain model, source URL, native license and changes.
`flusight:CC-BY-SA-4.0`: attribution and share-alike obligations apply to adapted material.
`flusight:CC-BY-NC-SA-4.0`: FluSight Network's non-commercial/share-alike terms must be retained.
`flusight:unresolved`: no affirmative model-specific reuse permission established; provenance is
retained, but training, redistribution and broader use require review. Do not infer data rights
from the Hub's software MIT license. Model-specific metadata and license files take precedence.

[Historical reuse guidance](https://github.com/cdcepi/Flusight-forecast-data#data-license-and-reuse),
[Network terms](https://github.com/FluSightNetwork/cdc-flusight-ensemble),
[Hub guidance](https://github.com/cdcepi/FluSight-forecast-hub).
The samples preserve the models' stated CC-BY-4.0 licenses. Their normalized tags
retain the original license string in license captures. Internal storage, evaluation, model access,
training, derived outputs and sharing must follow each model's terms; publication review must
resolve any intended use not clearly covered. This adapter does not itself authorize public release.

## Gaps and limits

The sample is not a full 2017-01-01 through 2026-08-31 backfill and emits `sample_only` for that range.
No complete-coverage frontier is claimed. Seasonal breaks, absent real-time periods, unrecovered
first prints, unsupported XLS/XLSX/Parquet layouts and unknown schemas must become explicit Gaps.
CSV UTF-8 decoding is strict; malformed rows, nonfinite values, conflicting duplicate rows and
untrusted evidence fail the selected file rather than silently repairing it. Original values are
not interpolated. Exhaustive unit, monotonicity and all-model license audits remain backfill work.

### Historical query

The mini-world example queries a real forecast shortly after its signed first-parent commit.
The integration check queries just before and at that instant, then the changed value before and
after its later Vintage. Use `versions="all"` to inspect both. See the end-to-end report under
`data/flusight-validation/` and the handoff report for exact values and successful commands.
