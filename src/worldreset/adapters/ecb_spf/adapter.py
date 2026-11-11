"""ECB Survey of Professional Forecasters: one consensus Record per round, topic and target period.

The ECB publishes every round's anonymous replies in ``SPF_individual_forecasts.zip``, one CSV
per round (``2026Q3.csv``). Each CSV holds up to five sections, each a title line, its own header
(``TARGET_PERIOD,FCT_SOURCE,POINT,<bins>``) and one row per forecaster and target period:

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
ECB's own calendar ``SPF_rounds_dates.pdf``. A selection names a range of rounds:

    {"start_round": "2024Q3", "end_round": "2024Q4"}
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "ecb-spf"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "ecb-spf-v2"      # raise it whenever a parsing or time rule changes
ZONE = "Europe/Berlin"
ZIP_FILE = "SPF_individual_forecasts.zip"
DATES_FILE = "SPF_rounds_dates.pdf"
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
    if end < start:
        raise ValueError("end_round is before start_round")
    rounds, (year, quarter) = [], start
    while (year, quarter) <= end:
        rounds.append(round_label((year, quarter)))
        year, quarter = (year + 1, 1) if quarter == 4 else (year, quarter + 1)
    return rounds


def published_days(text: str) -> dict[str, date]:
    """The results-published day of each round in the calendar's text (rows without one, the
    "not published" rounds of 1999, are left out)."""
    days = {}
    for row in _DATES_ROW.finditer(text):
        days[row[1]] = date(int(row[10]), int(row[9]), int(row[8]))
    return days


def horizon(round_name: str, target: str) -> str:
    """"calendar year", "rolling" (a month or quarter a fixed distance ahead) or "longer term"
    (the year four or five years ahead)."""
    match = _TARGET.fullmatch(target)
    if not match:
        raise SectionError(f"target period {target!r}")
    if target != match[1]:
        return "rolling"
    return "longer term" if int(match[1]) - round_key(round_name)[0] >= 4 else "calendar year"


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


def parse_round(text: str, round_name: str) -> dict[tuple[str, str], dict[str, Any]]:
    """One round's CSV as {(topic, target): {"codes", "points", "distributions"}}, in file order.

    An unknown section title, a header that does not start ``TARGET_PERIOD,FCT_SOURCE,POINT``,
    a data row before any header or a cell that is not a number raises ``SectionError``.
    """
    groups: dict[tuple[str, str], dict[str, Any]] = {}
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
        codes = header[3:]
        group = groups.setdefault((topic, first), {"codes": codes, "points": [], "distributions": []})
        if group["codes"] != codes:
            raise SectionError(f"{topic} {first}: two headers")
        where = f"{round_name} {topic} {first} forecaster {cells[1] if len(cells) > 1 else '?'}"
        values = cells[2:len(header)] + [""] * (len(header) - len(cells))
        if any(cell for cell in cells[len(header):]):
            raise SectionError(f"{where}: cells past the header")
        point = _number(values[0], where)
        bins = [_number(cell, where) for cell in values[1:]]
        if point is not None:
            group["points"].append(point)
        # A distribution is given when a bin holds a positive probability; a reply of zeros in
        # every bin gave none (the ECB's own averages leave it out too, e.g. 2018Q1).
        if any(value for value in bins):
            group["distributions"].append([value or 0.0 for value in bins])
    return groups


def consensus_payload(round_name: str, topic: str, target: str, group: dict[str, Any],
                      published: date) -> dict[str, Any]:
    points, distributions, codes = group["points"], group["distributions"], group["codes"]
    labels = bin_labels(codes)
    buckets = [{"source_range": code, "range": label,
                "probability_percent": (sum(d[index] for d in distributions) / len(distributions)
                                        if distributions else None)}
               for index, (code, label) in enumerate(zip(codes, labels))]
    year, quarter = round_key(round_name)
    return {
        "round": f"{year}:Q{quarter}", "topic": topic, "topic_label": TOPIC_LABELS[topic],
        "target_period": target, "horizon": horizon(round_name, target),
        "mean_point": sum(points) / len(points) if points else None,
        "n_point": len(points),
        "p25_point": percentile(points, 0.25) if points else None,
        "p75_point": percentile(points, 0.75) if points else None,
        "n_distribution": len(distributions),
        "buckets": buckets if distributions else [],
        "unit": UNITS[topic], "probability_unit": "percent", "aggregate": AGGREGATE,
        "results_published": published.isoformat(),
    }


class EcbSpfAdapter:
    """Read the zip and the round calendar; emit one consensus Record per round, topic, target."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.rounds = selected_rounds(self.selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.rounds[-1])
        try:
            dates = recorder.load(DATES_FILE)
            text = "\n".join(page.extract_text() or "" for page in PdfReader(dates.path).pages)
            days = published_days(text)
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
        try:
            capture = recorder.load(ZIP_FILE)
            archive = zipfile.ZipFile(capture.path)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
            recorder.gap(ZIP_FILE, f"capture_unavailable:{type(error).__name__}",
                         period=dated[0] if windowed else None)
            return recorder.finish()
        members = set(archive.namelist())
        with archive:
            for name in dated:
                member = f"{name}.csv"
                if member not in members:
                    recorder.gap(f"{capture.locator}:{member}", "round_csv_missing",
                                 period=name if windowed else None)
                    continue
                try:
                    groups = parse_round(archive.read(member).decode("utf-8-sig"), name)
                except (SectionError, UnicodeDecodeError) as error:
                    recorder.gap(f"{capture.locator}:{member}", f"unrecognised_round:{error}",
                                 period=name if windowed else None)
                    continue
                for (topic, target), group in groups.items():
                    recorder.record(consensus_record(name, topic, target, group, days[name],
                                                     capture, dates))
        return recorder.finish()


def consensus_record(round_name: str, topic: str, target: str, group: dict[str, Any],
                     published: date, capture: Any, dates: Any) -> Record:
    key = f"{round_name}:{topic}:{target}"
    return Record(
        record_id=f"{SOURCE_ID}:{key}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=key, vintage_key="published", native_order=None,
        available_at=end_of_day(published, ZONE),
        availability=AvailabilityEvidence(
            "day", "source_declared_time",
            f"{dates.url}#round={round_name};results_published={published.isoformat()}", ZONE),
        payload_kind="survey_consensus",
        payload=consensus_payload(round_name, topic, target, group, published),
        provenance={**capture.as_provenance(), "member": f"{round_name}.csv"},
        license_tag=LICENSE_TAG,
    )
