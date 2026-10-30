"""TSA checkpoint throughput: one Record per day and version (see README.md)."""

from __future__ import annotations

import gzip
import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.snapshot_rows import Snapshot, changes, tombstone
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record

SOURCE_ID = "tsa-throughput"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "tsa-throughput-v1"
LICENSE_TAG = "tsa:public-passenger-volumes:attribute-tsa"
_TABLE = re.compile(r"<table\b[^>]*>(.*?)</table>", re.IGNORECASE | re.DOTALL)
_TR = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
_CELL = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.IGNORECASE | re.DOTALL)
_TAGS = re.compile(r"<[^>]+>")
_US_DATE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")
_PROSE = re.compile(r"(\d{1,2}/\d{1,2}/\d{4}) ([\d,]+) ([\d,]+)")
_YEAR = re.compile(r"20\d\d")


def _open(body: bytes) -> str:
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body.decode("utf-8-sig")


def _instant(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _text(cell: str) -> str:
    cleaned = cell.replace("&nbsp;", " ").replace("&#160;", " ").replace("\xa0", " ")
    return " ".join(_TAGS.sub(" ", cleaned).split())


def _us_date(value: str) -> date | None:
    match = _US_DATE.fullmatch(value.strip())
    if match is None:
        return None
    month, day, year = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _commas(value: str) -> int | None:
    cleaned = value.strip().replace(",", "")
    if not cleaned.isdigit():
        return None
    return int(cleaned)


def _date_table(html: str) -> tuple[list[str], list[list[str]]] | None:
    """The header and body of the first table whose first cell is Date."""
    for table in _TABLE.findall(html):
        rows = []
        for raw in _TR.findall(table):
            cells = [_text(cell) for cell in _CELL.findall(raw)]
            if any(cells):
                rows.append(cells)
        for index, row in enumerate(rows):
            if row and row[0].lower() == "date":
                return row, rows[index + 1:]
    return None


def _map_columns(body: list[list[str]], count: int) -> dict[date, tuple[int, int]]:
    """Column k holds the printed day minus 364*k days. An empty cell is dropped.

    The value's second item is the column offset. Offset 0 is the printed day and is a
    row of that year's table. A later column is that one cell, not a full year.
    """
    found: dict[date, tuple[int, int]] = {}
    for cells in body:
        if not cells:
            continue
        shown = _us_date(cells[0])
        if shown is None:
            continue
        for offset in range(count):
            if offset + 1 >= len(cells):
                continue
            value = _commas(cells[offset + 1])
            if value is None:
                continue
            found[shown - timedelta(days=364 * offset)] = (value, offset)
    return found


def layout_2025_numbers(html: str) -> dict[date, tuple[int, int]] | None:
    """Date plus one Numbers column (the 2025 pages)."""
    parsed = _date_table(html)
    if parsed is None:
        return None
    header, body = parsed
    values = header[1:]
    if len(values) != 1 or values[0].lower() != "numbers":
        return None
    return _map_columns(body, 1) or None


def layout_2021_labeled(html: str) -> dict[date, tuple[int, int]] | None:
    """Headers such as ``2021 Traveler Throughput`` (the 2021 pages)."""
    parsed = _date_table(html)
    if parsed is None:
        return None
    header, body = parsed
    values = header[1:]
    if not values or not all("traveler throughput" in cell.lower() for cell in values):
        return None
    if not any(_YEAR.search(cell) for cell in values):
        return None
    return _map_columns(body, len(values)) or None


def layout_2020(html: str) -> dict[date, tuple[int, int]] | None:
    """The 2020 weekday pair: a two-column throughput table, or the same pair in prose."""
    parsed = _date_table(html)
    if parsed is None:
        return _prose(html) or None
    header, body = parsed
    values = header[1:]
    if len(values) != 2 or any(_YEAR.search(cell) for cell in values):
        return None
    if not all("traveler throughput" in cell.lower() for cell in values):
        return None
    return _map_columns(body, 2) or None


def _prose(html: str) -> dict[date, tuple[int, int]] | None:
    text = " ".join(_text(html).split())
    found: dict[date, tuple[int, int]] = {}
    for match in _PROSE.finditer(text):
        shown = _us_date(match.group(1))
        current, prior = _commas(match.group(2)), _commas(match.group(3))
        if shown is None or current is None or prior is None:
            continue
        found[shown] = (current, 0)
        found[shown - timedelta(days=364)] = (prior, 1)
    return found or None


def _year_columns(html: str, count: int) -> dict[date, tuple[int, int]] | None:
    parsed = _date_table(html)
    if parsed is None:
        return None
    header, body = parsed
    values = header[1:]
    if len(values) != count or any("traveler" in cell.lower() for cell in values):
        return None
    if not all(_YEAR.fullmatch(cell.strip()) for cell in values):
        return None
    return _map_columns(body, count) or None


def layout_2023_five_years(html: str) -> dict[date, tuple[int, int]] | None:
    """Date plus five bare year columns (the 2023 pages)."""
    return _year_columns(html, 5)


def layout_2022_four_years(html: str) -> dict[date, tuple[int, int]] | None:
    """Date plus four bare year columns (the 2022 pages)."""
    return _year_columns(html, 4)


def layout_2024_two_years(html: str) -> dict[date, tuple[int, int]] | None:
    """Date plus two bare year columns (the 2024 pages)."""
    return _year_columns(html, 2)


_LAYOUTS = (
    ("2025-numbers", layout_2025_numbers),
    ("2021-labeled", layout_2021_labeled),
    ("2020-weekday", layout_2020),
    ("2023-years", layout_2023_five_years),
    ("2022-years", layout_2022_four_years),
    ("2024-years", layout_2024_two_years),
)


def extract(html: str) -> tuple[str, dict[date, tuple[int, int]]] | None:
    """The first layout that matches. None when none do: the caller must not invent rows."""
    for name, parser in _LAYOUTS:
        found = parser(html)
        if found:
            return name, found
    return None


class TsaThroughputAdapter:
    """Wayback copies of the passenger table. A changed day is a new version of that year."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        layouts: list[str] = []
        series, carried = self._series(recorder, layouts)
        seen: set[str] = set()
        history: dict[str, list[tuple[datetime, int]]] = defaultdict(list)
        for snapshots in series.values():
            for change in changes(snapshots):
                if change.deleted:
                    recorder.record(tombstone(
                        SOURCE_ID, ARCHETYPE, change.key, change.snapshot, LICENSE_TAG,
                        payload={"since": change.snapshot.vintage_key}))
                    continue
                row = dict(change.row or {})
                self._row(recorder, change.key, int(row["travelers"]), change.snapshot,
                          first=change.key not in seen)
                seen.add(change.key)
                history[change.key].append((change.snapshot.available_at, int(row["travelers"])))
        for key, travelers, snapshot in carried:
            if _standing(history, key, snapshot.available_at) == travelers:
                continue
            self._row(recorder, key, travelers, snapshot, first=key not in seen)
            seen.add(key)
            history[key].append((snapshot.available_at, travelers))
        return recorder.finish(extras={"layouts": layouts} if layouts else None)

    def _row(self, recorder: RunRecorder, key: str, travelers: int, snapshot: Snapshot,
             *, first: bool) -> None:
        payload = {"date": key, "travelers": travelers, "first_captured": first,
                   "since": snapshot.vintage_key}
        recorder.record(Record(
            record_id=f"{SOURCE_ID}:{key}:{snapshot.vintage_key}", source_id=SOURCE_ID,
            archetype=ARCHETYPE, logical_key=key, vintage_key=snapshot.vintage_key,
            native_order=snapshot.order, available_at=snapshot.available_at,
            availability=snapshot.availability, payload_kind="row", payload=payload,
            provenance=dict(snapshot.provenance), license_tag=LICENSE_TAG))

    def _series(self, recorder: RunRecorder, layouts: list[str],
                ) -> tuple[dict[int, list[Snapshot]], list[tuple[str, int, Snapshot]]]:
        # Offset 0 is that year's table. A later column is one earlier day, not a second
        # copy of that year's table, so it cannot delete days the page does not print.
        series: dict[int, list[Snapshot]] = defaultdict(list)
        carried: list[tuple[str, int, Snapshot]] = []
        items = sorted(self.selection.get("snapshots") or [], key=lambda one: one.get("captured_at") or "")
        for item in items:
            parsed = self._snapshot(recorder, item, layouts)
            if parsed is None:
                continue
            captured, evidence, provenance, primary, secondary = parsed
            opened = _instant(captured)
            for year, rows in primary.items():
                series[year].append(Snapshot(
                    vintage_key=captured, order=captured, available_at=opened,
                    availability=evidence, provenance=provenance, rows=rows))
            page = Snapshot(vintage_key=captured, order=captured, available_at=opened,
                            availability=evidence, provenance=provenance)
            carried.extend((day, travelers, page) for day, travelers in secondary.items())
        return series, carried

    def _snapshot(self, recorder: RunRecorder, item: dict[str, Any], layouts: list[str],
                  ) -> tuple[str, AvailabilityEvidence, dict[str, Any], dict[int, dict[str, Any]],
                             dict[str, int]] | None:
        filename = item.get("filename")
        captured = item.get("captured_at")
        if not isinstance(filename, str) or not isinstance(captured, str):
            recorder.gap(filename if isinstance(filename, str) else None, "snapshot_invalid")
            return None
        try:
            capture = recorder.load(filename)
            parsed = extract(_open(capture.path.read_bytes()))
        except (OSError, ValueError, KeyError, TypeError, UnicodeError, gzip.BadGzipFile):
            recorder.gap(filename, "snapshot_invalid")
            return None
        if parsed is None:
            recorder.gap(filename, "unknown_layout")
            return None
        name, found = parsed
        layouts.append(name)
        chosen = self.selection.get("dates")
        dates = set(chosen) if isinstance(chosen, list) else None
        primary: dict[int, dict[str, Any]] = defaultdict(dict)
        secondary: dict[str, int] = {}
        for day, (travelers, offset) in found.items():
            if dates is not None and day.isoformat() not in dates:
                continue
            if offset == 0:
                primary[day.year][day.isoformat()] = {"date": day.isoformat(), "travelers": travelers}
            else:
                secondary[day.isoformat()] = travelers
        evidence = AvailabilityEvidence(
            "exact", "exact_payload_capture", f"{capture.url}#captured_at={captured}")
        return captured, evidence, capture.as_provenance(), primary, secondary


def _standing(history: dict[str, list[tuple[datetime, int]]], key: str, when: datetime) -> int | None:
    """The value already emitted for ``key`` at or before ``when``."""
    values = [travelers for opened, travelers in history.get(key, ()) if opened <= when]
    if not values:
        return None
    return values[-1]
