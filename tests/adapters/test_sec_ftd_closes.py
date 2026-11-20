"""SEC fails-to-deliver closing prices: the real sample, and the time rule's cases on small zips
whose Last-Modified values and capture times are the real ones of the files named."""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from worldreset.adapters.capture import record_capture
from worldreset.adapters.sec_ftd_closes.adapter import (
    LISTING_URL,
    SecFtdClosesAdapter,
    previous_session,
    wire_digest,
)
from worldreset.adapters.wayback import copy_url
from worldreset.core.models import Record

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "sec-ftd-closes"
CAPTURED = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
FILES = "https://www.sec.gov/files/data/fails-deliver-data/"
HEADER = "SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE"
LISTING = "wayback/cdx/listing.json"


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def write_sample(raw_root: Path) -> dict[str, Any]:
    """The real sample: 201910a, re-stamped by SEC on 2020-12-19, read from its one Wayback copy
    (2020-10-20) and the two listing captures of 2019-10-16 (without it) and 2019-12-22 (linking it)."""
    shutil.copytree(SAMPLE, raw_root, dirs_exist_ok=True)
    return json.loads((raw_root / "selection.json").read_text())


def sample_records(tmp_path: Path) -> list[Record]:
    return list(SecFtdClosesAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)


def test_the_sample_opens_at_the_last_modified_its_wayback_copy_carries(tmp_path: Path) -> None:
    run = SecFtdClosesAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample")
    assert (len(run.records), run.gaps) == (34127, ())
    # SEC's 2020-12-19 re-stamp is not the time: the copy of 2020-10-20 carries the posting's
    # Last-Modified, and the listing capture before it (2019-10-16) does not contradict it.
    assert {record.available_at for record in run.records} == {_at("2019-11-05T02:25:54Z")}
    records = {record.logical_key: record for record in run.records}
    apple = records["037833100:2019-10-01"]
    assert apple.availability.reference == (
        f"{copy_url('20201020001112', FILES + 'cnsfails201910a_0.zip')}"
        "#x-archive-orig-last-modified=Tue, 05 Nov 2019 02:25:54 GMT")
    assert apple.payload == {
        "cusip": "037833100", "symbol": "AAPL", "description": "APPLE INC;COM NPV",
        "settlement_date": "2019-10-01", "price_date": "2019-09-30", "value": "223.97",
        "unit": "USD per share", "kind": "value", "flag": None, "quantity_fails": 4301,
        "file": "201910a"}
    # The file holds settlement dates 2019-10-01..11; a Monday's price is Friday's close.
    assert {record.payload["price_date"] for record in run.records
            if record.payload["settlement_date"] == "2019-10-07"} == {"2019-10-04"}
    below_a_cent = [record.payload for record in run.records if record.payload["kind"] == "missing"]
    assert below_a_cent and all((p["value"], p["flag"]) == (None, "price_below_one_cent") for p in below_a_cent)


# --- the time rule on small zips ---------------------------------------------------------------

def zip_bytes(name: str, rows: list[str], *, total: int | None = None) -> bytes:
    quantity = sum(int(row.split("|")[3]) for row in rows) if total is None else total
    text = "\n".join([HEADER, *rows, f"Trailer record count {len(rows)}",
                      f"Trailer total quantity of shares {quantity}"]) + "\n"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{name}.txt", text.encode("latin-1"))
    return out.getvalue()


def _headers(raw_root: Path, filename: str, url: str, headers: dict[str, str]) -> None:
    record_capture(raw_root, f"{filename}.headers.json", url, json.dumps(headers).encode(),
                   captured_at=CAPTURED, content_type="application/json")


def save_from_sec(raw_root: Path, url: str, body: bytes, last_modified: str) -> None:
    """A file as sec.gov serves it today (``zips/``), with its response headers."""
    filename = f"zips/{url.rsplit('/', 1)[-1]}"
    record_capture(raw_root, filename, url, body, captured_at=CAPTURED)
    _headers(raw_root, filename, url, {"last-modified": last_modified})


def save_copy(raw_root: Path, stamp: str, url: str, body: bytes, last_modified: str) -> None:
    """A Wayback copy as ``capture_copy`` saves it."""
    filename = f"wayback/{stamp}/{url.rsplit('/', 1)[-1]}"
    record_capture(raw_root, filename, copy_url(stamp, url), body, captured_at=CAPTURED)
    _headers(raw_root, filename, copy_url(stamp, url), {"x-archive-orig-last-modified": last_modified})


def save_listing(raw_root: Path, captures: list[tuple[str, str, list[str] | str | None]], *,
                 page: str = LISTING_URL, listing: str = LISTING) -> None:
    """The CDX listing of a listing-page URL, and a copy of each capture whose links are given
    (None, or a shared digest name: a capture we hold no copy of). Status "-" is a revisit."""
    rows = [["timestamp", "original", "digest", "statuscode", "length"]]
    for stamp, status, links in captures:
        if links is None or isinstance(links, str):      # a str names a digest several rows share
            rows.append([stamp, page, f"NOCOPY{links or stamp}", status, "1"])
            continue
        html = ("<html>" + "".join(f'<a href="{link}">x</a>' for link in links) + "</html>").encode()
        rows.append([stamp, page, wire_digest(html), status, "1"])
        if status == "200":
            filename = f"wayback/{stamp}/{page.rsplit('/', 1)[-1]}.html"
            record_capture(raw_root, filename, copy_url(stamp, page), html, captured_at=CAPTURED)
            _headers(raw_root, filename, copy_url(stamp, page), {})
    record_capture(raw_root, listing, "https://web.archive.org/cdx/search/cdx",
                   json.dumps(rows).encode(), captured_at=CAPTURED)


def run_half(raw_root: Path, half: str):
    return SecFtdClosesAdapter(raw_root, {"start_half": half, "end_half": half,
                                          "listings": [LISTING]}).run(run_id="t")


def opened(raw_root: Path, half: str) -> tuple[datetime, str]:
    run = run_half(raw_root, half)
    assert not run.gaps and run.records
    assert len({(record.available_at, record.availability.reference) for record in run.records}) == 1
    return run.records[0].available_at, run.records[0].availability.reference


AAPL = "20260102|037833100|AAPL|1200|APPLE INC COM NPV|271.01"


def test_a_file_opens_at_the_earliest_last_modified_of_a_copy_with_its_text(tmp_path: Path) -> None:
    """202601a: SEC re-stamped it 21 days after its half ended, and moved it; its first copy,
    at the earlier URL, carries the posting's Last-Modified (opened 5.8 days late before v3)."""
    body = zip_bytes("cnsfails202601a", [AAPL])
    save_from_sec(tmp_path, FILES + "cnsfails202601a.zip", body, "Thu, 05 Feb 2026 14:09:12 GMT")
    save_copy(tmp_path, "20260131101834", "https://www.sec.gov/files/data/other/fails-deliver-data/"
              "cnsfails202601a.zip", body, "Fri, 30 Jan 2026 18:35:16 GMT")
    save_listing(tmp_path, [("20260412183825", "200", ["/files/data/fails-deliver-data/cnsfails202601a.zip"])])
    at, reference = opened(tmp_path, "202601a")
    assert at == _at("2026-01-30T18:35:16Z")
    assert reference.startswith("https://web.archive.org/web/20260131101834id_/")
    # The file read is the newest copy: today's from sec.gov.
    assert run_half(tmp_path, "202601a").records[0].provenance["url"] == FILES + "cnsfails202601a.zip"


def test_a_copy_with_other_text_is_no_evidence(tmp_path: Path) -> None:
    """202204a was first posted with March's rows, linked by 2022-05-03 00:06, and replaced
    2022-05-03 18:40:53 UTC; a copy of the first posting dates nothing."""
    final = zip_bytes("cnsfails202204a", ["20220401|037833100|AAPL|1200|APPLE INC COM NPV|174.31"])
    first = zip_bytes("cnsfails202204a", ["20220331|037833100|AAPL|900|APPLE INC COM NPV|178.44"])
    save_from_sec(tmp_path, FILES + "cnsfails202204a.zip", final, "Tue, 03 May 2022 18:40:53 GMT")
    save_copy(tmp_path, "20220503120000", FILES + "cnsfails202204a.zip", first, "Mon, 02 May 2022 21:00:00 GMT")
    save_listing(tmp_path, [("20220424001202", "200", []),
                            ("20220503000649", "200", ["/files/data/fails-deliver-data/cnsfails202204a.zip"])])
    assert opened(tmp_path, "202204a")[0] == _at("2022-05-03T18:40:53Z")


@pytest.mark.parametrize(("foia_rows", "expected"), [
    ([AAPL.replace("2026", "2017")], "2017-02-01T20:32:02Z"),      # same text: the posting's time
    (["20170103|037833100|AAPL|1|APPLE INC COM NPV|116.15"], "2017-05-05T11:57:48Z"),   # other text
])
def test_an_early_2017_file_is_dated_by_its_first_url_only_when_the_text_is_the_same(
        tmp_path: Path, foia_rows: list[str], expected: str) -> None:
    body = zip_bytes("cnsfails201701a", [AAPL.replace("2026", "2017")])
    listed = "https://www.sec.gov/files/data/frequently-requested-foia-document-fails-deliver-data/cnsfails201701a.zip"
    save_copy(tmp_path, "20201018163244", listed, body, "Fri, 05 May 2017 11:57:48 GMT")      # the folder move
    save_copy(tmp_path, "20170311085701", "https://www.sec.gov/foia/failsreports/cnsfails201701a.zip",
              zip_bytes("cnsfails201701a", foia_rows), "Wed, 01 Feb 2017 20:32:02 GMT")
    save_listing(tmp_path, [("20170118122546", "200", []),
                            ("20170203104114", "200", ["/foia/failsreports/cnsfails201701a.zip"])])
    assert opened(tmp_path, "201701a")[0] == _at(expected)


def test_the_first_listing_page_showed_only_the_newest_file(tmp_path: Path) -> None:
    """201701b (real copies and captures): failsdata.htm linked 201701a on 2017-02-03 and
    201702a on 2017-03-03, never 201701b, which sat on its archive page by then. A capture that
    shows a later file shows 201701b as posted, so it opens at its Last-Modified, not at the
    first full listing (2017-09-15)."""
    body = zip_bytes("cnsfails201701b", ["20170117|037833100|AAPL|1200|APPLE INC|120.00"])
    save_copy(tmp_path, "20170509035746", "https://www.sec.gov/foia/failsreports/cnsfails201701b.zip",
              body, "Wed, 15 Feb 2017 22:02:05 GMT")
    save_copy(tmp_path, "20201018163235", "https://www.sec.gov/files/data/frequently-requested-foia-"
              "document-fails-deliver-data/cnsfails201701b.zip", body, "Fri, 05 May 2017 11:57:47 GMT")
    old_page, full_page = "https://www.sec.gov/foia/docs/failsdata.htm", "https://www.sec.gov/data/foiadocsfailsdatahtm"
    save_listing(tmp_path, [("20170203104114", "200", ["http://www.sec.gov/foia/failsreports/cnsfails201701a.zip"]),
                            ("20170303011756", "200", ["http://www.sec.gov/foia/failsreports/cnsfails201702a.zip"]),
                            ("20170315014559", "301", "R"), ("20170318051327", "-", "R")],
                 page=old_page, listing="wayback/cdx/old.json")
    listed = "/files/data/frequently-requested-foia-document-fails-deliver-data/cnsfails201701b.zip"
    save_listing(tmp_path, [("20170915022332", "200", [listed])], page=full_page, listing="wayback/cdx/full.json")
    run = SecFtdClosesAdapter(tmp_path, {"start_half": "201701b", "end_half": "201701b",
                                         "listings": ["wayback/cdx/old.json", "wayback/cdx/full.json"]}).run(run_id="t")
    assert {record.available_at for record in run.records} == {_at("2017-02-15T22:02:05Z")}


# The page's 2017-04..06 address (real captures): its April and May copies show only the newest
# file, its June copy all of them.
HELP_PAGE = "https://www.sec.gov/help/foiadocsfailsdatahtm.html"
HELP_CAPTURES = [("20170404185446", "200", ["http://www.sec.gov/foia/failsreports/cnsfails201703a.zip"]),
                 ("20170429221941", "200", ["http://www.sec.gov/foia/failsreports/cnsfails201703b.zip"]),
                 ("20170610000028", "200", [f"/files/data/frequently-requested-foia-document-fails-deliver-data/"
                                            f"cnsfails2017{month}{part}.zip" for month in ("01", "02", "03", "04", "05")
                                            for part in "ab"])]


@pytest.mark.parametrize(("half", "last_modified", "expected"), [
    # Shown as posted by the 2017-04-04 copy, which links only the later 201703a; before v3.1
    # that copy "lacked" it and it opened at the June copy.
    ("201702b", "Wed, 15 Mar 2017 21:32:19 GMT", "2017-03-15T21:32:19Z"),
    # Posted after the May copies, first linked by the June copy: nothing contradicts it.
    ("201704a", "Tue, 09 May 2017 14:22:26 GMT", "2017-05-09T14:22:26Z"),
])
def test_a_copy_that_links_one_file_shows_every_earlier_file_as_posted(
        tmp_path: Path, half: str, last_modified: str, expected: str) -> None:
    save_copy(tmp_path, "20180328060927", f"https://www.sec.gov/files/data/frequently-requested-foia-"
              f"document-fails-deliver-data/cnsfails{half}.zip", zip_bytes(f"cnsfails{half}", [AAPL]), last_modified)
    save_listing(tmp_path, HELP_CAPTURES, page=HELP_PAGE)
    assert opened(tmp_path, half)[0] == _at(expected)


def test_a_missing_listing_stops_every_file(tmp_path: Path) -> None:
    """The listing check only ever opens a file later, so a listing the selection names but the
    raw store lacks would open files early: every selected file becomes a Gap instead."""
    save_from_sec(tmp_path, FILES + "cnsfails202205a.zip",
                  zip_bytes("cnsfails202205a", ["20220502|037833100|AAPL|1200|APPLE INC COM NPV|157.96"]),
                  "Wed, 01 Jun 2022 15:36:20 GMT")
    save_listing(tmp_path, [("20220608174022", "200", [LINK])])
    run = SecFtdClosesAdapter(tmp_path, {"start_half": "202205a", "end_half": "202205b",
                                         "listings": ["wayback/cdx/lost.json", LISTING]}).run(run_id="t")
    assert not run.records
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("wayback/cdx/lost.json", "listing_unavailable"),
        ("cnsfails202205a.zip", "listing_unavailable"), ("cnsfails202205b.zip", "listing_unavailable")]


# 202205a's real listing captures: 2022-05-31 13:27 ends at April, 2022-06-08 17:40 links it;
# its Last-Modified is 2022-06-01 15:36:20 UTC.
LINK = "/files/data/fails-deliver-data/cnsfails202205a.zip"


@pytest.mark.parametrize(("captures", "expected"), [
    # The real history: nothing after the Last-Modified lacks the file.
    ([("20220531132723", "200", []), ("20220608174022", "200", [LINK])], "2022-06-01T15:36:20Z"),
    # A capture after it that lacks the file: it opens at the first capture linking it.
    ([("20220603000000", "200", []), ("20220608174022", "200", [LINK])], "2022-06-08T17:40:22Z"),
    # A revisit of a page without the file is that page again.
    ([("20220531132723", "200", []), ("20220603000000", "-", []), ("20220608174022", "200", [LINK])],
     "2022-06-08T17:40:22Z"),
    # A capture we hold no copy of (cut off, refused, or a redirect to other content): unknown,
    # so counted as lacking the file (before v3 it was not seen and the file opened at 06-01).
    ([("20220603000000", "200", None), ("20220608174022", "200", [LINK])], "2022-06-08T17:40:22Z"),
    # A capture the crawler got a redirect for, or a revisit of one, is not a state of the page
    # (the page's old addresses after it moved).
    ([("20220602000000", "301", "R"), ("20220603000000", "-", "R"), ("20220608174022", "200", [LINK])],
     "2022-06-01T15:36:20Z"),
])
def test_the_first_listing_capture_that_links_a_file_overrules_an_early_last_modified(
        tmp_path: Path, captures: list[tuple[str, str, list[str] | None]], expected: str) -> None:
    body = zip_bytes("cnsfails202205a", ["20220502|037833100|AAPL|1200|APPLE INC COM NPV|157.96"])
    save_from_sec(tmp_path, FILES + "cnsfails202205a.zip", body, "Wed, 01 Jun 2022 15:36:20 GMT")
    save_listing(tmp_path, captures)
    run = run_half(tmp_path, "202205a")
    at, reference = opened(tmp_path, "202205a")
    assert at == _at(expected)
    overruled = at != _at("2022-06-01T15:36:20Z")
    assert run.manifest.extras["opened_at_first_listing_link"] == (["202205a"] if overruled else [])
    if overruled:
        assert reference == f"{copy_url('20220608174022', LISTING_URL)}#first-listing-capture-linking"


def test_late_2020_files_open_at_the_earlier_of_their_first_link_and_the_restamp(tmp_path: Path) -> None:
    """No copy of 202010a..202011b predates SEC's 2020-12-19 re-stamp (real listing captures)."""
    links = []
    for half, day in (("202010a", "20201002"), ("202010b", "20201020")):
        url = FILES + f"cnsfails{half}.zip"
        save_from_sec(tmp_path, url, zip_bytes(f"cnsfails{half}", [f"{day}|037833100|AAPL|1|APPLE INC|113.02"]),
                      "Sat, 19 Dec 2020 09:30:20 GMT")
        links.append(url.removeprefix("https://www.sec.gov"))
    save_listing(tmp_path, [("20201016213531", "200", []), ("20201101141833", "200", links[:1]),
                            ("20210127034455", "200", links)])
    assert opened(tmp_path, "202010a")[0] == _at("2020-11-01T14:18:33Z")
    assert opened(tmp_path, "202010b")[0] == _at("2020-12-19T09:30:20Z")


def test_gaps(tmp_path: Path) -> None:
    save_from_sec(tmp_path, FILES + "cnsfails201911a.zip",
                  zip_bytes("cnsfails201911a", [AAPL], total=1), "Mon, 18 Nov 2019 10:00:00 GMT")
    save_from_sec(tmp_path, FILES + "cnsfails201911b.zip", zip_bytes("cnsfails201911b", [AAPL]),
                  "Thu, 01 Jan 1970 00:00:00 GMT")                           # the epoch re-stamp
    save_from_sec(tmp_path, FILES + "cnsfails201912a.zip", zip_bytes("cnsfails201912a", [AAPL]),
                  "Mon, 16 Dec 2019 10:00:00 GMT")
    save_from_sec(tmp_path, FILES + "cnsfails201912b.zip", zip_bytes("cnsfails201912b", [AAPL]),
                  "Mon, 30 Dec 2019 10:00:00 GMT")                           # before its half ends
    save_listing(tmp_path, [("20191220000000", "200", [])])
    run = SecFtdClosesAdapter(tmp_path, {"start_half": "201910b", "end_half": "201912b",
                                         "listings": [LISTING]}).run(run_id="t")
    assert not run.records
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("cnsfails201910b.zip", "no_copy"),
        ("zips/cnsfails201911a.zip", "unreadable:total_quantity_1200_vs_trailer_1"),
        ("zips/cnsfails201911b.zip", "original_last_modified_unknown"),
        ("zips/cnsfails201912a.zip", "not_linked_in_any_listing"),
        ("zips/cnsfails201912b.zip", "original_last_modified_unknown")]


def test_previous_session_skips_weekends_holidays_and_days_of_mourning() -> None:
    assert previous_session(date(2019, 11, 12)) == date(2019, 11, 11)      # Veterans Day: open
    assert previous_session(date(2019, 4, 22)) == date(2019, 4, 18)        # Good Friday
    assert previous_session(date(2018, 12, 6)) == date(2018, 12, 4)        # Bush mourning day
    assert previous_session(date(2025, 1, 10)) == date(2025, 1, 8)         # Carter mourning day
    assert previous_session(date(2023, 6, 20)) == date(2023, 6, 16)        # Juneteenth
