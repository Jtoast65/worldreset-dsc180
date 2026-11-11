"""SEC fails-to-deliver closing prices: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.sec_ftd_closes.adapter import SecFtdClosesAdapter, previous_session
from worldreset.core.models import Record

CAPTURED = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
SEC = "https://www.sec.gov"
LISTING = "https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data"
HEADER = "SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE"
ROWS_201910A = [
    "20191011|98986M103|ZYXI|125613|ZYNEX, INC. COMMON STOCK (NV) |11.14",
    "20191015|B38564108|EURN|853|EURONAV NV ANTWERPEN (BELGIUM)|9.20",    # after Columbus Day
    "20191015|000000001|PNY|5000|A PENNY STOCK|.",                          # below one cent
]
ROWS_202205A = ["20220502|037833100|AAPL|1200|APPLE INC COM NPV|157.65"]


def zip_bytes(name: str, rows: list[str], *, total: int | None = None) -> bytes:
    quantity = sum(int(row.split("|")[3]) for row in rows) if total is None else total
    text = "\n".join([HEADER, *rows, f"Trailer record count {len(rows)}",
                      f"Trailer total quantity of shares {quantity}"]) + "\n"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{name}.txt", text.encode("latin-1"))
    return out.getvalue()


def save(raw_root: Path, filename: str, url: str, body: bytes, headers: dict[str, str] | None = None,
         *, final_url: str | None = None) -> None:
    record_capture(raw_root, filename, url, body, captured_at=CAPTURED, final_url=final_url)
    if headers is not None:
        record_capture(raw_root, f"{filename}.headers.json", url, json.dumps(headers).encode(),
                       captured_at=CAPTURED, content_type="application/json", final_url=final_url)


def listing_html(hrefs: list[str]) -> bytes:
    links = "".join(f'<a href="{href}">x</a>' for href in hrefs)
    return f"<html><body>{links}</body></html>".encode()


def save_live_listing(raw_root: Path, hrefs: list[str]) -> None:
    save(raw_root, "listing/live.html", LISTING, listing_html(hrefs))


def save_listing_copy(raw_root: Path, stamp: str, hrefs: list[str]) -> None:
    url = f"https://web.archive.org/web/{stamp}id_/{LISTING}"
    save(raw_root, f"listing/wayback/{stamp}.html", url, listing_html(hrefs))


def save_zip(raw_root: Path, href: str, body: bytes, last_modified: str) -> None:
    save(raw_root, f"zips/{href.rsplit('/', 1)[-1]}", SEC + href, body,
         {"Last-Modified": last_modified, "Content-Type": "application/zip"})


def save_zip_copy(raw_root: Path, stamp: str, href: str, body: bytes, original: str) -> None:
    url = f"https://web.archive.org/web/{stamp}id_/{SEC}{href}"
    save(raw_root, f"wayback/{stamp}/{href.rsplit('/', 1)[-1]}", url, body,
         {"x-archive-orig-last-modified": original, "Content-Type": "application/zip"})


HREF_201910A = "/files/data/fails-deliver-data/cnsfails201910a_0.zip"
HREF_202205A = "/files/data/fails-deliver-data/cnsfails202205a.zip"


def write_sample(raw_root: Path) -> dict[str, Any]:
    """201910a, listed as ``_0`` and re-stamped 2020-12-19: its earliest Wayback copy holds other
    rows (like 202204a's first posting), so the next copy, which matches, gives the time."""
    body = zip_bytes("cnsfails201910a", ROWS_201910A)
    save_live_listing(raw_root, [HREF_201910A])
    save_zip(raw_root, HREF_201910A, body, "Sat, 19 Dec 2020 09:30:15 GMT")
    save_zip_copy(raw_root, "20191021000000", HREF_201910A,
                  zip_bytes("cnsfails201910a", ROWS_201910A[:1]), "Mon, 21 Oct 2019 15:00:00 GMT")
    save_zip_copy(raw_root, "20191120101010", HREF_201910A, body, "Tue, 22 Oct 2019 21:05:00 GMT")
    save_listing_copy(raw_root, "20191101000000", ["/files/data/fails-deliver-data/cnsfails201910a.zip"])
    return {"start_half": "201910a", "end_half": "201910a"}


def _by_key(records: tuple[Record, ...]) -> dict[str, Record]:
    return {record.logical_key: record for record in records}


def test_a_restamped_file_opens_at_the_original_last_modified_of_a_matching_copy(tmp_path: Path) -> None:
    run = SecFtdClosesAdapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_key(run.records)
    assert len(records) == 3 and not run.gaps
    record = records["B38564108:2019-10-15"]
    assert record.available_at == datetime(2019, 10, 22, 21, 5, tzinfo=UTC)
    assert "20191120101010id_" in record.availability.reference
    assert "x-archive-orig-last-modified" in record.availability.reference
    # PRICE is the close of the session before settlement: Columbus Day is a session.
    assert record.payload["price_date"] == "2019-10-14"
    assert record.payload == {
        "cusip": "B38564108", "symbol": "EURN", "description": "EURONAV NV ANTWERPEN (BELGIUM)",
        "settlement_date": "2019-10-15", "price_date": "2019-10-14", "value": "9.20",
        "unit": "USD per share", "kind": "value", "flag": None, "quantity_fails": 853,
        "file": "201910a"}
    penny = records["000000001:2019-10-15"].payload
    assert (penny["value"], penny["kind"], penny["flag"]) == (None, "missing", "price_below_one_cent")


def test_an_early_last_modified_waits_for_the_first_listing_capture_that_links_the_file(tmp_path: Path) -> None:
    # 202205a says 2022-06-01, but the listing captured on 2022-06-08 still lacks it.
    save_live_listing(tmp_path, [HREF_202205A])
    save_zip(tmp_path, HREF_202205A, zip_bytes("cnsfails202205a", ROWS_202205A),
             "Wed, 01 Jun 2022 14:00:00 GMT")
    save_listing_copy(tmp_path, "20220608120000", ["/files/data/fails-deliver-data/cnsfails202204b.zip"])
    save_listing_copy(tmp_path, "20220714071522", [HREF_202205A])
    run = SecFtdClosesAdapter(tmp_path, {"start_half": "202205a", "end_half": "202205a"}).run(run_id="t")
    (record,) = run.records
    assert record.available_at == datetime(2022, 7, 14, 7, 15, 22, tzinfo=UTC)
    assert record.availability.basis == "exact_payload_capture"
    assert "20220714071522id_" in record.availability.reference


def test_a_last_modified_no_later_listing_contradicts_is_the_time(tmp_path: Path) -> None:
    save_live_listing(tmp_path, [HREF_202205A])
    save_zip(tmp_path, HREF_202205A, zip_bytes("cnsfails202205a", ROWS_202205A),
             "Wed, 01 Jun 2022 14:00:00 GMT")
    save_listing_copy(tmp_path, "20220530120000", [])                  # before the file: no matter
    save_listing_copy(tmp_path, "20220714071522", [HREF_202205A])
    run = SecFtdClosesAdapter(tmp_path, {"start_half": "202205a", "end_half": "202205a"}).run(run_id="t")
    (record,) = run.records
    assert record.available_at == datetime(2022, 6, 1, 14, 0, tzinfo=UTC)
    assert record.availability.reference.endswith("#Last-Modified=Wed, 01 Jun 2022 14:00:00 GMT")


def test_gaps_for_an_unlisted_half_a_bad_trailer_and_a_restamp_without_a_whole_copy(tmp_path: Path) -> None:
    hrefs = ["/files/data/fails-deliver-data/cnsfails201911a.zip",
             "/files/data/fails-deliver-data/cnsfails201911b.zip"]
    save_live_listing(tmp_path, hrefs)
    save_zip(tmp_path, hrefs[0], zip_bytes("cnsfails201911a", ROWS_201910A, total=1),
             "Mon, 18 Nov 2019 10:00:00 GMT")
    body = zip_bytes("cnsfails201911b", ROWS_201910A)
    save_zip(tmp_path, hrefs[1], body, "Sat, 19 Dec 2020 09:30:15 GMT")
    save_zip_copy(tmp_path, "20191210000000", hrefs[1], body[: len(body) // 2],   # cut off
                  "Mon, 02 Dec 2019 10:00:00 GMT")
    run = SecFtdClosesAdapter(tmp_path, {"start_half": "201910b", "end_half": "201911b"}).run(run_id="t")
    assert not run.records
    assert [(gap.locator, gap.reason) for gap in run.gaps] == [
        ("cnsfails201910b.zip", "not_on_listing"),
        ("zips/cnsfails201911a.zip", "unreadable:total_quantity_131466_vs_trailer_1"),
        ("zips/cnsfails201911b.zip", "original_last_modified_unknown")]


def test_early_2017_files_use_the_foia_url_and_late_2020_files_the_earlier_of_listing_and_restamp(
        tmp_path: Path) -> None:
    hrefs = ["/files/data/fails-deliver-data/cnsfails201701a.zip",
             "/files/data/fails-deliver-data/cnsfails202010a.zip",
             "/files/data/fails-deliver-data/cnsfails202010b.zip"]
    save_live_listing(tmp_path, hrefs)
    save_zip(tmp_path, hrefs[0], zip_bytes("cnsfails201701a", ["20170103|037833100|AAPL|1200|APPLE INC|116.15"]),
             "Sat, 19 Dec 2020 09:30:15 GMT")
    save(tmp_path, "foia/cnsfails201701a.zip", "https://www.sec.gov/foia/failsreports/cnsfails201701a.zip",
         b"", {"Last-Modified": "Tue, 31 Jan 2017 16:20:00 GMT"})
    for href, day in zip(hrefs[1:], ("20201002", "20201020")):
        save_zip(tmp_path, href, zip_bytes(href.rsplit("/", 1)[-1][:-4], [f"{day}|037833100|AAPL|1200|APPLE INC|113.02"]),
                 "Sat, 19 Dec 2020 09:30:15 GMT")
    save_listing_copy(tmp_path, "20201101000000", hrefs[1:2])
    run = SecFtdClosesAdapter(tmp_path, {"start_half": "201701a", "end_half": "201701a"}).run(run_id="t")
    assert run.records[0].available_at == datetime(2017, 1, 31, 16, 20, tzinfo=UTC)
    assert "foia/failsreports" in run.records[0].availability.reference
    run = SecFtdClosesAdapter(tmp_path, {"start_half": "202010a", "end_half": "202010b"}).run(run_id="t")
    opened = {record.payload["file"]: record.available_at for record in run.records}
    assert opened == {"202010a": datetime(2020, 11, 1, tzinfo=UTC),
                      "202010b": datetime(2020, 12, 19, 9, 30, 15, tzinfo=UTC)}


def test_previous_session_skips_weekends_holidays_and_days_of_mourning() -> None:
    assert previous_session(date(2019, 11, 12)) == date(2019, 11, 11)      # Veterans Day: open
    assert previous_session(date(2019, 4, 22)) == date(2019, 4, 18)        # Good Friday
    assert previous_session(date(2018, 12, 6)) == date(2018, 12, 4)        # Bush mourning day
    assert previous_session(date(2025, 1, 10)) == date(2025, 1, 8)         # Carter mourning day
    assert previous_session(date(2023, 6, 20)) == date(2023, 6, 16)        # Juneteenth


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample: closing prices, one of them missing."""
    return list(SecFtdClosesAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
