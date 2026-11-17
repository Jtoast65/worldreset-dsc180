# Samples: a mini world of real Raw captures

One small, real sample per Source, laid out exactly as its Adapter reads it: each file with its
`<file>.capture.json` sidecar (URL, capture time, SHA-256, size), or for news the bulk
`_manifest.json`, and the `selection.json` the run reads. Nothing here is synthetic and no byte of
a capture was changed; a sample is a subset of the files `acquire.py` captured into
`data/raw/<source-id>/`, except news, which is a seeded subsample of real day
files, the two Reddit Sources, whose pages were saved without their author fields, and the two
EIA electricity Sources, whose large files were saved as filtered copies (below); all are listed
under URLs that name the change. `.gitattributes` keeps git from converting line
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
| `treasury-rates` | 18 KB | 254 | 0 | 2018-10-01T22:00:00Z .. 2018-10-31T22:00:00Z | par yields open at 18:00 New York; the `2 Mo` tenor gives Records only from its first day, 2018-10-16 |
| `ecb-fx` | 642 KB | 224 | 0 | 2022-02-24T15:00:00Z .. 2022-03-04T15:00:00Z | reference rates open at 16:00 Frankfurt; RUB, last quoted 2022-03-01, then a `missing` Record per day |
| `eia-gasoline` | 128 KB | 12 | 0 | 2025-03-17T21:00:00Z .. 2025-06-03T14:00:00Z | the switch from Monday 17:00 to Tuesday 10:00 (week of 2025-04-07) and a holiday week |
| `eia-crude-prices` | 1.1 MB | 18 | 0 | 2024-03-28T03:59:59.999999Z .. 2024-04-11T03:59:59.999999Z | each day's WTI spot and CL1 price opens with the first weekly report two or more days later; Good Friday 2024 has no price and no Record; CL's last days at EIA |
| `eia-wpsr` | 69 KB | 164 | 0 | 2025-12-29T22:00:00Z .. 2025-12-31T15:30:00Z | a Monday 17:00 exception and a Wednesday 10:30 issue; week 12-19 in both issues (837.8 in the one-decimal table 1 of 12-29, 837.793 in the next issue's prior-week column: precision, not a revision); a CSV with two blocks; region rows under the row they break down (table 4's PADDs and Cushing under `Commercial (Excluding SPR)`) |
| `eia-steo` | 1.3 MB | 1,934 | 0 | 2025-01-14T17:15:00Z (all) | an issue opening at 12:15 New York on the release day a Wayback copy of EIA's page states; a correction notice that did not replace the workbook; history and forecast in one issue |
| `eia-electricity-930-daily` | 343 KB | 10 | 0 | 2025-03-08T15:00:00Z .. 2025-03-12T14:00:00Z | US48 and AVA daily demand across the spring clock change (a 23-hour day); 10:00 New York in EST and EDT; AVA's life read from EIA's reference tables; the About page the gate cites |
| `eia-electricity-epm` | 612 KB | 3,917 | 0 | 2026-09-25T03:59:59.999999Z .. 2026-10-24T03:59:59.999999Z | two issues dated by Wayback copies of the EPM page; July 2026's first print and revision; year-to-date rows and 6.1's windows named by month; a planned retirement that moves and 13 that leave (tombstones) |
| `cbo-projections-archive-budget` | 325 KB | 3,217 | 1: `values_before_correction_not_archived` (Supplement to Table 1-4, corrected 2019-08-23) | 2019-08-22T03:59:59.999999Z .. 2019-09-25T03:59:59.999999Z | the August 2019 file opening at the end of its report day; a repost note in the first copy that moves one table; the 2019-09-24 repost, found by comparing values, as a second version of 84 values in Table 1-1 |
| `cbo-projections-archive-economic` | 87 KB | 4,836 | 0 | 2017-01-25T04:59:59.999999Z (all) | the January 2017 file opening at the end of its report day; levels and the printed rates of each variable, by quarter, calendar year and fiscal year |
| total | 6.4 MB (3.4 MB gzipped) | 14,971 | 15 | | |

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

- `treasury-rates`: `2018.csv`, the 2018 daily par yield curve CSV of
  `home.treasury.gov/resource-center/data-chart-center/interest-rates/` (the exact request is in its
  sidecar), captured 2026-10-29T00:00Z; the selection reads October 2018.
- `ecb-fx`: `eurofxref-hist.zip`, the ECB's full history of euro reference rates
  (`https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip`), captured 2026-10-29T00:03Z; the
  selection reads 2022-02-24 to 2022-03-04.
- `eia-gasoline`: `EMM_EPMR_PTE_NUS_DPGw.xls`, the U.S. regular gasoline series workbook of EIA's
  data browser, captured 2026-10-29T00:07Z; weeks 2025-03-17 to 2025-06-02.
- `eia-crude-prices`: `RWTCd.xls` (daily WTI Cushing spot price) and the WPSR archive page
  (`wpsr-archive.html`) for the report days, captured 2026-10-29T00:09Z, and `RCLC1d.xls` (NYMEX
  crude futures contract 1), captured 2026-11-08T01:48Z; days 2024-03-25 to 2024-04-05.
- `eia-wpsr`: tables 1 and 4 of the 2025-12-29 and 2025-12-31 issues, captured 2026-10-29, and the
  live release schedule page, captured 2026-11-08.
- `eia-steo`: `jan25_base.xlsx` (the January 2025 Short-Term Energy Outlook, as released: saved
  2025-01-08) and the STEO page (`steo-outlook.html`) with the archive table, captured 2026-10-29;
  its correction notice (`notice_data_01_15_2025.php`) and the Wayback copy of EIA's STEO page of
  2025-01-31 that states its release day (`wayback/20250131020123/steo.html`), captured 2026-11-08;
  table 2 is read.
- `cbo-projections-archive-budget`: the Wayback copies of 20190903135617 and 20190930185047 of
  `51118-2019-08-budgetprojections_3.xlsx` (CBO's August 2019 budget projections, before and after
  the 2019-09-24 repost), each with its response headers, and the Wayback copy of 2020-03-20 of
  CBO's budget-economic-data page; captured 2026-11-17.
- `cbo-projections-archive-economic`: the Wayback copy of 20170302095136 of
  `51135-2017-01-economicprojections.xlsx` (CBO's January 2017 economic projections) with its
  response headers, and the same data page copy; captured 2026-11-17.
- `eia-electricity-930-daily`: filtered copies of the Grid Monitor workbooks `Region_US48.xlsx` and
  `AVA.xlsx` (37 MB and 67 MB whole), keeping only the `Published Hourly Data` and `Published Daily
  Data` sheets, the daily rows of local dates 2025-03-07 to 2025-03-11 and the hourly rows of
  2025-03-06 to 2025-03-12, captured 2026-11-08T01:54Z; of the three six-month files of 2025
  Jan-Jun (BALANCE, INTERCHANGE, SUBREGION), keeping the header and AVA's rows of those dates,
  captured 2026-10-29T00:25Z. Each sidecar's `url` is the file URL plus `#filtered=<the cut>`;
  every kept row is unchanged. Whole: EIA's reference tables (`EIA930_Reference_Tables.xlsx`), its
  six-month file list (`EIA930_File_List_Meta.csv`), the Grid Monitor's About page and its Wayback
  copy of 2021-10-20, captured 2026-11-08T01:54-55Z. All by `acquire.py` with `"filter": true`.
- `eia-electricity-epm`: filtered copies of the September 2026 and October 2026 table ZIPs, keeping
  the members `Table_5_03.xlsx`, `Table_5_06_A.xlsx`, `Table_6_01.xlsx` and `Table_6_06.xlsx` byte
  for byte with their dates (sidecar `url`: the ZIP URL plus `#filtered=members=...`), today's EPM
  page and the Wayback copies of it of 2026-09-30 and 2026-10-30 that date the two issues,
  captured 2026-11-08T02:02Z by `acquire.py`, and each ZIP's `Last-Modified` header
  (`<name>.zip.last-modified`), captured 2026-11-08.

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
- The EIA Sources (`eia-gasoline`, `eia-crude-prices`, `eia-wpsr`, `eia-steo`,
  `eia-electricity-930-daily`, `eia-electricity-epm`): U.S. government publications in the public
  domain. Acknowledge the U.S. Energy Information Administration with the publication date where
  values are shown.
- The CBO Sources (`cbo-projections-archive-budget`, `cbo-projections-archive-economic`): U.S.
  government works in the public domain, served from the Internet Archive's copies. Cite the
  Congressional Budget Office where values are shown.
- `treasury-rates`: a U.S. government work in the public domain; no obligations.
- `ecb-fx`: the ECB's reference rates, free to reuse with the source cited ("Source: ECB
  statistics"), reproduced accurately, and saying when they were changed.
