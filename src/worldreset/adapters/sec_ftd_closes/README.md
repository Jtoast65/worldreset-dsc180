# SEC fails-to-deliver closing prices (`sec-ftd-closes`)

SEC publishes, twice a month, a zip of the securities with fails to deliver at NSCC on each
settlement date: `cnsfailsYYYYMMa.zip` (settlement days 1–14) and `cnsfailsYYYYMMb.zip` (15 to
the month's end), one pipe-delimited text file each,
`SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE`, ending with two trailer lines
(record count and total quantity). PRICE is the close of the last NYSE session before the
settlement date. We read it as a closing-price table. Archetype `market_prices`.

## Records

One Record per CUSIP and settlement date, payload kind `ftd_close`: `cusip`, `symbol` and
`description` as printed, `settlement_date`, `price_date` (the NYSE session before the settlement
date, Columbus and Veterans Day included as sessions; Good Friday, Juneteenth from 2022 and the
days of mourning 2018-12-05 and 2025-01-09 skipped), `value` (PRICE as printed), `unit`
(USD per share), `kind`, `flag`, `quantity_fails` and `file` (the half-month id, e.g. `201910a`).
PRICE `.` (below one cent) is `kind` missing with flag `price_below_one_cent`, never 0.
`logical_key` is `<CUSIP>:<settlement date>` (tickers are
reused, CUSIPs are not); `vintage_key` is `published`, since SEC posts each file once and the
re-stamps below never changed the data. Sparse by design: a security has rows only on days with
fails; nothing is filled. Prices are not split-adjusted.

## Available-at

A file can have several copies: today's from sec.gov, and the Wayback Machine's, at every URL the
file has had. The file read is the newest copy held. `available_at` is the earliest
`Last-Modified` that any copy with the same text carries: sec.gov's own header, or a Wayback
copy's `x-archive-orig-last-modified` (the header sec.gov sent when the Archive captured it).
A value before the half-month ends (in New York) is ignored: no file is posted before its
half ends, and SEC re-stamped some files with the Unix epoch. Precision
`exact`, basis `source_declared_time`, and the `reference` names the copy and the header, e.g.
`https://web.archive.org/web/20201020001112id_/...cnsfails201910a_0.zip#x-archive-orig-last-modified=Tue, 05 Nov 2019 02:25:54 GMT`.

Why the earliest: SEC re-stamped every file of 2017-01..2020-11 on 2020-12-19 (or to 1970),
and 202308b, 202511b and 202601a in 2026; the data inside did not change. 202601a's live
Last-Modified (2026-02-05 14:09) is only 21 days after its half ended, but its copy of
2026-01-31 at `https://www.sec.gov/files/data/other/fails-deliver-data/cnsfails202601a.zip`
carries 2026-01-30 18:35:16. A copy with other text is no evidence: 202204a was first posted
with March 15–31 rows and replaced 2022-05-03 18:40:53 UTC. The 2017-01..03 files' first URL,
`https://www.sec.gov/foia/failsreports/cnsfails2017MM{a,b}.zip`, is searched too, since their
listed URL's copies carry a 2017-05-05 folder move.

The listing check: a Last-Modified can precede the posting. So the file opens instead at the
first capture of the listing page that links it (basis `exact_payload_capture`, `reference`
`<copy URL>#first-listing-capture-linking`) when a capture after the Last-Modified and before
that one lacks the file. Captures are those of the saved CDX listings of the page's four
URLs, each known by its digest: a revisit is the page with that digest; a capture of a
redirect, or a revisit of one (the old URLs after the page moved), is not the page; and a
capture we hold no whole copy of (cut off, refused, or one the Archive redirected to other
content) counts as lacking the file, which only ever opens it later. Until 2017-05 the page
linked only the newest file (older ones sat on an archive page), so a copy that links exactly
one file counts as linking every file up to that one. Because the check only moves openings
later, a listing the selection names but the raw store lacks makes every selected file a Gap
(`listing_unavailable`) instead of a run with a weaker check. Today's listing page, when captured, is the last capture. The run's extras list the files the check moved
(`opened_at_first_listing_link`). No file of 2017-01..2026-08 is overruled as measured: 202205a's Last-Modified
2022-06-01 15:36:20 lies between the captures of 2022-05-31 13:27 (no link) and 2022-06-08
17:40 (first link), so it opens at its Last-Modified.

One exception, agreed in the plan: no copy of 202010a, 202010b, 202011a or 202011b predates
the 2020-12-19 re-stamp, so each opens at the earlier of its first linking capture and the
re-stamp (2020-11-01 14:18 for 202010a, 2020-12-19 for the others).

Never used: the settlement or price date, the zip member's timestamp, a Wayback capture time,
or the time we downloaded the file. This replaces v1's first-zip-capture rule and v2's
"re-stamped when more than 60 days late" test, which missed 202601a.

## Selection and Raw captures

Selection: `{"start_half": "201910a", "end_half": "201910a", "listings": [...]}`, a range of
half-month ids and the saved CDX listings of the listing page (`acquire.py` writes them). One
run keeps all its Records in memory (12.5 M for 2017-01..2026-08), so a backfill runs one year
per selection; the listing range (the first half's end to 120 days after the last half's end)
then reaches every first link measured (the latest, 2020-09-03, for 202004a/b). Under raw_root:

- `wayback/<timestamp>/<name>.zip` with `.headers.json`: Wayback copies of a file, at the
  listed URL, its earlier URLs (202308b, 202601a) and, for 2017-01..03, the `foia/failsreports`
  URL. `acquire.py` takes them earliest first and stops at the first whole copy with the text of
  the file read; a copy must parse to its trailer (the crawler cut some).
- `wayback/<timestamp>/<page>.html` with `.headers.json`: the first copy of each content the
  listing page had in the range; a copy must end in `</html>`.
- `wayback/cdx/<URL path>-to-<day>.json`: the CDX listings, from 2016-12 to the day of
  capture, of the page's four URLs: `https://www.sec.gov/foia/docs/failsdata.htm` (until
  2017-03), `https://www.sec.gov/help/foiadocsfailsdatahtm.html` (2017-04..06),
  `https://www.sec.gov/data/foiadocsfailsdatahtm` (2017-09..2024-06) and
  `https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data` (since 2024-08). The
  whole history is listed so that each revisit finds the capture it repeats.
- `zips/<name>.zip` with `.headers.json`, and `listing/live.html`: the file and the listing as
  sec.gov serves them today, only when `acquire.py` is given `--contact-email` (SEC asks for a
  contact address in the User-Agent and at most 10 requests a second). Without one, nothing is
  fetched from sec.gov: the hrefs come from the newest listing copy, and the file read is the
  newest Wayback copy.

All Wayback access goes through `worldreset.adapters.wayback` (its pace and its plain
User-Agent; no address goes to the Archive).

## License and use

`sec:us-government-public-domain:no-obligations`. The files are works of the U.S. Government
(17 U.S.C. §105), not under copyright; SEC's
[website policies](https://www.sec.gov/privacy) set no reuse terms, and its
[developer resources](https://www.sec.gov/about/developer-resources) ask automated clients for a
declared User-Agent and at most 10 requests a second. All seven internal uses are allowed; see
DATA-LICENSES.md. Read 2026-11-10.

## Gaps and limits

Gap reasons: `no_copy` (no copy of the file held: not on the listing, or never captured),
`unreadable:<why>` (a copy that does not parse: cut off, unknown header, a cell that does not
fit the layout, or a trailer whose record count or total quantity does not match),
`original_last_modified_unknown` (no copy with the file's text carries a Last-Modified from
after its half ends), `not_linked_in_any_listing` (no listing capture we hold links the file),
and `listing_unavailable` (a CDX listing the selection names is missing: that listing and every
selected file). The sample is 201910a
read from its Wayback copy, with the two listing captures of its range; the adapter test
covers 202601a, 202204a, 202205a, 201701a/b, 201702b and 201704a (the `foia/failsreports`
URL and the copies that showed only the newest file) and 202010a/b on small zips with their real Last-Modified values
and capture times.
