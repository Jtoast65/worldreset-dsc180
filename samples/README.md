# Samples: a mini world of real Raw captures

One small, real sample per Source, laid out exactly as its Adapter reads it: each file with its
`<file>.capture.json` sidecar (URL, capture time, SHA-256, size), or for news the bulk
`_manifest.json`, and the `selection.json` the run reads. Nothing here is synthetic and no byte of
a capture was changed; a sample is a subset of the files `acquire.py` captured into
`data/raw/<source-id>/`, except news, which is a seeded subsample of real day
files, and reddit, whose pages were saved without their author fields (below); both are listed
under URLs that name the change. `.gitattributes` keeps git from converting line endings, which would break the
digests.

Build and search all of it with no download and no embedding server:

```bash
uv run python scripts/build-mini-world.py --data-root /tmp/mini-world
```

`tests/integration/test_mini_world.py` builds it and checks the counts below and one search per
Source (`EXAMPLES` in the script): it finds its Record at the example's As-of time and not one
microsecond before the Record's Available-at. Any one Source runs on its own too:
`uv run python scripts/run-adapter.py --source reddit --raw-root samples/reddit`.

## Expected counts

| Source | Size | Records | Gaps | Available-at of the first and last Record | What it exercises |
|---|---|---|---|---|---|
| `forecast-news` | 461 KB | 288 | 14: 12 `article_body_missing`, 2 `day_file_subsampled` | 2026-08-01T23:59:59.999999Z, 2026-08-02T23:59:59.999999Z | a UTC day boundary; rows without a body and the cut days become Gaps |
| `reddit` | 1,190 KB | 267 | 0 | 2019-06-15T00:15:17Z .. 2026-08-02T23:52:32Z | a day archived 108 days late, whose two edited comments open at their edits; items removed at capture or restored later give no Record and no Gap |
| total | 1.6 MB (0.6 MB gzipped) | 555 | 14 | | |

Each Source card (`src/worldreset/adapters/<package>/README.md`) explains its rules and Gap
reasons.

## Where each sample came from and how it was cut

Capture times are the sidecars' `captured_at` (UTC); the cards' "Selection and Raw captures"
sections give the exact requests.

- `forecast-news`: 150 rows from each of two day files of the Hugging Face dataset
  [shash42/forecast-news](https://huggingface.co/datasets/shash42/forecast-news) at revision
  `d0aac8c2f01c20f696806ef1f1c64af68bcdaff8`, `2026/08/01/articles_b0000.parquet` (1,844 rows)
  and `2026/08/02/articles_b0000.parquet` (1,938 rows), downloaded by 2026-10-06T18:40:18Z. Cut by
  maintainer tooling with 150 rows a day and seed 1: each day's rows drawn independently with
  `random.Random(seed * 10**8 + YYYYMMDD).sample` (seeds 120260801 and 120260802), kept in file
  order with the source schema. `_manifest.json` keeps the source revision and download time and
  lists each new file's own SHA-256 and size, which the Adapter checks, and its own `url`: the
  dataset file plus `#subsample=150-of-1844,seed=120260801`, so the Adapter-run Manifest never
  names the dataset's URL for bytes it does not serve. Its `subsample` key records each source
  file's URL, SHA-256, size and row count, the seed and the row numbers drawn; the Adapter reads
  it and records each cut day as a Gap (`day_file_subsampled`), so the run claims no complete
  day. `NOTICE` names the dataset, its license and the change. Cutting again with the locked
  pyarrow (25.0.1 in `uv.lock`) gives byte-identical files.
- `reddit`: the whole bounded sample, captured 2026-10-11T10:14Z by `acquire.py`: 11 pages of
  the Arctic Shift API (`https://arctic-shift.photon-reddit.com/api/{posts|comments}/search`,
  100 items a page in ascending `created_utc`), every page of r/CredibleDefense submissions and
  comments on 2019-06-15 (no submissions; 15 comments, retrieved by the archive 108 days late),
  2026-08-01 and 2026-08-02, r/geopolitics submissions on 2026-08-01 and 02, and r/worldnews
  submissions on 2026-08-01. The comments of r/geopolitics (1.6 MB for the two days) and of
  r/worldnews are left out. `selection.json` lists these four parts. Each page is a filtered
  copy: `acquire.py` removed every key named `author*` from its items, at any depth, before
  saving it, and its sidecar's `url` is the request URL plus `#without=author*` (`requested_url`
  keeps the request); the text, including any "u/name" a user wrote, is unchanged, and every
  other field is kept (the API's `fields=` cannot select `edited`, which the time rule needs). 107 items give no Record and no Gap, counted in the
  run's extras: 99 deleted or removed when the archive captured them (91 submissions, most of
  them r/worldnews posts removed within seconds of posting; 8 comments) and 8 whose text only the
  archive's second fetch, 36 h later, restored (6 submissions, 2 comments). The days are not one
  window, so the run states no complete-coverage frontier.

## Licenses and attribution

These are small samples kept with attribution and provenance: each sidecar or manifest names the
URL and capture time. [DATA-LICENSES.md](../DATA-LICENSES.md) and each Source card's "License and
use" section are the reference for the terms and for what we may do with the data internally;
the lines below follow DATA-LICENSES.md. Keep this file, and `forecast-news/NOTICE`, with any copy
of `samples/`.

- `forecast-news`: Hugging Face dataset `shash42/forecast-news` (FutureSim's corpus of Common
  Crawl CC-NEWS captures), which declares Apache-2.0; Common Crawl's terms say crawled content may
  carry its owners' own terms. Credit the dataset at its revision and Common Crawl CC-NEWS; keep
  the Apache-2.0 notice (the repository's `LICENSE`) and `forecast-news/NOTICE`, which marks the
  cut day files as changed (§4); keep each article's `url` and `publisher`: article text remains
  its publisher's.
- `reddit`: Reddit user content through the Arctic Shift archive, which states no license.
  Reddit's User Agreement says users own their content (§5) and forbids scraping without Reddit's
  consent (§7); its Data API and Developer Terms, which bind users of Reddit's API, forbid sharing
  the data and training AI/ML models on it without written approval and ask that deleted or
  edited content be deleted or modified (Developer Terms §3.3, §4.2, §7.2). Each page keeps its
  request URL and capture time and holds no author fields; each Record keeps its
  `permalink_url`. Arctic Shift takes removal requests through a form; this repository tracks
  none.
