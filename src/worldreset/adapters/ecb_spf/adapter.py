"""ECB Survey of Professional Forecasters: one consensus Record per round, topic and target period.

The ECB publishes every round's anonymous replies in ``SPF_individual_forecasts_by_round.zip``,
one CSV per round (``2026Q3.csv``). Each CSV holds up to five sections, each a title line, its own
header (``TARGET_PERIOD,FCT_SOURCE,POINT,<bins>``) and one row per forecaster and target period:

    INFLATION EXPECTATIONS; YEAR-ON-YEAR CHANGE IN HICP
    TARGET_PERIOD,FCT_SOURCE,POINT,TN0_8,FN0_7TN0_3,...,F4_8
    2026,1,2.5,0,0,...,0

This Adapter folds one round's replies for HICP, CORE, RGDP and UNEM into one Record per target
period: the mean point, how many forecasters gave a point, the 25th and 75th percentiles of the
points (linear interpolation, numpy's default) and the mean probability of each bin, in the bin
labels that round printed. A bin is averaged over the forecasters who gave a distribution (any bin
above 0); a blank bin inside a given distribution counts as 0. The assumptions section is read and
recognised but gives no Records yet.

A round becomes visible at the end of its results-published day in Frankfurt, read from the
ECB's own calendar ``SPF_rounds_dates.pdf``, unless the Archive's copies of the zip show that a
Record's values changed after that: the earliest copy holding the round is compared with today's
zip, and a Record it does not give, or gives with other values, opens when a later copy first shows
today's values (``emit_round``). A round the ECB relabelled after publishing it
(``FIRST_PRINT_ROUNDS``) is read from a copy of the zip as published instead. A selection names a
range of rounds and the Archive's listing and copies that ``acquire.py`` captured for it:

    {"start_round": "2017Q1", "end_round": "2026Q3",
     "listing": "wayback/cdx-SPF_individual_forecasts.zip-20170101-20261113.json",
     "copies": ["wayback/20190316140537/SPF_individual_forecasts.zip", ...]}
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import (
    CdxRow,
    copy_time,
    copy_url,
    first_of_each_content,
    origin_last_modified,
    read_copy,
    read_listing,
)
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "ecb-spf"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "ecb-spf-v5"      # raise it whenever a parsing or time rule changes
ZONE = "Europe/Berlin"
BASE = "https://www.ecb.europa.eu/stats/prices/indic/forecast/shared/files/"
# The ECB keeps two zips of the same replies. SPF_individual_forecasts.zip stopped growing after
# 2026Q3 (no 2026Q4.csv, Last-Modified 2026-07-23); the by-round zip holds every round and its
# other members are byte for byte the same. The Archive holds copies of the older name only.
ZIP_FILE = "SPF_individual_forecasts_by_round.zip"
ARCHIVED_ZIP = "SPF_individual_forecasts.zip"
ARCHIVED_URL = BASE + ARCHIVED_ZIP
DATES_FILE = "SPF_rounds_dates.pdf"
# Rounds whose CSV the ECB changed after publishing it: they are read from an Archive copy of the
# zip as published, never from today's zip. A copy is the zip as published only when the origin had
# not changed the file since the end of the round's results day (its x-archive-orig-last-modified):
# any later edition may carry the change. 2019Q2 ran 18-22 March 2019, before the March HICP flash,
# so it asked for HICP and core HICP in February and unemployment in January of 2020 and 2021 (the
# ECB's dataset description, note 6 of the 2026 edition). The copy of 2019-06-15 (Last-Modified
# 2019-04-10, a day before the results day) labels them 2020Feb/2021Feb and 2020Jan/2021Jan; the
# copy of 2021-01-28 (Last-Modified 2021-01-21) and every later one label them March and February,
# with the values unchanged. Until 2021-07-15 each edition rewrote every member, so member dates do
# not date a change before then; members added since (2021Q4 on) are dated before their results day
# and were never rewritten (2024Q2, the other Q2 round run before the March flash, prints March as
# published, and the ECB names 2019 as the only exception).
# This is not the comparison emit_round makes for every other round: there a later value is newer
# information, opened when a copy first shows it. Here the later labels are wrong (the forecasters
# were asked about February), so the comparison would serve them from the copy of 2021-01-28 and
# drop the labels the round asked about.
FIRST_PRINT_ROUNDS = frozenset({"2019Q2"})
# The first round served. Nobody checked earlier ones against what was public on their results day:
# the ECB offered the replies for download only from 2010, and today's zip holds 2016Q4 replies added
# after mid-2019 (core HICP 2017: 30 forecasters, 29 in the copy of 2019-06-15).
FIRST_ROUND = (2017, 1)
LICENSE_TAG = "ecb:free-use-cite-source:reproduce-accurately-cite-ecb-state-changes"
# Section titles as the CSVs print them (the text before ";"), and the topic each one is.
SECTIONS = {"INFLATION EXPECTATIONS": "HICP", "CORE INFLATION EXPECTATIONS": "CORE",
            "GROWTH EXPECTATIONS": "RGDP", "EXPECTED UNEMPLOYMENT RATE": "UNEM",
            "ASSUMPTIONS": None}
TOPIC_LABELS = {
    "HICP": "HICP inflation (all items), % change year on year",
    "CORE": "Core HICP inflation (excluding energy, food, alcohol and tobacco), % change year on year",
    "RGDP": "Real GDP growth, % change year on year",
    "UNEM": "Unemployment rate, % of the labour force",
}
UNITS = {"HICP": "% y/y", "CORE": "% y/y", "RGDP": "% y/y", "UNEM": "% of labour force"}
AGGREGATE = "mean across the round's forecasters (individual replies are not served)"
_ROUND = re.compile(r"(\d{4})Q([1-4])")
_DATES_ROW = re.compile(r"(\d{4}Q[1-4])\s+(\d\d)/(\d\d)/(\d{4})\s+(\d\d)/(\d\d)/(\d{4})"
                        r"\s+(\d\d)/(\d\d)/(\d{4})")
_TARGET = re.compile(r"(\d{4})(?:Q[1-4]|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)?")
_BIN = re.compile(r"(?:F(N?\d+_\d))?(?:T(N?\d+_\d))?")
_NUMBER = re.compile(r"-?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?")


class SectionError(ValueError):
    """A round's CSV holds a section or header this Adapter does not know: the round fails closed."""


@dataclass(frozen=True)
class ArchiveCopy:
    """An Archive copy of the older zip that acquire.py captured."""

    capture: CapturedArtifact
    time: datetime                  # the capture the Archive served (copy_time of its url)
    edited: datetime | None         # the origin's Last-Modified at that capture
    archive: zipfile.ZipFile
    parsed: dict[str, dict[tuple[str, str], Replies]] = field(default_factory=dict, compare=False)

    def replies(self, round_name: str) -> dict[tuple[str, str], Replies]:
        """The copy's replies for the round, read once, when first needed; raises as
        ``parse_round`` does."""
        if round_name not in self.parsed:
            text = self.archive.read(f"{round_name}.csv").decode("utf-8-sig")
            self.parsed[round_name] = parse_round(text, round_name)
        return self.parsed[round_name]


@dataclass
class Replies:
    """One round's replies for one topic and target period."""

    codes: list[str]                # the section header's bin codes, as printed
    labels: list[str]               # their readable ranges (``bin_labels``)
    points: list[float] = field(default_factory=list)
    distributions: list[list[float]] = field(default_factory=list)


def round_key(text: str) -> tuple[int, int]:
    match = _ROUND.fullmatch(text.strip().replace(":", ""))
    if not match:
        raise ValueError(f"not a round: {text!r} (expected e.g. 2024Q3)")
    return int(match[1]), int(match[2])


def round_label(key: tuple[int, int]) -> str:
    return f"{key[0]}Q{key[1]}"


def selected_rounds(selection: dict[str, Any]) -> list[str]:
    """Every round from ``start_round`` to ``end_round``, inclusive, oldest first."""
    start, end = round_key(selection["start_round"]), round_key(selection["end_round"])
    if start < FIRST_ROUND:
        raise ValueError(f"ecb-spf serves rounds from {round_label(FIRST_ROUND)}: earlier rounds were "
                         "not checked against what was public on their results day (the replies were "
                         "downloadable only from 2010, and today's zip holds 2016Q4 replies added in 2019)")
    if end < start:
        raise ValueError("end_round is before start_round")
    rounds, (year, quarter) = [], start
    while (year, quarter) <= end:
        rounds.append(round_label((year, quarter)))
        year, quarter = (year + 1, 1) if quarter == 4 else (year, quarter + 1)
    return rounds


def results_days(calendar: Path) -> dict[str, date]:
    """The results-published day of each round in the ECB's calendar PDF (rows without one, the
    "not published" rounds of 1999, are left out)."""
    text = "\n".join(page.extract_text() for page in PdfReader(calendar).pages)
    return {row[1]: date(int(row[10]), int(row[9]), int(row[8])) for row in _DATES_ROW.finditer(text)}


def horizon(round_name: str, target: str) -> str:
    """"calendar year", "rolling" (a month or quarter a fixed distance ahead) or "longer term"
    (the year four or five years ahead)."""
    year = target[:4]                  # parse_round admits only targets _TARGET matches
    if target != year:
        return "rolling"
    return "longer term" if int(year) - round_key(round_name)[0] >= 4 else "calendar year"


def _bound(code: str) -> float:
    return float(code.replace("N", "-").replace("_", "."))


def _text(code: str) -> str:
    return code.replace("N", "-").replace("_", ".")


def bin_labels(codes: list[str]) -> list[str]:
    """A readable range for each bin code, in order: ``FN0_7TN0_3`` is "-0.7 to -0.3",
    ``F4_8`` "4.8 or above". An open lower bin (``T4_0``) is "below 4.0" when the next bin starts
    at 4.0 and "4.0 or below" when it starts above (``TN0_8`` before ``FN0_7TN0_3``)."""
    parts = []
    for code in codes:
        match = _BIN.fullmatch(code)
        if not match or not (match[1] or match[2]):
            raise SectionError(f"bin code {code!r}")
        parts.append((match[1], match[2]))
    labels = []
    for index, (low, high) in enumerate(parts):
        if low and high:
            labels.append(f"{_text(low)} to {_text(high)}")
        elif low:
            labels.append(f"{_text(low)} or above")
        else:
            following = parts[index + 1][0] if index + 1 < len(parts) else None
            below = following is not None and _bound(following) == _bound(high)
            labels.append(f"below {_text(high)}" if below else f"{_text(high)} or below")
    return labels


def percentile(values: list[float], share: float) -> float:
    """numpy.percentile's default (linear interpolation between the closest ranks)."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * share
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _number(cell: str, where: str) -> float | None:
    if cell == "":
        return None
    if not _NUMBER.fullmatch(cell):
        raise SectionError(f"{where}: {cell!r} is not a number")
    return float(cell)


def parse_round(text: str, round_name: str) -> dict[tuple[str, str], Replies]:
    """One round's CSV as {(topic, target): Replies}, in file order.

    An unknown section title, a header that does not start ``TARGET_PERIOD,FCT_SOURCE,POINT``, an
    unknown bin code, a data row before any header or without a forecaster, or a cell that is not
    a number raises ``SectionError``.
    """
    groups: dict[tuple[str, str], Replies] = {}
    topic: str | None = None
    header: list[str] | None = None
    in_section = False
    for row in csv.reader(io.StringIO(text)):
        cells = [cell.strip() for cell in row]
        if not any(cells):
            continue
        first = cells[0]
        if first == "TARGET_PERIOD":
            if not in_section:
                raise SectionError("header before any section title")
            header = [cell for cell in cells if cell]
            if topic is not None and header[:3] != ["TARGET_PERIOD", "FCT_SOURCE", "POINT"]:
                raise SectionError(f"header {header[:3]}")
            continue
        if not _TARGET.fullmatch(first):
            title = first.split(";")[0].strip()
            if title not in SECTIONS:
                raise SectionError(f"unknown section {first!r}")
            topic, header, in_section = SECTIONS[title], None, True
            continue
        if header is None:
            raise SectionError(f"row {first} before a header")
        if topic is None:
            continue                       # the assumptions section: recognised, not served yet
        if len(cells) < 3:
            raise SectionError(f"{round_name} {topic} {first}: a row without a forecaster")
        codes = header[3:]
        group = groups.get((topic, first))
        if group is None:
            group = groups[(topic, first)] = Replies(codes, bin_labels(codes))
        if group.codes != codes:
            raise SectionError(f"{topic} {first}: two headers")
        where = f"{round_name} {topic} {first} forecaster {cells[1]}"
        values = cells[2:len(header)] + [""] * (len(header) - len(cells))
        if any(cell for cell in cells[len(header):]):
            raise SectionError(f"{where}: cells past the header")
        point = _number(values[0], where)
        bins = [_number(cell, where) for cell in values[1:]]
        if point is not None:
            group.points.append(point)
        # A distribution is given when a bin holds a positive probability; a reply of zeros in
        # every bin gave none (the ECB's own averages leave it out too, e.g. 2018Q1).
        if any(value for value in bins):
            group.distributions.append([value or 0.0 for value in bins])
    return groups


def consensus_payload(round_name: str, topic: str, target: str, replies: Replies,
                      published: date) -> dict[str, Any]:
    points, distributions = replies.points, replies.distributions
    buckets = []
    if distributions:
        buckets = [{"source_range": code, "range": label,
                    "probability_percent": sum(d[index] for d in distributions) / len(distributions)}
                   for index, (code, label) in enumerate(zip(replies.codes, replies.labels, strict=True))]
    year, quarter = round_key(round_name)
    return {
        "round": f"{year}:Q{quarter}", "topic": topic, "topic_label": TOPIC_LABELS[topic],
        "target_period": target, "horizon": horizon(round_name, target),
        "mean_point": sum(points) / len(points) if points else None,
        "n_point": len(points),
        "p25_point": percentile(points, 0.25) if points else None,
        "p75_point": percentile(points, 0.75) if points else None,
        "n_distribution": len(distributions),
        "buckets": buckets,
        "unit": UNITS[topic], "probability_unit": "percent", "aggregate": AGGREGATE,
        "results_published": published.isoformat(),
    }


class EcbSpfAdapter:
    """Read the zip, the round calendar and the Archive's copies of the zip; emit one consensus
    Record per round, topic and target."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.rounds = selected_rounds(self.selection)
        if "listing" not in self.selection or "copies" not in self.selection:
            raise ValueError("an ecb-spf selection names the Archive's listing and copies of the zip "
                             "(acquire.py writes them): without them no round can be checked")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.rounds[-1])
        try:
            dates = recorder.load(DATES_FILE)
            days = results_days(dates.path)
        except (OSError, ValueError, KeyError, PdfReadError) as error:   # missing or unreadable
            recorder.gap(DATES_FILE, f"capture_unavailable:{type(error).__name__}")
            return recorder.finish()
        dated = [name for name in self.rounds if name in days]
        ends = {name: end_of_day(days[name], ZONE) for name in dated}
        windowed = bool(dated) and all(ends[a] < ends[b] for a, b in pairwise(dated))
        if windowed:
            recorder.window(ends)
        for name in self.rounds:
            if name not in days:
                recorder.gap(DATES_FILE, "no_results_day_in_calendar", vintage_range=(name, name))
        first_period = dated[0] if windowed else None
        try:
            capture = recorder.load(ZIP_FILE)
            archive = zipfile.ZipFile(capture.path)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
            recorder.gap(ZIP_FILE, f"capture_unavailable:{type(error).__name__}", period=first_period)
            return recorder.finish()
        try:
            listed = recorder.load(self.selection["listing"])
            listing = read_listing(listed.path)
            listed_from, asked_to = listing_span(listed.requested_url)
            # A listing knows no capture made after it was fetched, whatever day it asked up to.
            listed_to = min(asked_to, listed.captured_at)
        except (OSError, ValueError, KeyError) as error:
            recorder.gap(self.selection["listing"], f"capture_unavailable:{type(error).__name__}",
                         period=first_period)
            return recorder.finish()
        copies, missing = self._copies(recorder, listing)
        with archive:
            for name in dated:
                period = name if windowed else None
                began = end_of_day(days[name] - timedelta(days=1), ZONE)
                # The comparison sees only the copies the listing covers. It must run from before
                # the round's results day began to at least our capture of today's zip; a shorter
                # one could leave every copy unseen and open today's values on the results day.
                if listed_from > began or listed_to < capture.captured_at:
                    recorder.gap(listed.locator, "archive_listing_does_not_cover", period=period)
                    continue
                holders = [copy for copy in copies if f"{name}.csv" in copy.archive.namelist()]
                if name in FIRST_PRINT_ROUNDS:
                    self._first_print(recorder, name, holders, days[name], dates, period)
                    continue
                # A copy the Archive listed but we could not read, taken from the results day on
                # and before the earliest copy we have of the round, might have been the earliest:
                # the comparison would be against a later state, and a change could pass unseen.
                unseen = [row for row in missing
                          if row.time > began and (not holders or row.time < holders[0].time)]
                if unseen:
                    recorder.gap(copy_url(unseen[0].timestamp, ARCHIVED_URL), "archive_copy_missing",
                                 period=period)
                    continue
                emit_round(recorder, name, capture, archive, holders, days[name], dates, period)
        return recorder.finish()

    def _copies(self, recorder: RunRecorder,
                listing: list[CdxRow]) -> tuple[list[ArchiveCopy], list[CdxRow]]:
        """The Archive copies acquire.py captured, oldest first, and the listing's copies (each
        content once) that are not among them: ones the Archive refused or cut, or that cannot be
        read now, which the rounds depending on them turn into Gaps. A named copy that cannot be
        read is a Gap of its own too; it falls in no round, since its time cannot be read either."""
        copies, digests = [], set()
        for filename in self.selection["copies"]:
            try:
                capture = recorder.load(filename)
                body = read_copy(recorder.load, filename)
                edited = origin_last_modified(recorder.load, filename)
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(filename, f"capture_unavailable:{type(error).__name__}")
                continue
            digests.add(_digest(capture.path.read_bytes()))
            copies.append(ArchiveCopy(capture, copy_time(capture.url), edited,
                                      zipfile.ZipFile(io.BytesIO(body))))
        missing = [row for row in first_of_each_content(listing) if row.digest not in digests]
        return sorted(copies, key=lambda copy: copy.time), missing

    def _first_print(self, recorder: RunRecorder, name: str, holders: list[ArchiveCopy],
                     published: date, dates: CapturedArtifact, period: str | None) -> None:
        """Round ``name`` from the earliest copy that holds it, if that copy is the zip as
        published: the origin had not changed the file since the end of the results day. A later
        copy is of that edition or a later one, so it is never tried; today's zip never is."""
        if not holders:
            recorder.gap(f"{ARCHIVED_ZIP}:{name}.csv", "first_print_not_captured", period=period)
            return
        first = holders[0]
        if first.edited is None or first.edited > end_of_day(published, ZONE):
            recorder.gap(first.capture.locator, "first_print_unproven", period=period)
            return
        emit_round(recorder, name, first.capture, first.archive, [], published, dates, period)


def emit_round(recorder: RunRecorder, name: str, capture: CapturedArtifact,
               archive: zipfile.ZipFile, holders: list[ArchiveCopy], published: date,
               dates: CapturedArtifact, period: str | None) -> None:
    """Every Record of round ``name`` from its CSV in ``archive``, or one Gap when the CSV is
    missing or not understood (the whole round fails closed).

    A Record opens at the end of the results day when the earliest of ``holders`` (the Archive's
    copies holding the round, oldest first) gives the same values. One it does not give, or gives
    with other values, became public later: it opens when the first later copy shows its values,
    with that copy as evidence, or is a Gap when none does. Its earlier values are not served.
    """
    member = f"{name}.csv"
    if member not in archive.namelist():
        recorder.gap(f"{capture.locator}:{member}", "round_csv_missing", period=period)
        return
    try:
        groups = parse_round(archive.read(member).decode("utf-8-sig"), name)
    except (SectionError, UnicodeDecodeError) as error:
        recorder.gap(f"{capture.locator}:{member}", f"unrecognised_round:{error}", period=period)
        return
    if not groups:          # only the assumptions section, or titles without rows
        recorder.gap(f"{capture.locator}:{member}", "unrecognised_round:no forecasts", period=period)
        return
    try:
        earliest = holders[0].replies(name) if holders else None
    except (SectionError, UnicodeDecodeError) as error:    # no comparison: the round fails closed
        recorder.gap(f"{holders[0].capture.locator}:{member}", f"unrecognised_round:{error}", period=period)
        return
    results_day = (end_of_day(published, ZONE), AvailabilityEvidence(
        "day", "source_declared_time",
        f"{dates.url}#round={name};results_published={published.isoformat()}", ZONE))
    for key, replies in groups.items():
        payload = consensus_payload(name, *key, replies, published)
        opened: tuple[datetime, AvailabilityEvidence] | None = results_day
        if earliest is not None and not _shows(earliest, key, payload, name, published):
            opened = _first_showing(recorder, holders[1:], f"{capture.locator}:{member}", key,
                                    payload, name, published, period)
        if opened is not None:
            recorder.record(consensus_record(name, *key, payload, capture, opened))


def _first_showing(recorder: RunRecorder, later: list[ArchiveCopy], locator: str,
                   key: tuple[str, str], payload: dict[str, Any], round_name: str,
                   published: date, period: str | None) -> tuple[datetime, AvailabilityEvidence] | None:
    """When the first of the ``later`` copies that shows ``payload``'s values was captured, with
    that copy as evidence; None after a Gap when none does, or when a copy that might be the one
    cannot be read (the copies after it are not tried: they could only open the Record later)."""
    where = f"{key[0]}:{key[1]}"
    for copy in later:
        try:
            then = copy.replies(round_name)
        except (SectionError, UnicodeDecodeError) as error:
            recorder.gap(f"{copy.capture.locator}:{round_name}.csv#{where}",
                         f"unrecognised_round:{error}", period=period)
            return None
        if _shows(then, key, payload, round_name, published):
            return copy.time, AvailabilityEvidence("exact", "exact_payload_capture", copy.capture.url)
    recorder.gap(f"{locator}#{where}", "changed_after_results_day", period=period)
    return None


def listing_span(requested_url: str) -> tuple[datetime, datetime]:
    """The first and last instant an Archive listing of the older zip covers, read from the request
    that fetched it (``from`` and ``to`` are whole UTC days). A listing of any other URL raises."""
    query = {name: values[0] for name, values in parse_qs(urlsplit(requested_url).query).items()}
    if query.get("url") != ARCHIVED_URL or query.get("matchType") != "exact":
        raise ValueError(f"not an Archive listing of {ARCHIVED_URL}: {requested_url}")
    first = datetime.strptime(query["from"], "%Y%m%d").replace(tzinfo=UTC)
    last = datetime.strptime(query["to"], "%Y%m%d").replace(tzinfo=UTC) + timedelta(days=1)
    return first, last - timedelta(microseconds=1)


def _shows(groups: dict[tuple[str, str], Replies], key: tuple[str, str], payload: dict[str, Any],
           round_name: str, published: date) -> bool:
    """Whether a copy's replies for the round give ``payload``'s values for ``key``: the same bin
    codes, and every number equal within 1e-6 (the 2019 copies print 10 digits, today's zip 11)."""
    if key not in groups:
        return False
    then = consensus_payload(round_name, *key, groups[key], published)

    def numbers(values: dict[str, Any]) -> list[float | int | None]:
        return [values["mean_point"], values["n_point"], values["p25_point"], values["p75_point"],
                values["n_distribution"], *(b["probability_percent"] for b in values["buckets"])]

    return ([b["source_range"] for b in then["buckets"]] == [b["source_range"] for b in payload["buckets"]]
            and all(a == b or (a is not None and b is not None and abs(a - b) <= 1e-6)
                    for a, b in zip(numbers(then), numbers(payload), strict=True)))


def _digest(body: bytes) -> str:
    """The Archive's CDX digest of a copy's bytes as stored (base32 SHA-1)."""
    return base64.b32encode(hashlib.sha1(body).digest()).decode()


def consensus_record(round_name: str, topic: str, target: str, payload: dict[str, Any],
                     capture: CapturedArtifact,
                     opened: tuple[datetime, AvailabilityEvidence]) -> Record:
    key = f"{round_name}:{topic}:{target}"
    return Record(
        record_id=f"{SOURCE_ID}:{key}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=key, vintage_key="published", native_order=None,
        available_at=opened[0], availability=opened[1],
        payload_kind="survey_consensus", payload=payload,
        provenance={**capture.as_provenance(), "member": f"{round_name}.csv"},
        license_tag=LICENSE_TAG,
    )
