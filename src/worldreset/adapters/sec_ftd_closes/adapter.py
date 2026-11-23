"""SEC fails-to-deliver half-month files, read as closing prices (see README.md).

One Record per CUSIP and settlement date of a ``cnsfailsYYYYMM{a,b}.zip`` file. PRICE is the
close of the last NYSE session before the settlement date (``price_date``). A selection names a
range of half-month files and the saved CDX listings of the listing page (``acquire.py`` writes
both):

    {"start_half": "201910a", "end_half": "201910a",
     "listings": ["wayback/cdx/data/foiadocsfailsdatahtm-to-20261113.json", ...]}

Raw captures under raw_root:

- ``wayback/<timestamp>/<name>.zip`` and ``.headers.json``: the Archive's copies of a file, at
  every URL it has had, saved by ``worldreset.adapters.wayback.capture_copy``.
- ``wayback/<timestamp>/<page>.html`` and ``.headers.json``: the Archive's copies of the listing
  page, and ``wayback/cdx/...json``, the CDX listings of its captures.
- ``zips/<name>.zip`` with ``.headers.json``, and ``listing/live.html``: the file and the listing
  page as sec.gov serves them today, when ``acquire.py`` was given a contact address.

Time rule: the file read is the newest copy held. It opens at the earliest Last-Modified any
copy with the same text carries (sec.gov's header, or the ``x-archive-orig-last-modified`` of a
Wayback copy), unless a capture of the listing page after that time and before the first
capture that links the file lacks it or could not be read; then it opens at that first capture.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import (
    copy_time,
    copy_url,
    origin_last_modified,
    read_copy,
    read_listing,
)
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record, require_utc
from worldreset.core.time_rules import at_local

SOURCE_ID = "sec-ftd-closes"
ARCHETYPE = "market_prices"
ADAPTER_VERSION = "sec-ftd-closes-v4"      # v4: v3 (every copy is evidence, listing check over CDX rows), fail-closed
ZONE = "America/New_York"
LICENSE_TAG = "sec:us-government-public-domain:no-obligations"
LISTING_URL = "https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data"
# The listing page's addresses over time (until 2017-03, 2017-04..06, 2017-09..2024-06, then
# today's); each old one answers with a redirect since. The Archive's copies of all are read.
LISTING_URLS = ("https://www.sec.gov/foia/docs/failsdata.htm",
                "https://www.sec.gov/help/foiadocsfailsdatahtm.html",
                "https://www.sec.gov/data/foiadocsfailsdatahtm", LISTING_URL)
HREF = re.compile(r"""href=["']([^"']*cnsfails(\d{6}[ab])(?:_\d+)?\.zip)["']""", re.IGNORECASE)
HALF = re.compile(r"^(\d{4})(\d{2})([ab])$")
ZIP_NAME = re.compile(r"^cnsfails(\d{6}[ab])(?:_\d+)?\.zip$")
PRICE = re.compile(r"\d+\.\d\d|\.")                 # every shape in 2017-01..2026-09; '.' is below a cent
# No copy of these four predates SEC's 2020-12-19 re-stamp, so their earliest Last-Modified is
# the re-stamp itself; a listing capture that links them earlier is the better evidence.
NO_COPY_BEFORE_RESTAMP = frozenset({"202010a", "202010b", "202011a", "202011b"})


def half_key(text: str) -> tuple[int, int, str]:
    match = HALF.match(text)
    if match is None:
        raise ValueError(f"not a half-month file id (YYYYMMa or YYYYMMb): {text}")
    return int(match[1]), int(match[2]), match[3]


def selected_halves(selection: dict[str, Any]) -> list[str]:
    start, end = half_key(selection["start_half"]), half_key(selection["end_half"])
    if end < start:
        raise ValueError("end_half is before start_half")
    halves, (year, month) = [], start[:2]
    while (year, month) <= end[:2]:
        for part in "ab":
            if start <= (year, month, part) <= end:
                halves.append(f"{year}{month:02d}{part}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return halves


def half_end(half: str) -> date:
    year, month, part = half_key(half)
    if part == "a":
        return date(year, month, 15)
    return (date(year + month // 12, month % 12 + 1, 1)) - timedelta(days=1)


def page_name(url: str) -> str:
    """The file name a copy of a listing page URL is saved under."""
    return url.rsplit("/", 1)[-1] + ".html"


# --- NYSE sessions ---------------------------------------------------------------------------

def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    return date(year, (h + m - 7 * n + 114) // 31, (h + m - 7 * n + 114) % 31 + 1)


def _nth(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta((weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last(year: int, month: int, weekday: int) -> date:
    day = date(year + month // 12, month % 12 + 1, 1) - timedelta(1)
    return day - timedelta((day.weekday() - weekday) % 7)


def _observed(day: date) -> date:
    return day - timedelta(1) if day.weekday() == 5 else day + timedelta(1) if day.weekday() == 6 else day


def nyse_holidays(year: int) -> set[date]:
    """Full-day NYSE closures; Columbus and Veterans Day are sessions."""
    days = {_observed(date(year, 1, 1)), _nth(year, 1, 0, 3), _nth(year, 2, 0, 3),
            _easter(year) - timedelta(2), _last(year, 5, 0), _observed(date(year, 7, 4)),
            _nth(year, 9, 0, 1), _nth(year, 11, 3, 4), _observed(date(year, 12, 25))}
    if year >= 2022:
        days.add(_observed(date(year, 6, 19)))
    if date(year, 1, 1).weekday() == 5:        # no Friday closure for a Saturday New Year
        days.discard(date(year - 1, 12, 31))
    return days


SPECIAL_CLOSURES = {date(2018, 12, 5), date(2025, 1, 9)}     # Bush and Carter days of mourning


def previous_session(day: date) -> date:
    day -= timedelta(1)
    while day.weekday() >= 5 or day in SPECIAL_CLOSURES or day in nyse_holidays(day.year):
        day -= timedelta(1)
    return day


# --- Reading captures ------------------------------------------------------------------------

def listing_halves(html: bytes) -> dict[str, str]:
    """Each half-month id the page links, with its href as written."""
    return {match[2]: match[1] for match in HREF.finditer(html.decode("utf-8", "replace"))}


def parses_to_end(html: bytes) -> bool:
    """A listing page the crawler did not cut ends with ``</html>``."""
    return b"</html>" in html[-4096:].lower()


def wire_digest(body: bytes) -> str:
    """The CDX digest of bytes as the Archive stored them (base32 SHA-1)."""
    return base64.b32encode(hashlib.sha1(body).digest()).decode()


@dataclass(frozen=True)
class FtdFile:
    member: bytes                       # the text file inside the zip
    rows: list[list[str]]               # six cells each, checked


def read_file(data: bytes) -> FtdFile:
    """Parse one zip to its end; ValueError when it is cut off, a cell does not fit the layout,
    or the trailer's record count or total quantity does not add up."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        (info,) = archive.infolist()
        member = archive.read(info)                   # checks the CRC: a cut file fails here
    lines = member.decode("latin-1").splitlines()
    if not lines or not lines[0].replace(" ", "").upper().startswith(
            "SETTLEMENTDATE|CUSIP|SYMBOL|QUANTITY(FAILS)|DESCRIPTION|PRICE"):
        raise ValueError("unrecognised_header")
    count = [line for line in lines if line.startswith("Trailer record count")]
    total = [line for line in lines if line.startswith("Trailer total quantity")]
    if len(count) != 1 or len(total) != 1:
        raise ValueError("trailer_missing")
    rows = []
    for line in lines[1:]:
        if not line.strip() or line.startswith("Trailer"):
            continue
        cells = line.split("|")
        if len(cells) > 6:                            # a '|' inside the description
            cells = cells[:4] + ["|".join(cells[4:-1]), cells[-1]]
        if len(cells) != 6:
            raise ValueError("row_does_not_fit_layout")
        date.fromisoformat(cells[0].strip())          # YYYYMMDD; ValueError when malformed
        if not cells[3].strip().isdigit():
            raise ValueError("quantity_not_an_integer")
        if not PRICE.fullmatch(cells[5].strip()):
            raise ValueError("price_not_a_number")
        rows.append(cells)
    trailer_count = int(re.findall(r"\d+", count[0])[0])
    trailer_quantity = int(re.findall(r"\d+", total[0])[0])
    if trailer_count != len(rows):
        raise ValueError(f"row_count_{len(rows)}_vs_trailer_{trailer_count}")
    quantity = sum(int(cells[3]) for cells in rows)
    if quantity != trailer_quantity:
        raise ValueError(f"total_quantity_{quantity}_vs_trailer_{trailer_quantity}")
    return FtdFile(member, rows)


@dataclass(frozen=True)
class Copy:
    """One whole copy of a file: today's from sec.gov, or one the Archive captured."""
    capture: CapturedArtifact
    held_at: datetime                   # when the bytes were taken: the Archive's capture or our download
    last_modified: datetime | None      # the Last-Modified sec.gov sent with them, if any
    header: str                         # the header of the saved response that holds it
    file: FtdFile


@dataclass(frozen=True)
class ListingState:
    """The listing page at one capture the Archive listed (or today's page)."""
    at: datetime
    halves: frozenset[str] | None       # None: a capture we hold no whole copy of
    reference: str

    def links(self, half: str) -> bool:
        """Whether this capture shows the file as posted. Until 2017-05 the page linked only the
        newest file (older ones sat on an archive page), so a copy that links exactly one file
        shows every file up to it; half ids sort in time order."""
        if self.halves is None:
            return False
        if len(self.halves) == 1:
            return half <= next(iter(self.halves))
        return half in self.halves


@dataclass(frozen=True)
class Opening:
    at: datetime
    basis: str                          # an AvailabilityEvidence basis
    reference: str


class SecFtdClosesAdapter:
    """Read the selected half-month files and emit one Record per CUSIP and settlement date."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.halves = selected_halves(self.selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.halves[-1])
        states = self._listing_states(recorder)
        if states is None:                 # without a listing the check would open files early
            for half in self.halves:
                recorder.gap(f"cnsfails{half}.zip", "listing_unavailable")
            return recorder.finish(extras={"opened_at_first_listing_link": []})
        held: dict[str, list[str]] = defaultdict(list)
        overruled: list[str] = []          # files the listing check (or the re-stamp rule) moved
        for path in sorted([*self.raw_root.glob("zips/*.zip"), *self.raw_root.glob("wayback/*/*.zip")]):
            match = ZIP_NAME.match(path.name)
            if match:
                held[match[1]].append(path.relative_to(self.raw_root).as_posix())
        for half in self.halves:
            if not held[half]:
                recorder.gap(f"cnsfails{half}.zip", "no_copy")
                continue
            copies = []
            for locator in held[half]:
                try:
                    copies.append(self._copy(recorder, locator))
                except (ValueError, zipfile.BadZipFile) as error:
                    recorder.gap(locator, f"unreadable:{error}")
                    break
            else:
                if self._emit(recorder, half, copies, states):
                    overruled.append(half)
        return recorder.finish(extras={"opened_at_first_listing_link": overruled})

    def _emit(self, recorder: RunRecorder, half: str, copies: list[Copy],
              states: list[ListingState]) -> bool:
        """Emit the half's Records, or a Gap; True when it opens at a listing capture."""
        read = max(copies, key=lambda copy: copy.held_at)
        # No file is posted before its half-month ends: an earlier Last-Modified (the 1970
        # re-stamps) is no evidence.
        floor = at_local(half_end(half) + timedelta(1), time(0), ZONE)
        dated = [copy for copy in copies if copy.file.member == read.file.member
                 and copy.last_modified is not None and copy.last_modified >= floor]
        if not dated:
            recorder.gap(read.capture.locator, "original_last_modified_unknown")
            return False
        earliest = min(dated, key=lambda copy: copy.last_modified)
        modified = Opening(earliest.last_modified, "source_declared_time",
                           f"{earliest.capture.url}#{earliest.header}="
                           f"{format_datetime(earliest.last_modified, usegmt=True)}")
        # Every state before the first one that links the file lacks it or is unknown.
        first = next((state for state in states if state.links(half)), None)
        if first is None:
            recorder.gap(read.capture.locator, "not_linked_in_any_listing")
            return False
        lacking = any(modified.at < state.at < first.at for state in states)
        late_restamp = half in NO_COPY_BEFORE_RESTAMP and first.at < modified.at
        opening = Opening(first.at, "exact_payload_capture", first.reference) \
            if lacking or late_restamp else modified
        for cells in read.file.rows:
            recorder.record(price_record(cells, half, opening, read.capture))
        return opening is not modified

    def _copy(self, recorder: RunRecorder, locator: str) -> Copy:
        capture = recorder.load(locator)
        if locator.startswith("wayback/"):
            return Copy(capture, copy_time(capture.url), origin_last_modified(recorder.load, locator),
                        "x-archive-orig-last-modified", read_file(read_copy(recorder.load, locator)))
        headers = json.loads(recorder.load(f"{locator}.headers.json").path.read_text())
        sent = headers.get("last-modified")          # a header sec.gov may leave out
        modified = None if sent is None else require_utc(parsedate_to_datetime(sent), "last-modified")
        return Copy(capture, capture.captured_at, modified, "Last-Modified",
                    read_file(capture.path.read_bytes()))

    def _listing_states(self, recorder: RunRecorder) -> list[ListingState] | None:
        """Every capture of the listing page in the selection's CDX listings, with the halves its
        copy links. A capture is known by its digest: a revisit, or a capture the Archive
        redirected us away from, has the content of the copy we hold with that digest. A
        capture of a redirect, or a revisit of one (the old addresses after the page moved), is
        not the page. A successful capture we hold no copy of (cut off, refused, not fetched) is
        unknown, and the listing check counts it as lacking the file: that only ever opens a
        file later. None, with a Gap for each, when a listing the selection names is missing."""
        by_digest = {wire_digest(path.read_bytes()): path.relative_to(self.raw_root).as_posix()
                     for path in sorted(self.raw_root.glob("wayback/*/*.html"))}
        linked: dict[str, frozenset[str]] = {}
        states, missing = [], False
        for listing in self.selection["listings"]:
            try:
                rows = read_listing(recorder.load(listing).path)
            except FileNotFoundError:
                recorder.gap(listing, "listing_unavailable")
                missing = True
                continue
            redirects = {row.digest for row in rows if row.statuscode not in ("200", "-")}
            for row in rows:
                if row.statuscode not in ("200", "-") or row.digest in redirects:
                    continue
                locator = by_digest.get(row.digest)
                if locator is not None and locator not in linked:
                    linked[locator] = frozenset(listing_halves(read_copy(recorder.load, locator)))
                states.append(ListingState(row.time, linked.get(locator),
                                           f"{copy_url(row.timestamp, row.original)}"
                                           "#first-listing-capture-linking"))
        if (self.raw_root / "listing/live.html").exists():
            live = recorder.load("listing/live.html")
            states.append(ListingState(live.captured_at, frozenset(listing_halves(live.path.read_bytes())),
                                       f"{live.url}#first-listing-capture-linking"))
        return None if missing else sorted(states, key=lambda state: state.at)


def price_record(cells: list[str], half: str, opening: Opening, capture: CapturedArtifact) -> Record:
    """One CUSIP on one settlement date; PRICE '.' (below one cent) is a missing value, never 0."""
    settlement = date.fromisoformat(cells[0].strip())
    price_day = previous_session(settlement)
    cusip, price = cells[1].strip(), cells[5].strip()
    missing = price == "."
    key = f"{cusip}:{settlement.isoformat()}"
    return Record(
        record_id=f"{SOURCE_ID}:{key}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=key, vintage_key="published", native_order=None,
        available_at=opening.at,
        availability=AvailabilityEvidence("exact", opening.basis, opening.reference),
        payload_kind="ftd_close",
        payload={"cusip": cusip, "symbol": cells[2].strip(), "description": cells[4].strip(),
                 "settlement_date": settlement.isoformat(), "price_date": price_day.isoformat(),
                 "value": None if missing else price, "unit": "USD per share",
                 "kind": "missing" if missing else "value",
                 "flag": "price_below_one_cent" if missing else None,
                 "quantity_fails": int(cells[3]), "file": half},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
        observed_at=at_local(price_day, time(16, 0), ZONE),
    )
