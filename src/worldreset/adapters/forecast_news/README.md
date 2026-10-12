# Forecast news archive (`forecast-news`)

News articles from the Hugging Face dataset `shash42/forecast-news`, which packages Common Crawl CC-NEWS captures into one Parquet file per capture day. One Record is one article (title, body, publisher, URL); Archetype `dated_document_stream`.

## Records

- `payload_kind` is always `text`. The payload holds `title`, `text` (the Parquet `content`), `publisher` (the Parquet `source`, a domain), `url`, `authors`, `description`, `claimed_published_on` (the Parquet `date_publish`, content only) and `capture_day` (the Parquet `date`).
- `record_id` is `forecast-news:<id>`; `logical_key` is the Parquet `id`.
- `vintage_key` is always `source-row`: the Source has one version per article and no edit history.
- `native_order` is `None`: no native edit order is documented. `observed_at` is not set.
- The catalog declares `form: "documents"` and `versions: None`; its filters are `publisher`, `claimed_published_on` and `capture_day`.
- `SPEC.shape` reads `text` as plain text; the URL is `url`; `title` is the article's own title, which its dense chunks lead with. Every other field is a value.
- Provenance keeps the Parquet locator and SHA-256, the pinned `dataset_revision` and `acquired_at` (the manifest's download-finish instant).

## Available-at

- Rule (`RULE_VERSION` `capture-day-end-v2`): `available_at = end_of_day(capture_day, "UTC")`, i.e. `<capture_day>T23:59:59.999999Z`.
- Evidence: `AvailabilityEvidence` with precision `day`, basis `source_declared_time`, zone `UTC`, reference `<file>#date=<day>;zone=cc-news-warc-date-utc-day:verified-2026-10-06`.
- When the manifest's `download_finished_utc` is earlier than that day end, it is the tighter proven bound and becomes `available_at`: precision `exact`, basis `exact_payload_capture`, reference the file and manifest SHA-256.
- A `NewsSelection.source_local_zone` (it requires `zone_evidence`) replaces UTC. It exists for a corpus built with another day boundary.
- Replay is exact to the day: an error inside the day is accepted, an early reveal across a day boundary is not.
- Public evidence (checked 2026-10-06 by matching Parquet `url` values to CC-NEWS WARC records around UTC midnights): `date` is the UTC day of the article's own CC-NEWS capture (`WARC-Date`).
  - 2026 sample: 517 of 517 articles from eight WARC segments sit in their UTC capture-day partition. On four segments that straddle a midnight, UTC explains 332 of 332; New York 192, Berlin 142, Kolkata 140.
  - 2017-06: 926 of 926. 2021-03: 1,148 of 1,148.
  - Records captured after midnight in a WARC file started before it sit in their own day (55 of 55 in 2026), so the day is per article, not per file.
- Lateness (2026 sample, 353 pages that state a publication instant): capture follows publication by a median 1.17 h (p90 3.93 h; 98.6% within 24 h), and never precedes it. An estimated 91% of articles open on their UTC publication day and the rest one day late, mostly those published just before UTC midnight (89% in 2017 and 2021). In no period checked did the rule open an article before its stated publication time.
- Never the gate:
  - `date_publish` (`claimed_published_on`): it matches the day of the page's own timestamp for only 282 of 353 articles (80%), and some publishers are off by days. A tested gate using it opened 8 articles about 10.8 h before their stated publication.
  - WorldReset's download time, except as the tighter bound above: it would hide each article until WorldReset downloaded it.

## Selection and Raw captures

- Selection: `NewsSelection(start_day, end_day, source_local_zone=None, zone_evidence=None)`, both days inclusive; one Parquet file is expected per day. `ForecastNewsAdapter` also accepts the `selection.json` form: `start_day` and `end_day` as ISO days, plus the optional `source_local_zone` and `zone_evidence`.
- Under `raw_root` the Adapter reads:
  - `_manifest.json` with `revision`, `download_finished_utc` (ISO instant, UTC) and `files: [{path, sha256, bytes}]`; a file may name its own `url`, and an optional `subsample` lists, under `files: [{path, ...}]`, the day files cut to a sample (as in `samples/forecast-news/`; maintainer tooling writes both);
  - `YYYY/MM/DD/articles_b0000.parquet` for each day, listed in the manifest, with at least the columns `id`, `title`, `source`, `date`, `date_publish`, `url`, `content` (`authors` and `description` are optional).
- Each file's SHA-256 and size are checked against the manifest before parsing (`load_listed_capture`). The Adapter-run Manifest lists each verified file as a Raw capture with the manifest's `download_finished_utc` as its capture time and the file's own `url` or else `https://huggingface.co/datasets/shash42/forecast-news/resolve/<revision>/<path>` as its URL. A cut file must name its own `url` (the dataset file plus `#subsample=<rows>-of-<source rows>,seed=<seed>`), so the dataset's URL is never listed with bytes it does not serve. Its `extras` keep the manifest's SHA-256, the revision, the download-finish time and `RULE_VERSION`.
- To obtain it: this package has no `acquire.py`. Download the day files of [shash42/forecast-news](https://huggingface.co/datasets/shash42/forecast-news) at revision `d0aac8c2f01c20f696806ef1f1c64af68bcdaff8` (2026-09-18), keep the `YYYY/MM/DD/` layout, and write `_manifest.json` with the fields above. The chosen window 2017-01-01..2026-08-31 is 3,346 files (41.32 GiB); 184 days have no file.
- To run without publishing: put the selection in `selection.json` (or pass `--selection`) and run `uv run python scripts/run-adapter.py --source forecast-news --raw-root …`; it prints a summary of the Adapter-run Manifest (counts, Gaps by reason, coverage window, frontier). `scripts/publish-source.py --source forecast-news` publishes the same selection (`--data-root`, `--run-id`, `--mode fresh|merge`), as for any Source.

## Retrieval

- Default: `news-hybrid` (`SPEC.retriever`, since 2026-10-09): exact BM25 fused by reciprocal rank with `dense-qwen3-8b-1024`. It needs an embedding server for queries (`WORLDRESET_EMBEDDER`) and vector segments built at publication (`WORLDRESET_VECTOR_TABLES` or the embedding server). Without them, serve news with exact BM25 through the trusted override `WORLDRESET_RETRIEVERS='{"forecast-news": "exact-bm25"}'`, for the service and for the publication scripts alike; each search Receipt names the override. A hybrid search never falls back to BM25 by itself.
- Chunking: the standard chunker (`sentences-2048-title-v1`): the article's own headline (`payload.title`; none when the article has none), a blank line, then the sentences of the projection text packed up to 2,048 characters, no overlap. This is FutureSim's rule, except that a sentence longer than 2,048 characters is cut where FutureSim keeps it whole.
- Vectors: Qwen3-Embedding-8B, the first 1,024 of its 4,096 components, unit length, fp16. Document vectors are reused from FutureSim's table [shash42/forecast-news-embeddings](https://huggingface.co/datasets/shash42/forecast-news-embeddings) (revision `e2d73d8`, 16,207,764 chunks of 7,911,857 articles, 2023-01-11..2026-08-31), looked up by `article_id` and `chunk_index`. Query vectors come from an embedding server (`WORLDRESET_EMBEDDER`): llama.cpp with a Qwen3-Embedding-8B GGUF on CPU (`--pooling last`), or vLLM. Before one is used, maintainer tooling embeds a sample of matched chunks on it and reports their cosine with the table's vectors; expect about 0.99 or more; a quantised model, another pooling or another input format (such as a missing end-of-text token) can lower it. If the server is down, or a visible month has no vector segment for its model, a hybrid search fails with `retriever_unavailable`; it never falls back to BM25 alone.
- Coverage: an article's vectors are reused only when every chunk text in the table equals ours after whitespace normalisation. An article the table cut differently (`mismatched`) or does not hold (`missing`, e.g. anything after 2026-08-31) has no vector: BM25 still finds it, the dense part cannot. Expected sources of mismatch: FutureSim cut the raw Parquet `content`, before HTML entities were decoded, and kept long sentences whole. Each vector segment's `coverage.json` lists these articles, maintainer tooling reports the coverage per month without reading vectors, and every hybrid search's Receipt states how many eligible articles had vectors. Measured coverage (2026-10-09): 99.75% of 257,196 articles from April to June 2026 and 99.32% of 156,900 from July and August; no article missing; an embedding server running the same model agreed with the table at cosine 0.9997 or more.
- Gates for changing the default, all on the news qrels at one Environment version: mean nDCG@10 and mean recall@50 not below exact BM25; every query identical in two Environment versions that differ only after its As-of time; p95 search latency within the budget given to the run (2,000 ms suggested).
- The news qrels: 20 forecasting questions from FutureSim's 2026 question files, used only as search queries, that are open at the end of 10 June 2026 and whose subjects the news of 1 April to 10 June covers, each searched by its title at that As-of time. Maintainer tooling selected them and pooled the top 20 of `exact-bm25` and `dense-qwen3-8b-1024` for each; an LLM grades every candidate 0–2 for topical relevance and a person spot-checks a sample; the files stay under the git-ignored `data/qrels/forecast-news/`. The gates ran on `exact-bm25`, `dense-qwen3-8b-1024` and `news-hybrid` with the real query Embedder. The evaluation also reports recall@10, which settles 1,024 against 4,096 dimensions once a 4,096-d dense Retriever is registered and its vectors built.
- Result (2026-10-09), 19 queries at the end of 10 June 2026, Environment versions `6d5d3570` (to 30 June) and `535580b5` (to 10 June); LLM labels, 680 candidates graded blind:

  | Retriever | nDCG@10 | recall@50 | recall@10 |
  |---|---|---|---|
  | `exact-bm25` | 0.689 | 0.802 | 0.375 |
  | `dense-qwen3-8b-1024` | 0.773 | 0.754 | 0.388 |
  | `news-hybrid` | 0.816 | 0.935 | 0.421 |

  Every search was identical in both versions for all three Retrievers. Tightening two labelling rules (18 queries) gives 0.666 / 0.764 / 0.800 nDCG@10 and the same order.
- Vector segments live under the store's `indexes/` like every index; their vectors come from FutureSim's MIT-tagged table (License and use).

## License and use

- `license_tag` is `shash42-forecast-news:apache-2.0:credit-CC-NEWS-keep-publisher-url` on every Record: the upstream dataset, the license it declares, and what it asks of every use (credit CC-NEWS, keep each article's publisher and URL).
- Upstream: [shash42/forecast-news](https://huggingface.co/datasets/shash42/forecast-news), FutureSim's news corpus, is public and not gated on Hugging Face; its card and its [API entry](https://huggingface.co/api/datasets/shash42/forecast-news) declare `license: apache-2.0` (checked 2026-10-09 at revision `d0aac8c`, the current one). FutureSim's vector table [shash42/forecast-news-embeddings](https://huggingface.co/datasets/shash42/forecast-news-embeddings) is public and not gated too and declares `license: mit`. Neither repository holds a NOTICE file or other terms.
- The articles are Common Crawl CC-NEWS captures. The [Common Crawl terms of use](https://commoncrawl.org/terms-of-use) (last updated 2024-03-07) say that crawled content may be subject to its owners' own terms (§2), ask users to respect third parties' copyrights in it (§3), and forbid disguising where crawled content came from (§2(j)).
- Internal use: the seven internal uses listed in DATA-LICENSES.md are allowed (decision list v1, Table B row `forecast-news`).
- Obligations on that use:
  - credit the dataset (`shash42/forecast-news` at its revision) and Common Crawl CC-NEWS; keep the Apache-2.0 notice (the repository's `LICENSE`) and mark the files we changed, such as a day file cut to a sample (`samples/forecast-news/NOTICE`, Apache-2.0 §4);
  - credit `shash42/forecast-news-embeddings` and its MIT license for vector segments built from its vectors;
  - keep provenance: the file, its SHA-256 and the dataset revision, which every Record's provenance holds;
  - keep each article's `url` and `publisher` with its text: the text remains its publisher's, and where it came from is never disguised.
- Model training: neither dataset card nor Common Crawl's terms forbid it. Common Crawl's terms make the user indemnify Common Crawl against third-party claims arising from AI uses of crawled content, training included (§9).

## Gaps and limits

- Gap reasons (a row with a gap stays raw-only and is counted in `raw_only_rows`):
  - `invalid_capture_manifest:<error>`: manifest missing or unreadable; the run has no Records.
  - `expected_artifact_missing`: the day file is absent or not in the manifest.
  - `invalid_artifact:<message>`: digest or size mismatch, missing columns, unreadable Parquet, or a cut file without its own `url`.
  - `day_file_subsampled`: the day's file is a cut listed in the manifest's `subsample` and holds only some of the day's articles; the Gap's locator is the cut's URL. Its Records are emitted; the Gap keeps the frontier from claiming the day.
  - `capture_day_mismatch_or_invalid` (the row's `date` is another day, or the row has no `id`) and `invalid_native_identity_or_day` (the row's `date` is unreadable).
  - `article_body_missing` (3,036 of 77,365 rows in 2026-08; 4.7% and 7.0% of rows on sampled 2017 and 2021 days) and `publisher_or_url_missing`.
  - `conflicting_native_identity`: one `id` with different row content anywhere in the selection; every copy is dropped. Identical copies collapse into one Record (counted in `duplicate_copies`).
- Precision is the day: the Parquet files keep only the day of `WARC-Date`. Hour precision would need building the Source from CC-NEWS WARC files directly.
- The selected days are one time window: `complete_coverage_frontier` is the end (in the day's zone) of the last day before the first day with a gap of any kind, row gaps included (a conflicting `id` counts on the day of its first copy), and never later than the manifest's `download_finished_utc`, so it is usually `None` (as in the 2026-08 run). `discovery_cursor` is the last selected day. `expected_records` is `None`: a day holds an unknown number of articles.
- `run()` holds every Record of the selection in memory to find duplicate ids; the full window (about 31.6 M articles) is estimated at about 9 h in one process.
- Only 2026-08 has been published (74,329 Records). That first publication (2026-09-30) was documented under an earlier rule that gated every article at the download instant 2026-09-29T13:46:24Z; the code now applies `capture-day-end-v2` and is authoritative.
- Some 2017 captures are pages published years earlier (up to 5.8 years); they open at their 2017 capture.
- Publishers' own terms were not checked one by one; every Record keeps its article's publisher and URL (License and use).
- The 2026-08 publication, and any store built before 2026-10-09, carries the license tag `internal-research:no-article-redistribution`. A `merge` run that emits one of those Record ids again is refused (the id now holds another Record), and one that does not leaves the old tag on them, so republish with `--mode fresh`. Every month segment then gets a new digest, so its base index and vector segments are built again, which needs `WORLDRESET_VECTOR_TABLES` or the embedding server as any news publication does.
- No script in this repository downloads the Parquet files. `samples/forecast-news/` is a seeded subsample of downloaded day files (150 articles from each of 2026-08-01 and 2026-08-02), cut by maintainer tooling into a raw root with its own `_manifest.json` and a `NOTICE` marking the change (Apache-2.0 §4).
