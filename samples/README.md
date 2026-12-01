# Samples: a mini world of real Raw captures

One small, real sample per Source, laid out exactly as its Adapter reads it: each file with its
`<file>.capture.json` sidecar (URL, capture time, SHA-256, size), or for news the bulk
`_manifest.json`, and the `selection.json` the run reads. Nothing here is synthetic and no byte of
a capture was changed; a sample is a subset of the files `acquire.py` captured into
`data/raw/<source-id>/`, except news, which is a seeded subsample of real day
files, the two Reddit Sources, whose pages were saved without their author fields, and the two
EIA electricity Sources, whose large files were saved as filtered copies (below), and the SPF
release PDF, cut to its table pages (its page 8 names the forecasters); all are listed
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
| `spf` | 1.7 MB | 327 | 0 | 2025-02-15T04:59:59.999999Z .. 2025-05-17T03:59:59.999999Z | survey 2025Q1 opening at the end of its release day in New York (EST); every value the release prints checked against it (levels, growth, payroll gains, RECESS, long-term rates, real GDP probability bins), the implied real bill rates flagged unchecked; the 2025-05-16 erratum's two versions of real GDP 2028 (printed 25291 and its printed bins, then 25297.09 and the workbook's bins); the printed actuals; no series added in July 2026 |
| `ecb-fx` | 642 KB | 224 | 0 | 2022-02-24T15:00:00Z .. 2022-03-04T15:00:00Z | reference rates open at 16:00 Frankfurt; RUB, last quoted 2022-03-01, then a `missing` Record per day |
| `ecb-spf` | 1.8 MB | 48 | 0 | 2024-07-19T21:59:59.999999Z .. 2024-10-18T21:59:59.999999Z | one consensus Record per round, variable and target, opening at the end of the results day in Frankfurt; the HICP and core HICP bin sets change between 2024Q3 and 2024Q4 |
| `ecb-decisions` | 436 KB | 7 | 0 | 2020-03-18T22:45:00Z .. 2024-09-12T12:15:00Z | the PEPP release at its own 23:45 CET time (no rates row); the last 13:45 decision (2022-06-09) and the first 14:15 one (2022-07-21); 2024-09-12's rates in two sentences ("respectively") |
| `eia-gasoline` | 128 KB | 12 | 0 | 2025-03-17T21:00:00Z .. 2025-06-03T14:00:00Z | the switch from Monday 17:00 to Tuesday 10:00 (week of 2025-04-07) and a holiday week |
| `eia-crude-prices` | 1.1 MB | 18 | 0 | 2024-03-28T03:59:59.999999Z .. 2024-04-11T03:59:59.999999Z | each day's WTI spot and CL1 price opens with the first weekly report two or more days later; Good Friday 2024 has no price and no Record; CL's last days at EIA |
| `eia-wpsr` | 69 KB | 164 | 0 | 2025-12-29T22:00:00Z .. 2025-12-31T15:30:00Z | a Monday 17:00 exception and a Wednesday 10:30 issue; week 12-19 in both issues (837.8 in the one-decimal table 1 of 12-29, 837.793 in the next issue's prior-week column: precision, not a revision); a CSV with two blocks; region rows under the row they break down (table 4's PADDs and Cushing under `Commercial (Excluding SPR)`) |
| `eia-steo` | 1.3 MB | 1,934 | 0 | 2025-01-14T17:15:00Z (all) | an issue opening at 12:15 New York on the release day a Wayback copy of EIA's page states; a correction notice that did not replace the workbook; history and forecast in one issue |
| `eia-electricity-930-daily` | 343 KB | 10 | 0 | 2025-03-08T15:00:00Z .. 2025-03-12T14:00:00Z | US48 and AVA daily demand across the spring clock change (a 23-hour day); 10:00 New York in EST and EDT; AVA's life read from EIA's reference tables; the About page the gate cites |
| `billboard-charts` | 35 KB | 302 | 0 | 2023-12-06T04:59:59.999999Z .. 2024-01-19T15:19:05Z | each chart week read at every re-host commit that changed it: the Billboard 200 of 2023-12-09, whose #200 Billboard fixed a day after posting (Metallica, then Olivia Rodrigo at the fix's commit time), and the Hot 100 of 2024-01-20, an MLK week posted on Wednesday, with a title fix two days later |
| `drugs-at-fda-actions` | 16 KB | 5 | 0 | 2017-01-19T04:59:59.999999Z .. 2026-11-26T19:30:06Z | FDA's zip as the Wayback Machine's copy of 2017-10-31 and as FDA's own file of 2026-11-26, each cut to ANDA 205885 and ANDA 210816: 205885's original application a tentative approval dated 2017-01-10, then a full approval dated Friday 2019-03-29 that opens at the end of the 5th business day, Friday 2019-04-05 New York (2019-04-06T03:59:59.999999Z); 210816's approval date moved back from 2017-10-20 to 2017-08-22, a date the 2017 copy lacked, so that version opens at the time of the first copy that has it |
| `eia-electricity-epm` | 612 KB | 3,917 | 0 | 2026-09-25T03:59:59.999999Z .. 2026-10-24T03:59:59.999999Z | two issues dated by Wayback copies of the EPM page; July 2026's first print and revision; year-to-date rows and 6.1's windows named by month; a planned retirement that moves and 13 that leave (tombstones) |
| `rtdsm` | 880 KB | 23 | 0 | 2025-10-24T12:30:00Z .. 2025-12-18T13:30:00Z | PCPI vintages 2025M10 (newest month 2025:09, which BLS's archive page dates 2025-10-24: 08:30 EDT), 2025M11 (adds no month, no Record) and 2025M12 (November's CPI at 08:30 EST, and October 2025 as a `not_published` Record citing BLS's "Not published" line); the diagonal check against `pcpi_first_second_third.xlsx` |
| `who-don` | 1.62 MB | 15 | 0 | 2017-01-26T23:59:59.999999Z .. 2026-05-17T23:59:59.999999Z | notices per time-rule branch (lag 0, re-created and captured on its display day, re-created and opened at DateCreated), pre-migration notices dated by their earliest evidence (an old page captured on its day; two opened at their old page's `DC.date.published`, 2019-DON176 a day after the date it prints; a date-only stamp that restates the printed date, 2019-DON169, opened at its first listing instead), stamps at Geneva midnight opened at the end of their Geneva date (the `2020-DON286` pair on 9 July, 2026-DON602, the 14 June 2019 press conference) unless captured on their UTC date (the Ebola DRC end), an OverrideTitle without its TitleSuffix, an empty DonId, a PHEIC declaration captured on its day under its pre-2020 URL, two statements sharing one UrlName, and a speech captured the same day |
| `spotify-charts-daily` | 143 KB | 1800 | 1: `chart_not_captured` | 2021-12-19T23:53:15Z .. 2021-12-22T23:59:59.999999Z | Kaggle's rows open at the end of the UTC day after their chart date; a kworb copy taken minutes before that, printing the same streams, opens Kaggle's US Top 200 of 2021-12-18 instead; Kaggle's global Top 200 ends on 2021-12-20, so 2021-12-21 is a Gap |
| `spotify-charts-weekly` | 129 KB | 150 | 3: `chart_not_captured` | 2021-11-10T16:47:54Z .. 2021-11-10T16:47:54Z | the first of four copies of one week opens it and the later three add nothing; the next week has no copy, a Gap for each of songs, albums and artists |
| `sec-ftd-closes` | 1.4 MB | 34,127 | 0 | 2019-11-05T02:25:54Z (all) | a half-month file SEC re-stamped on 2020-12-19, read from its Wayback copy, opening at the Last-Modified that copy carries; listing captures before (without the file) and after (linking it) |
| `eurostat-releases` | 2.4 MB | 1,284 | 0 | 2026-01-07T10:00:00Z .. 2026-03-03T22:59:59.999999Z | four releases at 11:00 Luxembourg from the euro-indicators feed (page 1); HICP 2025-12 (prc_hicp_fp, index 2015=100) and 2026-01 (prc_hicp_fpd, ECOICOP 2, index 2025=100) as flash then final; both finals' first prints from Eurostat's originals (2025-12 EA 1.9%, NL 2.5%; 2026-01 AT 2.0%) and the overwritten dataset values from the end of 2026-02-06 and 2026-03-03 (67 and 92 cells, Kosovo's rows only from 2026-03-03); the 2025-12 flash, whose tables all agree with the dataset (its rows its copy); the 2026-01 flash from its Wayback copy of 2026-02-04 10:24 UTC, opening only its 30 printed rows, and the dataset's rows (EA21, the index) with the corrigendum page of 2026-02-05 11:00, which agrees; no PDF-era release, whose PDFs name staff |
| `eurostat-gdp` | 412 KB | 2 | 0 | 2025-09-05T09:00:00Z .. 2025-10-20T21:59:59.999999Z | euro area real GDP 2025-Q1 at a GDP release REVDATE (t+65, 11:00 Luxembourg) and a database-update REVDATE (end of day Luxembourg) that revised it; q/q and y/y computed inside each vintage; the feed page that names the release days |
| `tsa-throughput` | 563 KB | 22 | 2: `never_captured` | 2020-03-21T02:03:24Z .. 2026-01-02T17:04:16Z | 12/23/2025, on no copy of the main page over Christmas, opening with the `/2025` year page of 2026-01-02 17:04:16, which also revises 12/22; the rolling 2021 table's cells mapped by their column's year (2020-06-29 = 625,235, 2019-07-01 = 2,455,536); the 2020 weekday table; the Dec 30-31 cells dropped, so 2020-01-01 and 01-02 are Gaps; `/2019` revising 2019 days in 2025 |
| `netflix-top10` | 142 KB | 406 | 1: `copy_incomplete` | 2021-11-17T07:59:59.999999Z .. 2023-06-21T06:59:59.999999Z | the launch weeks as first prints at the end of 2021-11-16 PT; the countries file's old list names read as the renamed lists, Austria's films #10 of 2021-07-04 corrected at the next whole copy; a copy the crawler cut at 1 MiB is a Gap; Bloodshot's revised hours; week 2021-11-21 from a countries file written on its Tuesday (a first print, captured six days later) and a global file written two weeks later (flagged); the week views begin, a Tuesday in Pacific daylight time |
| `rotten-tomatoes-scores` | 434 KB | 10 | 0 | 2017-06-10T15:30:39Z .. 2025-11-07T09:09:18Z | a film page in each score block layout, 2017–2025, each cut to the parts about the film: The Mummy's 2017 panel (Tomatometer 17, not Certified Fresh, beside an audience meter of 45); Dunkirk's late-2018 panel and its 2024-05-01 scorecard, whose JSON-LD rates the audience score, not the Tomatometer; Tenet's verified audience score of 2020; Oppenheimer the evening before release (no audience score) and on its first three days, each a version; its 2024-06-03 page, which also lists The Batman's audience score 87 beside its own 91; 2025-11-07, gzip-encoded on the wire, with the audience score's certified badge |
| `cbo-projections-archive-budget` | 2.9 MB | 10,188 | 1: `values_before_correction_not_archived` | 2020-03-20T03:59:59.999999Z .. 2023-10-17T03:59:59.999999Z | three 51118 budget files, each opening at the end of the day its report's page (a Wayback copy, the publication the first sheet names) prints: 2020-03 (tables numbered 1 to 6, an "adjusted" sheet, a report of 2020-03-19 in a file named for March); 2021-02, whose note restores Table 1-6 on 2021-03-11, so that table opens then and the rest at the report day; 2023-05 and its later copy, whose note of 2023-10-16 corrects two fund names in Supplemental Table 2 (the line called Coronavirus Relief Fund: 17.598, then 6.0; 14 tombstones retract the wrong name "Coronavirus State and Local Fiscal Recovery Funds"); sections nested by indent, totals filed under the group they sum |
| `cbo-projections-archive-economic` | 311 KB | 12,810 | 3: `values_before_correction_not_archived` | 2020-02-05T04:59:59.999999Z .. 2025-09-13T03:59:59.999999Z | 51135-2020-01, whose first copy's note of 2020-02-04 names no table, so the whole file opens at its end and the week from the report day is a Gap per sheet; 51135-2025-09, first archived five months after its report and written on the report day, opening at the end of that day; the growth and %-of-GDP rows under each variable; actual or projected from the cell shading |
| `indeed-hiring-lab-job-postings` | 120 KB | 1,105 | 0 | 2020-06-10T15:23:34Z .. 2021-02-10T18:55:36Z | the US national files at five first-parent commits: the old-method trend file, its revision, its rename (unchanged rows make no version), the first index file opening at its pull request's merge, and a reprint |
| `indeed-hiring-lab-ai-tracker` | 920 KB | 2,895 | 0 | 2024-04-29T18:27:56Z .. 2024-05-15T13:52:03Z | the first upload (shares back to 2019, day/month/year dates) and the pull request that renamed the file, added April and revised 948 days; US rows only |
| total | 21.3 MB (11.3 MB gzipped) | 68,439 | 25 | | |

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
- `billboard-charts`: 4 files from github.com/utdata/rwd-billboard-data, each chart week's
  `data-scraped/<chart>/<year>/<week>.csv` at every commit that changed it, downloaded from
  raw.githubusercontent.com at that commit (the exact request is in each sidecar):
  `billboard-200/2023-12-09` at `19017c2` and `a09071d`, `hot-100/2024-01-20` at `f1bf6cd` and
  `bf7aac8`.
- `drugs-at-fda-actions`: 2 files, each cut to ANDA 205885 and ANDA 210816 by `acquire.py`: the Wayback Machine's copy `20171031150246` of FDA's old zip URL, and FDA's own `https://www.fda.gov/media/89850/download` (built 2026-11-26). The whole copies are not kept here (6 MB each); the cut's URL says what was cut (`#cut=205885,210816`).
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
- `who-don`: three WHO listing pages, 29 Wayback CDX listings and 18 Wayback copies of WHO's old
  site (13 listing-page copies and 5 old notice pages, each with its saved headers), captured
  2026-11-13T22:26Z through 2026-11-14T05:17Z by `acquire.py` from `SAMPLE`. The DON page is the
  exact response for the `don_url_names` (`start_day` `2017-01-26`, `end_day` `2026-05-16`); the
  news page holds the Ebola DRC PHEIC declaration and end, the two Ebola Emergency Committee
  statements that share one UrlName and the press conference of 14 June 2019; the speeches page is
  the 5 September 2025 briefing. The CDX listings and copies are those the time rule reads: the
  lag-1 and the two re-created notices from their display day through `DateCreated`; each URL of
  the three PHEIC items on their display day and the next; for the pre-migration notices, their
  old pages, the copies of their first captures, the old site's year archives as they stood after
  the year, and its listing pages around their display days (most of the bytes: the DON index was
  captured many times a day in 2020). `selection.json` is that request plus the files `acquire.py`
  wrote. The bytes are unchanged. These items are not one window of every item in the range, so
  the run states no frontier. Fifteen Records: the `2020-DON286` row is a duplicate copy of
  `influenza-a(h1n2)-variant-virus-brazil` (the Source card).

- `spf`: `spf-release-dates.txt`, `medianLevel.xlsx`, `medianGrowth.xlsx` and `pdf/spfq125.pdf` from
  `www.philadelphiafed.org/-/media/frbp/assets/surveys-and-data/survey-of-professional-forecasters/`, captured
  2026-11-11 by `acquire.py`. `pdf/spfq125.pdf` is cut to the release's table pages 11-19 (pypdf, the
  pages unchanged, the original's CreationDate and ModDate kept; sidecar `url` ends `#filtered=pages=11-19`):
  page 8 thanks the forecasters by name and employer, and the Adapter reads only the tables.
  `spf-errata.pdf` (same folder, captured 2026-11-14 by `acquire.py`) is whole: the Adapter pins its
  SHA-256, and it names forecasters by id only; `Median_RECESS_Level.xlsx`, `Mean_RECESS_Level.xlsx` and
  `Mean_PRGDP_Level.xlsx` from its `data-files/files/`, captured 2026-11-13 by `acquire.py` from `SAMPLE`.
  `selection.json` names the release PDF read for 2025Q1 (`pdfs`). The workbooks hold every survey since
  1968; the selection reads 2025Q1, whose release is not one of the re-saved PDFs (2017Q1-2022Q2).
- `treasury-rates`: `2018.csv`, the 2018 daily par yield curve CSV of
  `home.treasury.gov/resource-center/data-chart-center/interest-rates/` (the exact request is in its
  sidecar), captured 2026-10-29T00:00Z; the selection reads October 2018.
- `ecb-fx`: `eurofxref-hist.zip`, the ECB's full history of euro reference rates
  (`https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip`), captured 2026-10-29T00:03Z; the
  selection reads 2022-02-24 to 2022-03-04.
- `ecb-spf`: `SPF_individual_forecasts_by_round.zip` (every round's anonymous replies since
  1999Q1) and `SPF_rounds_dates.pdf` (the round calendar), both from
  `https://www.ecb.europa.eu/stats/prices/indic/forecast/shared/files/`, captured 2026-11-13T22:26Z
  with `acquire.py`'s `SAMPLE`, and `wayback/cdx-SPF_individual_forecasts.zip-20240701-20261114.json`,
  the Archive's listing of the older zip from 2024-07-01, captured 2026-11-14T00:06Z: empty, so the
  selection names no copies; it reads rounds 2024Q3 and 2024Q4. The backfill's five Archive copies
  (5.6 MB) are not shipped.
- `ecb-decisions`: four press-release pages under `pages/` (`ecb.pr200318_1~3949d6f266`,
  `ecb.mp220609~122666c272`, `ecb.mp220721~53e5bdd317`, `ecb.mp240912~67cb23badb`, all
  `https://www.ecb.europa.eu/press/pr/date/<year>/html/<name>.en.html`), captured 2026-11-11T00:56Z
  with `acquire.py`'s `SAMPLE`; `selection.json` holds their entries from the ECB publications
  database (foedb version 1794329119), whose 81 listing chunks (about 12 MB) are not shipped.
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
- `eia-electricity-930-daily`: filtered copies of the Grid Monitor workbooks `Region_US48.xlsx` and
  `AVA.xlsx` (37 MB and 67 MB whole), keeping only the `Published Hourly Data` and `Published Daily
  Data` sheets, the daily rows of local dates 2025-03-07 to 2025-03-11 and the hourly rows of
  2025-03-06 to 2025-03-12, captured 2026-11-08T01:54Z; of the three six-month files of 2025
  Jan-Jun (BALANCE, INTERCHANGE, SUBREGION), keeping the header and AVA's rows of those dates,
  captured 2026-10-29T00:25Z. Each sidecar's `url` is the file URL plus `#filtered=<the cut>`;
  every kept row is unchanged. Whole: EIA's reference tables (`EIA930_Reference_Tables.xlsx`), its
  six-month file list (`EIA930_File_List_Meta.csv`), the Grid Monitor's About page and its Wayback
  copy of 2021-10-20, captured 2026-11-08T01:54-55Z. All by `acquire.py` with `"filter": true`.
- `rtdsm`: `pcpiMvMd.xlsx` and `pcpi_first_second_third.xlsx`, unchanged downloads from the Philadelphia Fed's real-time data files folder, captured 2026-11-11 by `acquire.py` with the sample selection, and the Wayback copy of BLS's CPI release archive page of 2026-11-01 (`wayback/20261101113853/cpi.htm`, gzip as the Archive sent it, matching its CDX digest), captured 2026-11-13 by `acquire.py`; the selection reads three vintages and observations from 2024:01.
- `eia-electricity-epm`: filtered copies of the September 2026 and October 2026 table ZIPs, keeping
  the members `Table_5_03.xlsx`, `Table_5_06_A.xlsx`, `Table_6_01.xlsx` and `Table_6_06.xlsx` byte
  for byte with their dates (sidecar `url`: the ZIP URL plus `#filtered=members=...`), today's EPM
  page and the Wayback copies of it of 2026-09-30 and 2026-10-30 that date the two issues,
  captured 2026-11-08T02:02Z by `acquire.py`, and each ZIP's `Last-Modified` header
  (`<name>.zip.last-modified`), captured 2026-11-08.
- `spotify-charts-daily`: `kaggle/charts.zip`, a cut of Kaggle's `dhruvildave/spotify-charts`
  zip holding its `charts.csv` header and the 1,800 rows of Global and United States, both
  charts, 2021-12-18..21, each row unchanged (the manifest's `url` is the download URL plus
  `#filtered=<the cut>`; the zip was downloaded 2026-11-13T21:08Z), listed in
  `kaggle/_manifest.json` with Kaggle's identity headers; the Archive's listings of kworb's global
  and US daily pages for 2021-12-18..25 and kworb's one copy of those days (US,
  `20211219235315`, the chart of 2021-12-18, which dates Kaggle's rows of that chart), captured 2026-11-13 by `acquire.py` with the
  sample selection (`"filter": true`).
- `spotify-charts-weekly`: the Archive's listing of Spotify's public charts endpoint for
  2021-11-04..25 and its four copies of 2021-11-10..11 (all the week ending 2021-11-04; the
  first opens it), kept gzip-encoded as the Archive sent them, with their headers, captured
  2026-11-13 by `acquire.py` with the sample selection.
- `tsa-throughput`: the Archive's listings of TSA's two page URLs and of the year pages for
  three capture windows (2020-03-21; 2021-01-15; 2025-12-28..2026-01-05) and the first copy of
  each run of equal content in them: the three 2020 weekday-pair tables of 2020-03-21, the
  rolling 2021 table of 2021-01-15 14:31:58, the main page of 2025-12-28 04:02:13 (still ending
  at 12/22/2025) and of 2026-01-05 21:15:50 (2026 only), `/2025` of 2026-01-02 17:04:16 and
  `/2019` of 2025-12-30 03:15:58, each kept as the Archive sent it (gzip-encoded or not) with
  its headers, captured 2026-11-13 by `acquire.py` with the sample selection. The selection's
  `days` keep the days the card names.
- `eurostat-releases`: captured 2026-11-13 by `acquire.py` with the sample selection
  (`SAMPLE`): feed page 1, the dissemination API's answers for 2025-12 and 2026-01, the pages of
  the four releases (`product?code=<code>`, as redirected), and through the shared Wayback module
  the CDX listings and the first copy after publication of the 2-04022026-ap page
  (`20260204102444`). Eurostat's two originals on CIRCABC are filtered copies keeping the rows of
  the ten aggregates in the units read (sidecar `url`: the download URL plus `#filtered=<the cut>`;
  the workbook is 2.3 MB and the eurobase file 6.6 MB whole); every kept row is unchanged. The
  sample holds no PDF-era release (before 2024-02-20): every one of their PDFs names press-office
  staff with direct phone numbers in its contact box, so the PDF of 2-08122020-ap and its Wayback
  copy were taken out on 2026-11-14. The PDF rules are tested on small captures the test writes
  (a re-uploaded PDF and its first copy, with placeholder contacts) and on text excerpts of three
  2017 PDFs' euro area tables, which hold no contact box. The release pages name only Eurostat's
  general mailboxes and switchboard.
- `eurostat-gdp`: the dissemination API's `ei_na_q_vtg` answer for euro area SCA 2025-Q1 at
  REVDATEs 2025-09-05 and 2025-10-20 (with 2024 for the growth) and feed page 1, captured
  2026-11-11 by `acquire.py` with the sample selection.
- `netflix-top10`: the Archive's listings of both URLs of both TSVs (`top10.netflix.com/data/` and
  `www.netflix.com/tudum/top10/data/`) for 2021-11-16..2023-06-25, and the copies `acquire.py`
  picked from them in the capture windows 2021-11-16..2021-12-15 and 2023-06-15..25 (global
  `20211116222432`, `20211117043447`, `20211208043357`, `20230621074003`; countries
  `20211116222409`, `20211117043451`, `20211130051008`, `20211214160549`, `20230620181856`,
  `20230621074010`), saved as filtered copies (`filtered/<served>/<file>`): weeks 2021-07-04,
  2021-10-31, 2021-11-14, 2021-11-21 and 2023-06-18 and, in the countries file, Austria and the
  United States, every kept line unchanged; each sidecar URL is the copy's plus
  `#filtered=<the cut>`, and its headers are the copy's less its encoding and length. The
  countries capture `20211208033056` is cut at 1 MiB (line 16,969 has 3 of 8 fields): not saved,
  listed as incomplete, the run's one Gap. Captured 2026-11-13 by `acquire.py` with `SAMPLE`.
  The whole launch copy of the global file, which the completeness tests read, is kept beside
  the test (`tests/adapters/netflix-top10-launch-global.tsv.gz`, as the Archive sent it).
- `rotten-tomatoes-scores`: the Archive's listings (CDX, 2017-01-01..2026-08-31) of four film
  pages and ten copies `acquire.py` picked from them with `SAMPLE` (the last capture of each UTC
  day of each window), captured 2026-11-14 UTC: `m/the_mummy_2017` `20170610153039`,
  `m/dunkirk_2017` `20181104015906` and `20240501034017`, `m/tenet` `20200915154920`,
  `m/oppenheimer_2023` `20230720234529`, `20230721200932`, `20230722235817`, `20230723202441`,
  `20240603055431` and `20251107090918`. Each copy is saved cut (`cut/<served>/<slug>.html`) to
  the parts of the page about the film: its canonical link, its JSON-LD Movie object without the
  object's `review` list (critics' names and quotes), its score block and the score data the page
  carries for it; and wherever the page has them, the lines that start
  `root.RottenTomatoes.context.franchiseVeneerMoviesAndTvList = ` (other films' scores and
  credits, on the two 2024 pages) and `<media-scorecard` (the scorecard's opening tags, on the
  three pages of 2024 and 2025). Every kept part is unchanged but that list; the sidecar URL is
  the copy's plus `#cut=film-parts` (and `;line=<start>` for each line start kept), the headers
  the copy's less its encoding and length, and `acquire.py` checks that each cut reads as its
  whole copy. The whole copies are not in the sample: they hold critics' and users' names in
  reviews and quotes.
- `cbo-projections-archive-budget` and `cbo-projections-archive-economic`: Wayback copies of
  CBO's projection workbooks and of the report pages that date them, captured 2026-11-14 UTC by
  `acquire.py` with `SAMPLE` (listings to 2026-11-13) and saved whole, as the Archive sent them:
  budget `51118-2020-03` `20200405091054`, `51118-2021-02` `20210318052648`, `51118-2023-05`
  `20230514212751` and `20231116094813`, with the pages of publications 56268, 56970 and 59096;
  economic `51135-2020-01` `20200405092712` and `51135-2025-09` `20260211073809`, with the pages
  of 56020 and 61236; and each file's and page's CDX listing. These files' document properties
  name no one; the files of 2017-2020, 2023-02 and 2025-01 name their authors, so they are left
  out (the tests read 2019-08's and 2020-01's repost notes as text).
- `indeed-hiring-lab-job-postings`: `US/postings_trend_US.csv` at `17210ea` and `1f4c96f`,
  `US/YoY_postings_trend_ratio_US.csv` at `91c26e5`, and `US/aggregate_job_postings_US.csv` at
  `71a02cf` and `e9f7503`, each from `https://raw.githubusercontent.com/hiring-lab/job_postings_tracker/<sha>/<path>`,
  captured 2026-12-01 with `acquire.py`'s `SAMPLE`; `selection.json` holds the commits as `git log
  --first-parent` lists them on `master`.
- `indeed-hiring-lab-ai-tracker`: `AI_posting_2024-03-31_clean.csv` at `963076f` and
  `AI_posting_2024-04-30_clean.csv` at `1202f32`, from `https://raw.githubusercontent.com/hiring-lab/ai-tracker/<sha>/<path>`,
  captured 2026-12-01 with `acquire.py`'s `SAMPLE` (whole files, every country; the selection's
  `countries` keeps the US rows).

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
- `spf`: Federal Reserve Bank of Philadelphia; cite the Philadelphia Fed as the source.
- `treasury-rates`: a U.S. government work in the public domain; no obligations.
- `ecb-decisions`: the ECB's press releases, under the same ECB copyright notice as `ecb-fx`
  (free use, reproduced accurately, the ECB cited as the source).
- `ecb-fx`: the ECB's reference rates, free to reuse with the source cited ("Source: ECB
  statistics"), reproduced accurately, and saying when they were changed.
- `billboard-charts`: Billboard chart facts acquired from utdata. Its MIT licence covers the
  re-host's code only. All seven internal uses are approved. Public materials may cite individual
  facts. Publishing complete charts requires separate approval. [Source card](../src/worldreset/adapters/billboard_charts/README.md)
- `ecb-spf`: the ECB's survey data, free to reuse with the ECB cited as the source; the
  consensus values are our averages of its anonymous replies, which we say.
- `who-don`: listing fields from the WHO website under its
  [terms of use](https://www.who.int/about/policies/terms-of-use). Extracts may be used for
  research or private study, not for sale or commercial purposes; acknowledge WHO and keep
  each item's URL. The pages are the API responses as WHO returned them. Each CDX listing is the
  Wayback Machine's capture times and statuses, not WHO text.
- `spotify-charts-daily`: Kaggle rows are the Open Database License on
  `dhruvildave/spotify-charts`: attribute the dataset and share alike. kworb rows are a
  mirror that states no license: keep the capture URL.
- `spotify-charts-weekly`: Wayback copies of Spotify's public charts response. Keep each
  capture URL. These copies are not a license grant from Spotify.
- `sec-ftd-closes`: Wayback copies of SEC files, works of the U.S. Government in the public
  domain; no obligations. Keep each capture URL.
- `eurostat-releases` and `eurostat-gdp`: Eurostat data and releases, CC BY 4.0 under the
  Commission's reuse policy: cite Eurostat (each capture's URL) and say what was changed (the
  filtered originals; the growth rates we compute). The sample holds no release PDF: those name
  press-office staff in their contact box, which the Adapter also cuts out of every Record.
- `tsa-throughput`: TSA passenger volumes, a work of the U.S. Government in the public
  domain, from Wayback copies. Attribute TSA. Keep each version's capture URL. The earliest
  capture is not the first print.
- `netflix-top10`: weekly Top 10 rows from Wayback copies of the TSVs Netflix publishes for
  anyone to download; all seven internal uses. Keep each row's capture URL. A row flagged
  `revised_not_first_print` is not the week's first print.
- `cbo-projections-archive-budget` and `cbo-projections-archive-economic`: Wayback copies of
  Congressional Budget Office workbooks and pages, works of the U.S. Government in the public
  domain. Cite the Congressional Budget Office with the file's vintage. Keep each capture URL.
- `rotten-tomatoes-scores`: Wayback copies of Rotten Tomatoes film pages, cut to the film's
  scores and credits; the scores are facts. Keep each copy's Wayback URL. Do not fetch
  rottentomatoes.com.
- `drugs-at-fda-actions`: FDA's website content is in the public domain and may be reused freely without permission. All seven internal uses are approved. [Source card](../src/worldreset/adapters/drugs_at_fda_actions/README.md)
- `indeed-hiring-lab-job-postings`: Indeed Hiring Lab's data under CC BY 4.0; cite Indeed Hiring
  Lab. Keep each file's commit URL.
- `indeed-hiring-lab-ai-tracker`: Indeed Hiring Lab's data under CC BY 4.0; cite Indeed Hiring
  Lab. Keep each file's commit URL.
