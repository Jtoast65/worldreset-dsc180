"""Eurostat's originals of first-release HICP months it later overwrote, and the dataset
descriptions that announce the overwrites.

``prc_hicp_fp`` and ``prc_hicp_fpd`` are meant to hold each month as first released, but
Eurostat overwrote two months by mistake and says so in each dataset's description ("... for
December 2025 published on 17 January 2026 was updated on 6 February 2026."), linking the
original on CIRCABC (downloadable without a login):

- December 2025, ``prc_hicp_fp``: the workbook "Difference in first published data ECOICOP V1
  for 12-2025.xlsx". One row per cell, column A "Uploaded on 6 February 2026 (wrongly updated)"
  (today's dataset), column B "Uploaded on 17 January 2026 (Original)", each cell written as
  ``2025M12 I15 EA CP00 FIN 129.54`` (time, unit, geo, coicop, release, value).
- January 2026, ``prc_hicp_fpd``: ``hicp_fpd-MM_2026-02-24_17-49-54-459.eurobase``, the dataset
  as loaded for the 25 February release, a text file of ``FIELDS=TIME,COICOP18,GEO,UNIT,RELEASE``
  lines (``2026M01 TOTAL EA RCH_A FIN 1.7``).

A value may carry a flag after "~" (``-0.1~p`` provisional); ":" is no value.
"""

from __future__ import annotations

import html
import io
import re
from datetime import date
from typing import Any

import openpyxl

Cell = tuple[float | None, str | None]           # value, flag
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December")
_CHANGE = re.compile(r"\b(?:was|were|has been|have been) (?:updated|corrected|revised|replaced|overwritten)\b",
                     re.IGNORECASE)
_UPDATED = re.compile(r"for (\w+) (\d{4}) published on [^.]*? was updated on (\d{1,2}) (\w+) (\d{4})")


def described_updates(description: str) -> dict[str, date]:
    """{reference month YYYY-MM: the day its first-release data was overwritten}, from a dataset
    description."""
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", description)).split())
    found = _UPDATED.findall(text)
    if len(found) != len(_CHANGE.findall(text)):
        # Each overwrite Eurostat announced so far reads "... was updated on <day>"; a change
        # worded otherwise must not pass as no change.
        raise ValueError(f"dataset description announces a change in other words: {text[:300]!r}")
    return {f"{year}-{_MONTHS.index(month) + 1:02d}":
            date(int(on_year), _MONTHS.index(on_month) + 1, int(on_day))
            for month, year, on_day, on_month, on_year in found}


def read_original(body: bytes, form: str, month: str, release: str) -> dict[tuple[str, str, str], Cell]:
    """{(geo, coicop, unit): (value, flag)} of ``month``'s ``release`` as Eurostat first released
    it; the all-items code ``TOTAL`` of ECOICOP 2 is read as ``CP00``."""
    cells = _workbook(body) if form == "xlsx" else _eurobase(body)
    wanted = month.replace("-", "M")
    return {(geo, "CP00" if coicop == "TOTAL" else coicop, unit): value
            for (time, unit, geo, coicop, rel), value in cells.items()
            if time == wanted and rel == release}


def workbook_key(cell: Any) -> tuple[str, str, str, str, str] | None:
    """(time, unit, geo, coicop, release) of a workbook cell ``2025M12 I15 EA CP00 FIN 129.54``."""
    parts = str(cell).split()
    return tuple(parts[:5]) if len(parts) == 6 else None


def _workbook(body: bytes) -> dict[tuple[str, ...], Cell]:
    sheet = openpyxl.load_workbook(io.BytesIO(body), read_only=True).worksheets[0]
    rows = sheet.iter_rows(values_only=True)
    header = next(rows)
    if "(Original)" not in str(header[1]):
        raise ValueError(f"workbook column B is not the original: {header[1]!r}")
    cells = {}
    for row in rows:
        key = workbook_key(row[1])
        if key is None:
            raise ValueError(f"unreadable original cell {row[1]!r}")
        cells[key] = _value(str(row[1]).split()[5])
    return cells


def _eurobase(body: bytes) -> dict[tuple[str, ...], Cell]:
    lines = body.decode("utf-8").splitlines()
    fields = next(line for line in lines if line.startswith("FIELDS="))
    if fields != "FIELDS=TIME,COICOP18,GEO,UNIT,RELEASE":
        raise ValueError(f"unexpected eurobase fields {fields!r}")
    cells = {}
    for line in lines:
        parts = line.split()
        if "=" in line or line.startswith("END_OF") or not parts:
            continue
        time, coicop, geo, unit, release, value = parts
        cells[(time, unit, geo, coicop, release)] = _value(value)
    return cells


def _value(text: str) -> Cell:
    number, _, flag = text.partition("~")
    return (None if number == ":" else float(number)), flag or None
