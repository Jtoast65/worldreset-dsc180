"""ECB euro foreign exchange reference rates from the ECB's history file (see README.md).

One Record per currency and rate date: the reference rate as the ECB prints it (units of the
currency per euro), visible at 16:00 Europe/Berlin on the rate date. A selection names a range of
rate days:

    {"start_day": "2022-02-24", "end_day": "2022-03-04"}

``acquire.py`` saves the whole history, ``eurofxref-hist.zip`` (one CSV, a row per rate date and
a column per currency, 1999 on). A currency opens on the first day the ECB quotes it inside the
replay window (on or after ``WINDOW_START``); from then on ``N/A`` is a Record of kind ``missing`` (not published),
never 0 or a carried-forward rate. Days before that first quote give no Records: a row per day
for a currency not yet quoted would tell an agent that it is quoted later (ISK, back on
2018-02-01). A currency ``N/A`` throughout the window (a legacy currency replaced by the euro
before 2017) gives no Records at all.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, time, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local

SOURCE_ID = "ecb-fx"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "ecb-fx-v3"      # raise it whenever a parsing or time rule changes
ZONE = "Europe/Berlin"
RELEASE_TIME = time(16, 0)
HISTORY_FILE = "eurofxref-hist.zip"
MEMBER = "eurofxref-hist.csv"
LICENSE_TAG = "ecb:free-use-cite-source:reproduce-accurately-cite-ecb-state-changes"
LABEL = "ECB euro reference rate (not a market close)"
# The replay window's first day. A currency opens at its first quote on or after it; this never
# depends on the selection, so every run treats a currency alike. Rows before it are not read:
# the legacy currencies' pre-euro rates would otherwise open them in 1999.
WINDOW_START = date(2017, 1, 1)
NOT_PUBLISHED = "N/A"
_RATE = re.compile(r"\d+(\.\d+)?")


def selected_days(selection: dict[str, Any]) -> tuple[date, date]:
    start, end = date.fromisoformat(selection["start_day"]), date.fromisoformat(selection["end_day"])
    if end < start:
        raise ValueError("end_day is before start_day")
    return start, end


class EcbFxAdapter:
    """Read the history file and emit one Record per currency and selected rate date."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.start, self.end = selected_days(self.selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        days = [self.start + timedelta(n) for n in range((self.end - self.start).days + 1)]
        recorder.window({day.isoformat(): at_local(day, RELEASE_TIME, ZONE) for day in days})
        try:
            capture = recorder.load(HISTORY_FILE)
            with zipfile.ZipFile(capture.path) as archive:
                text = archive.read(MEMBER).decode("utf-8-sig")
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
            recorder.gap(HISTORY_FILE, f"capture_unavailable:{type(error).__name__}",
                         period=self.start.isoformat())
            return recorder.finish()
        rows = [row for row in csv.reader(io.StringIO(text)) if row and row[0].strip()]
        header = [name.strip() for name in rows[0]] if rows else []
        if header[:1] != ["Date"]:
            recorder.gap(capture.locator, "unrecognised_header", period=self.start.isoformat())
            return recorder.finish()
        currencies = [(index, name) for index, name in enumerate(header) if index and name]
        table: list[tuple[date, list[str]]] = []
        for row in rows[1:]:
            try:
                day = date.fromisoformat(row[0].strip())
            except ValueError:
                recorder.raw_only_row(capture.locator, f"invalid_date:{row[0]}",
                                      period=self.start.isoformat())
                continue
            if day < WINDOW_START:
                continue
            cells = [cell.strip() for cell in row]
            # Every cell is a printed rate or N/A; a row of another width or with any other cell
            # is unreadable, never a "not published" value.
            if len(cells) != len(header) or not all(
                    cells[index] == NOT_PUBLISHED or _RATE.fullmatch(cells[index])
                    for index, _ in currencies):
                if self.start <= day <= self.end:
                    recorder.raw_only_row(capture.locator, "row_does_not_fit_file",
                                          period=day.isoformat())
                continue
            table.append((day, cells))
        first_quote: dict[str, date] = {}
        for day, cells in table:
            for index, name in currencies:
                if cells[index] != NOT_PUBLISHED:
                    first_quote[name] = min(day, first_quote.get(name, day))
        for day, cells in table:
            if not self.start <= day <= self.end:
                continue
            for index, name in currencies:
                if name in first_quote and day >= first_quote[name]:
                    cell = cells[index]
                    recorder.record(rate_record(name, day, None if cell == NOT_PUBLISHED else cell,
                                                capture))
        return recorder.finish(extras={"currencies_never_quoted_in_window":
                                       sorted({name for _, name in currencies} - first_quote.keys())})


def rate_record(currency: str, day: date, value: str | None, capture: Any) -> Record:
    """One currency on one rate date; ``value`` is the printed decimal string, None for N/A."""
    key = f"{currency}:{day.isoformat()}"
    return Record(
        record_id=f"{SOURCE_ID}:{key}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=key, vintage_key="published", native_order=None,
        available_at=at_local(day, RELEASE_TIME, ZONE),
        availability=AvailabilityEvidence(
            "exact", "source_declared_time",
            f"{capture.url}#rate_date={day.isoformat()};rule=rate-date-16:00-Europe/Berlin"),
        payload_kind="reference_rate",
        payload={"currency": currency, "rate_date": day.isoformat(), "value": value,
                 "unit": f"{currency} per EUR", "kind": "value" if value is not None else "missing",
                 "flag": None if value is not None else "not_published", "label": LABEL},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
        observed_at=at_local(day, time(14, 10), ZONE),     # the concertation, about 14:10 CET
    )
