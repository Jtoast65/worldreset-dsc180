# Samples: a mini world of real Raw captures

One small, real sample per Source, laid out exactly as its Adapter reads it: each file with its
`<file>.capture.json` sidecar (URL, capture time, SHA-256, size), or for news the bulk
`_manifest.json`, and the `selection.json` the run reads. Nothing here is synthetic and no byte of
a capture was changed; a sample is a subset of the files `acquire.py` captured into
`data/raw/<source-id>/`, except news, which is a seeded subsample of real day
files, and the two Reddit Sources, whose pages were saved without their author fields (below);
both are listed under URLs that name the change. UCDP samples likewise retain only explicitly named event rows, under URLs whose #event_ids fragment identifies that subset. `.gitattributes` keeps git from converting line
endings, which would break the digests.

Build and search all of it with no download and no embedding server:

```bash
uv run python scripts/build-mini-world.py --data-root /tmp/mini-world
```

`tests/integration/test_mini_world.py` builds it and checks the counts below and one search per
Source (`EXAMPLES` in the script): it finds its Record at the example's As-of time and not one
microsecond before the Record's Available-at. Any one Source runs on its own too:
`uv run python scripts/run-adapter.py --source reddit-comment-bundles --raw-root samples/reddit-comment-bundles`.

## Expected counts

| Source | Size | Records | Gaps | Available-at of the first and last Record | What it exercises |
|---|---|---|---|---|---|
| `forecast-news` | 461 KB | 288 | 14: 12 `article_body_missing`, 2 `day_file_subsampled` | 2026-08-01T23:59:59.999999Z, 2026-08-02T23:59:59.999999Z | a UTC day boundary; rows without a body and the cut days become Gaps |
| `reddit-submissions` | 684 KB | 73 | 0 | 2026-08-01T00:40:50Z .. 2026-08-02T23:03:10Z | link and self posts opening at their creation; a page chain with an overlap copy; submissions removed at capture or restored later give no Record and no Gap; a day with no submissions |
| `reddit-comment-bundles` | 505 KB | 24 | 0 | 2019-06-15T23:59:59.999999Z .. 2026-08-02T23:59:59.999999Z | 194 comments bundled under the hourly 16k rule: 5 bundles close at an hour end, 19 at the end of their UTC day; a day archived 108 days late, whose two edited comments are bundled at their edit times |
| `ucdp-monthly` | small cuts + archive evidence | 2 | 4: 2 earlier-availability, 2 subsample Gaps | 2025-04-18T05:02:54Z .. 2025-04-18T06:23:15Z | public archive times; no local-time fallback |
| `ucdp-quarterly` | small cuts + archive evidence | 2 | 4: 2 earlier-availability, 2 subsample Gaps | 2025-11-21T10:26:17Z .. 2026-02-18T19:55:08Z | public archive times; no local-time fallback |
| `ucdp-annual` | small cuts + archive evidence | 2 | 4: 2 earlier-availability, 2 subsample Gaps | 2021-04-22T06:50:27Z .. 2026-06-18T16:41:46Z | public archive times; no local-time fallback |
| total | approximately 2.0 MB | 391 | 26 | | |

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
- `reddit-submissions` and `reddit-comment-bundles`: one bounded capture of the Arctic Shift API
  (`https://arctic-shift.photon-reddit.com/api/{posts|comments}/search`, 100 items a page in
  ascending `created_utc`), made 2026-10-11T10:14Z by the former single `reddit` Source's
  `acquire.py` and split between the two Sources unchanged: every page keeps its bytes, its
  sidecar and its path under the raw root (`submissions/<subreddit>/<day>/page-NNNN.json`,
  `comments/...`), so each Record's locator is what it was. Each page is a filtered copy:
  `acquire.py` removed every key named `author*` from its items, at any depth, before saving it,
  and its sidecar's `url` is the request URL plus `#without=author*` (`requested_url` keeps the
  request); the text, including any "u/name" a user wrote, is unchanged, and every other field is
  kept (the API's `fields=` cannot select `edited`, which the time rule needs). Each
  `selection.json` is the `SAMPLE` of its Source's `acquire.py`; neither sample's days are one
  window, so neither run states a complete-coverage frontier.
  - `reddit-submissions/`: 7 pages, every page of r/CredibleDefense submissions on 2019-06-15
    (none that day), 2026-08-01 and 2026-08-02, r/geopolitics on 2026-08-01 and 02, and
    r/worldnews on 2026-08-01 (two pages, one item on both). 97 submissions give no Record and no
    Gap, counted in the run's extras: 91 deleted or removed when the archive captured them, most
    of them r/worldnews posts removed within seconds of posting, and 6 whose text only the
    archive's second fetch, 36 h later, restored.
  - `reddit-comment-bundles/`: 4 pages, every page of r/CredibleDefense comments on 2019-06-15
    (15 comments, retrieved by the archive 108 days late, two of them edited before then),
    2026-08-01 (two pages, one item on both) and 2026-08-02. The comments of r/geopolitics
    (1.6 MB for the two days) and of r/worldnews (about 12,000 a day) are left out. 10 comments
    give no Record and no Gap: 8 deleted or removed when the archive captured them and 2 restored
    later. The other 194 make 24 bundle Records: 6 on 2019-06-15 and 9 on each 2026 day; the
    busiest threads, the daily megathreads of r/CredibleDefense, close at 2026-08-01 08:00, 19:00
    and 23:00 and 2026-08-02 20:00 and 23:00 UTC, every other bundle at the end of its day. The
    texts hold 234 to 20,105 characters, so none is cut into pieces.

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
- `reddit-submissions` and `reddit-comment-bundles`: Reddit user content through the Arctic Shift
  archive, which states no license. Reddit's User Agreement says users own their content (§5) and
  forbids scraping without Reddit's consent (§7); its Data API and Developer Terms, which bind
  users of Reddit's API, forbid sharing the data and training AI/ML models on it without written
  approval and ask that deleted or edited content be deleted or modified (Developer Terms §3.3,
  §4.2, §7.2). Each page keeps its request URL and capture time and holds no author fields; each
  submission Record keeps its `permalink_url`, each bundle Record its comments' ids and its
  thread's `thread_url`. Arctic Shift takes removal requests through a form; this repository
  tracks none.


### UCDP samples

Each Source retains one real event from two public archive captures. Every selected sample now
has verified Wayback evidence. Acquisition time is provenance only; no sample's Available-at
comes from our download time. Native monthly order differs from observation order: February
25.0.2 was archived at 2025-04-18T05:02:54Z, before January 25.0.1 at 06:23:15Z. Once both are
visible, native provider order keeps February as the latest Vintage. Each opens at its own
public bound; no timestamp is shifted to make archive order follow release order.

Quarterly bounds are 2025-11-21T10:26:17Z (25.01.25.09) and 2026-02-18T19:55:08Z
(25.01.25.12). Annual bounds are 2021-04-22T06:50:27Z (18.1) and 2026-06-18T16:41:46Z
(26.1). Annual event 237006 changes best from 3 to 27. The selected monthly event is 562156
and quarterly event 559554. Unknown earlier publication/first-print intervals remain Gaps.

The January sample's small full archived payload and CDX response are retained. For large
files, complete archive bytes were verified against CDX during acquisition, then cut into
small CSVs. Their archived-cut manifests record wire SHA-1/SHA-256, full payload SHA-256,
cut SHA-256, event IDs, origin URL and public timestamp. Adapter runs check sample/manifest
sidecars, cut/full hash bindings and CDX matches; complete payload membership was checked at
acquisition, not reconstructed from the compact manifest. Large original archive inputs remain
under ignored data/ and can be fetched again through acquire.py. URLs identify transformations.

selection.json names the active samples and proofs; unused older retained cuts are provenance
only and never used as evidence of historical visibility. Full downloads and stores are not
committed. Synthetic tests also require explicit synthetic public evidence, and separately
prove that missing evidence yields Gaps with no Records.

UCDP attribution: Uppsala Conflict Data Program, Uppsala University. These are modified CSV
subsets under CC BY 4.0, https://creativecommons.org/licenses/by/4.0/ . Candidate: Hegre,
Croicu, Eck and Högbladh (2020), doi:10.1177/2053168020935257. GED: Sundberg and Melander
(2013), plus each annual release's organized-violence publication at https://ucdp.uu.se/downloads/ .
