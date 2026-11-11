"""SEC fails-to-deliver half-month files, read as closing prices (see README.md).

One Record per CUSIP and settlement date of a ``cnsfailsYYYYMM{a,b}.zip`` file. PRICE is the
close of the last NYSE session before the settlement date (``price_date``). A selection names a
range of half-month files:

    {"start_half": "201910a", "end_half": "201910a"}

Raw captures under raw_root (``acquire.py`` writes them):

- ``listing/live.html``: SEC's fails-to-deliver page today; every file's href is taken from it.
- ``listing/wayback/<timestamp>.html``: Wayback copies of that page (``id_`` replays).
- ``zips/<name>.zip`` and ``zips/<name>.zip.headers.json``: each file as SEC serves it now, and
  the response headers of that request.
- ``wayback/<timestamp>/<name>.zip`` and its ``.headers.json``: Wayback copies of the file.
- ``foia/<name>.zip.headers.json``: headers of the 2017-01..03 files' older ``foia/failsreports``
  URL.

Time rule: ``available_at`` is the file's original Last-Modified, unless a listing capture after
it still lacks the file; then it is the first listing capture that links the file. The original
Last-Modified is the live one, or, for a file SEC re-stamped later, the
``x-archive-orig-last-modified`` of the earliest Wayback copy whose data equals the file read.
"""

from __future__ import annotations

import gzip
import io
import json
import re
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local

SOURCE_ID = "sec-ftd-closes"
ARCHETYPE = "market_prices"
ADAPTER_VERSION = "sec-ftd-closes-v2"      # v2: Last-Modified / Wayback / listing time rule
ZONE = "America/New_York"
LICENSE_TAG = "sec:us-government-public-domain:no-obligations"
LISTING_URL = "https://www.sec.gov/data-research/sec-markets-data/fails-deliver-data"
HREF = re.compile(r"""href=["']([^"']*cnsfails(\d{6}[ab])(?:_\d+)?\.zip)["']""", re.IGNORECASE)
HALF = re.compile(r"^(\d{4})(\d{2})([ab])$")
LISTING_COPY = re.compile(r"^listing/wayback/(\d{14})\.html$")
WAYBACK_COPY = re.compile(r"^wayback/(\d{14})/cnsfails(\d{6}[ab])(?:_\d+)?\.zip$")

# The listed URL of these six files carries a 2017-05-05 folder move in its archived
# Last-Modified; their older foia/failsreports URL still serves the original one.
FOIA_HALVES = frozenset(f"20170{m}{h}" for m in (1, 2, 3) for h in "ab")
FOIA_URL = "https://www.sec.gov/foia/failsreports/cnsfails{half}.zip"
# No Wayback copy of these four predates the 2020-12-19 re-stamp: they open at the earlier of
# the first listing capture that links them and the re-stamp itself (their live Last-Modified).
NO_COPY_BEFORE_RESTAMP = frozenset({"202010a", "202010b", "202011a", "202011b"})
# A live Last-Modified this long after the half-month ends is a re-stamp, not the posting.
RESTAMP_AFTER = timedelta(days=60)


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

def unzip_transfer(data: bytes) -> bytes:
    """Bytes as served, gunzipped when the Archive replayed a gzip-encoded response."""
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def body_of(path: Path) -> bytes:
    return unzip_transfer(path.read_bytes())


def headers_of(recorder: RunRecorder, raw_root: Path, filename: str) -> dict[str, str] | None:
    """The response headers saved next to a capture (``<file>.headers.json``), lower-cased."""
    locator = f"{filename}.headers.json"
    if not (Path(raw_root) / locator).exists():
        return None
    data = json.loads(recorder.load(locator).path.read_text())
    return {key.lower(): value for key, value in data.items()}


def http_time(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return parsedate_to_datetime(text).astimezone(UTC)
    except (TypeError, ValueError):
        return None


def listing_halves(html: bytes) -> dict[str, str]:
    """Each half-month id the page links, with its href as written."""
    return {match[2]: match[1] for match in HREF.finditer(html.decode("utf-8", "replace"))}


def parses_to_end(html: bytes) -> bool:
    return b"</html>" in html[-4096:].lower()


@dataclass(frozen=True)
class FtdFile:
    member: bytes                       # the text file inside the zip
    rows: list[list[str]]
    trailer_count: int
    trailer_quantity: int


def read_file(data: bytes) -> FtdFile:
    """Parse one zip to its end; ValueError when it is cut off or does not add up."""
    with zipfile.ZipFile(io.BytesIO(unzip_transfer(data))) as archive:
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
        rows.append(cells)
    trailer_count = int(re.findall(r"\d+", count[0])[0])
    trailer_quantity = int(re.findall(r"\d+", total[0])[0])
    if trailer_count != len(rows):
        raise ValueError(f"row_count_{len(rows)}_vs_trailer_{trailer_count}")
    quantity = sum(int(cells[3]) for cells in rows if cells[3].strip().isdigit())
    if quantity != trailer_quantity:
        raise ValueError(f"total_quantity_{quantity}_vs_trailer_{trailer_quantity}")
    return FtdFile(member, rows, trailer_count, trailer_quantity)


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
        try:
            live = recorder.load("listing/live.html")
            linked = listing_halves(body_of(live.path))
        except (OSError, ValueError, KeyError) as error:
            recorder.gap("listing/live.html", f"listing_unavailable:{type(error).__name__}")
            return recorder.finish()
        listings, cut_listings = self._listings(recorder)
        copies = self._copies()
        for half in self.halves:
            href = linked.get(half)
            if href is None:
                recorder.gap(f"cnsfails{half}.zip", "not_on_listing", period=half)
                continue
            name = href.rsplit("/", 1)[-1]
            locator = f"zips/{name}"
            try:
                capture = recorder.load(locator)
                parsed = read_file(capture.path.read_bytes())
            except (OSError, KeyError) as error:
                recorder.gap(locator, f"capture_unavailable:{type(error).__name__}", period=half)
                continue
            except (ValueError, zipfile.BadZipFile) as error:
                recorder.gap(locator, f"unreadable:{error}", period=half)
                continue
            opening = self._opening(recorder, half, capture, parsed, listings, copies.get(half, []))
            if opening is None:
                recorder.gap(locator, "original_last_modified_unknown", period=half)
                continue
            for cells in parsed.rows:
                recorder.record(price_record(cells, half, opening, capture))
        return recorder.finish(extras={"listing_copies_cut_off": cut_listings})

    def _listings(self, recorder: RunRecorder) -> tuple[list[tuple[datetime, set[str], str]], list[str]]:
        """Wayback copies of the listing page as (time, halves linked, URL), in time order; a
        copy that does not parse to its end is left out."""
        found, cut = [], []
        folder = self.raw_root / "listing" / "wayback"
        for path in sorted(folder.glob("*.html")) if folder.exists() else []:
            locator = path.relative_to(self.raw_root).as_posix()
            match = LISTING_COPY.match(locator)
            if match is None:
                continue
            capture = recorder.load(locator)
            html = body_of(capture.path)
            if not parses_to_end(html):
                cut.append(locator)
                continue
            stamp = datetime.strptime(match[1], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
            found.append((stamp, set(listing_halves(html)), capture.url))
        return sorted(found, key=lambda item: item[0]), cut

    def _copies(self) -> dict[str, list[str]]:
        """Wayback copies of each half's zip, earliest first."""
        copies: dict[str, list[str]] = {}
        folder = self.raw_root / "wayback"
        for path in sorted(folder.glob("*/*.zip")) if folder.exists() else []:
            locator = path.relative_to(self.raw_root).as_posix()
            match = WAYBACK_COPY.match(locator)
            if match:
                copies.setdefault(match[2], []).append(locator)
        return copies

    def _original_last_modified(self, recorder: RunRecorder, half: str, capture: CapturedArtifact,
                                parsed: FtdFile, copies: list[str]) -> Opening | None:
        live = headers_of(recorder, self.raw_root, capture.locator) or {}
        live_time = http_time(live.get("last-modified"))
        if half in FOIA_HALVES:
            foia = headers_of(recorder, self.raw_root, f"foia/cnsfails{half}.zip") or {}
            at = http_time(foia.get("last-modified"))
            return None if at is None else Opening(
                at, "source_declared_time",
                f"{FOIA_URL.format(half=half)}#Last-Modified={foia['last-modified']}")
        restamped = live_time is None or live_time.year < 2000 or (
            live_time.date() - half_end(half) > RESTAMP_AFTER)
        if not restamped:
            return Opening(live_time, "source_declared_time",
                           f"{capture.url}#Last-Modified={live['last-modified']}")
        for locator in copies:                     # earliest first
            copy_headers = headers_of(recorder, self.raw_root, locator) or {}
            original = http_time(copy_headers.get("x-archive-orig-last-modified"))
            if original is None:
                continue
            try:
                copy = recorder.load(locator)
                same = read_file(copy.path.read_bytes()).member == parsed.member
            except (OSError, KeyError, ValueError, zipfile.BadZipFile):
                continue                           # cut off or unreadable: not evidence
            if same:
                return Opening(original, "source_declared_time",
                               f"{copy.url}#x-archive-orig-last-modified="
                               f"{copy_headers['x-archive-orig-last-modified']}")
        if half in NO_COPY_BEFORE_RESTAMP and live_time is not None:
            return Opening(live_time, "source_declared_time",
                           f"{capture.url}#Last-Modified={live['last-modified']};re-stamp")
        return None

    def _opening(self, recorder: RunRecorder, half: str, capture: CapturedArtifact, parsed: FtdFile,
                 listings: list[tuple[datetime, set[str], str]], copies: list[str]) -> Opening | None:
        modified = self._original_last_modified(recorder, half, capture, parsed, copies)
        if modified is None:
            return None
        first_link = next(((at, url) for at, halves, url in listings if half in halves), None)
        if first_link is None:
            return modified
        link_at, link_url = first_link
        lacks_after = any(modified.at < at < link_at for at, halves, _ in listings)
        if lacks_after or (half in NO_COPY_BEFORE_RESTAMP and link_at < modified.at):
            return Opening(link_at, "exact_payload_capture", f"{link_url}#first-listing-capture-linking")
        return modified


def price_record(cells: list[str], half: str, opening: Opening, capture: CapturedArtifact) -> Record:
    """One CUSIP on one settlement date; PRICE '.' or blank is a missing value, never 0."""
    text = cells[0].strip()
    settlement = date(int(text[:4]), int(text[4:6]), int(text[6:8]))
    price_day = previous_session(settlement)
    cusip, price = cells[1].strip(), cells[5].strip()
    missing = price in (".", "")
    quantity = cells[3].strip()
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
                 "flag": ("price_below_one_cent" if price == "." else "price_blank") if missing else None,
                 "quantity_fails": int(quantity) if quantity.isdigit() else None,
                 "file": half},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
        observed_at=at_local(price_day, time(16, 0), ZONE),
    )
