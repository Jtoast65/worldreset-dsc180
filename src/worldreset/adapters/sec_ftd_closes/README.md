# SEC fails-to-deliver closing prices (`sec-ftd-closes`)

SEC publishes, twice a month, a zip of the securities with fails to deliver at NSCC on each
settlement date: `cnsfailsYYYYMMa.zip` (days 1–15) and `cnsfailsYYYYMMb.zip` (the rest), one
pipe-delimited text file each, `SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE`,
ending with two trailer lines (record count and total quantity). PRICE is the close of the last
NYSE session before the settlement date. We read it as a closing-price table. Archetype
`market_prices`.

## Records

One Record per CUSIP and settlement date, payload kind `ftd_close`: `cusip`, `symbol` and
`description` as printed, `settlement_date`, `price_date` (the NYSE session before the settlement
date, Columbus and Veterans Day included as sessions; Good Friday, Juneteenth from 2022 and the
days of mourning 2018-12-05 and 2025-01-09 skipped), `value` (PRICE as printed), `unit`
(USD per share), `kind`, `flag`, `quantity_fails` and `file` (the half-month id, e.g. `201910a`).
PRICE `.` (below one cent) is `kind` missing with flag `price_below_one_cent`; a blank PRICE is
missing with `price_blank`; never 0. `logical_key` is `<CUSIP>:<settlement date>` (tickers are
reused, CUSIPs are not); `vintage_key` is `published`, since SEC posts each file once and the
re-stamps below never changed the data. Sparse by design: a security has rows only on days with
fails; nothing is filled. Prices are not split-adjusted.

## Available-at

`available_at` is the file's original HTTP `Last-Modified` on sec.gov, unless a listing capture
after that time still lacks the file; then it is the time of the first Wayback capture of the
listing page that links it (basis `exact_payload_capture`). Precision `exact`. Every Record's
availability `reference` names where its time came from: the zip's `#Last-Modified=...`, the
Wayback copy's `#x-archive-orig-last-modified=...`, or the listing copy's
`#first-listing-capture-linking`.

The listing check matters because a Last-Modified can be early: 202205a says 2022-06-01, but the
listing captured on 2022-06-08 still ended at April 2022, and the file was first linked on
2022-07-14 (the capture `20220714071522`).

The original Last-Modified:

- is the live one, unless the live one is a re-stamp (before 2000, or more than 60 days after
  the half-month ends). Every file from 2017-01 to 2020-11 now shows 2020-12-19 or 1970, and
  202308b, 202511b and 202601a were re-stamped in 2026; the data inside did not change.
- for a re-stamped file, is the `x-archive-orig-last-modified` header of the earliest Wayback
  `id_` copy of the zip whose text equals the file we read. A copy with other content is not
  evidence: 202204a was first posted with March 15–31 rows and replaced 2022-05-03 18:40 UTC.
- for 2017-01..03 (six files), is the live Last-Modified of
  `https://www.sec.gov/foia/failsreports/cnsfails2017MM{a,b}.zip`; on the listed URL the archived
  date is a 2017-05-05 folder move.
- for 202010a, 202010b, 202011a and 202011b, which have no copy from before the re-stamp, the
  file opens at the earlier of the first listing capture that links it and the re-stamp
  (2020-12-19): 2020-11-01 for 202010a, 2020-12-19 for the others.
- 202308b's original sat at `https://www.sec.gov/files/data/fails-deliver-data/cnsfails202308b.zip`
  (Wayback 20230925131148, Last-Modified 2023-09-15); 202601a's earliest copy is
  `https://www.sec.gov/files/data/other/fails-deliver-data/cnsfails202601a.zip` (Wayback
  20260131101834, Last-Modified 2026-01-30). `acquire.py` asks the Archive for these URLs too.

Never used as the gate: the settlement or price date, the zip member's timestamp, a re-stamped
Last-Modified (except the four files above, as an upper bound), or the time we downloaded the
file. This replaces v1's first-zip-capture rule and its flags `last_modified_upper_bound`,
`last_modified_is_reupload` and `posting_time_unknown`.

## Selection and Raw captures

Selection: `{"start_half": "201910a", "end_half": "201910a"}`, a range of half-month ids.
Under raw_root:

- `listing/live.html`: today's listing; every href comes from it (201910a is linked as
  `cnsfails201910a_0.zip`, 202308b under `other/`).
- `listing/wayback/<timestamp>.html`: Wayback copies of the listing page (current URL and the
  older `https://www.sec.gov/data/foiadocsfailsdatahtm`). A copy that does not end in `</html>`
  is cut off and left out (`listing_copies_cut_off` in the run's extras).
- `zips/<name>.zip` with `zips/<name>.zip.headers.json`: the file and its response headers.
- `wayback/<timestamp>/<name>.zip` with its `.headers.json`: Wayback copies of the file. A copy
  counts only if it parses to its end (a copy can be cut at exactly 1 MiB and still match its
  CDX digest).
- `foia/cnsfails2017MM{a,b}.zip.headers.json`: the 2017-01..03 files' older URL.

`acquire.py` fetches sec.gov with `contact_headers()` (pass `--contact-email`), under 10
requests a second, and web.archive.org with `Accept-Encoding: identity`, saving the raw body
(`iter_raw()`) through `record_capture` with the headers as a small JSON capture; the Adapter
gunzips only when parsing. web.archive.org refuses some cloud hosts: run it on a laptop.

## License and use

`sec:us-government-public-domain:no-obligations`. The files are works of the U.S. Government
(17 U.S.C. §105), not under copyright; SEC's
[website policies](https://www.sec.gov/privacy) set no reuse terms, and its
[developer resources](https://www.sec.gov/about/developer-resources) ask automated clients for a
declared User-Agent and at most 10 requests a second. All seven internal uses are allowed; see
DATA-LICENSES.md. Read 2026-11-10.

## Gaps and limits

Gap reasons: `not_on_listing` (the half is not linked on today's listing),
`capture_unavailable:<error>`, `unreadable:<why>` (cut-off zip, unknown header, or a trailer
whose record count or total quantity does not match the rows), `original_last_modified_unknown`
(a re-stamped file with no whole Wayback copy of the same content), and
`listing_unavailable:<error>`. A row whose QUANTITY is not an integer keeps `quantity_fails`
None. The sample is `cnsfails201910a_0.zip` with one listing capture; the adapter test covers
202205a's listing rule and a re-stamped file from synthetic captures.
