"""Reading the Business Trends and Outlook Survey workbooks: the AI rows of a level file
(``National.xlsx``, ``Sector.xlsx``, ``State.xlsx``), ``AI Core Questions.xlsx`` (the original
wording, 202319 to 202520), ``AI_Supplement_Table_2026.xlsx``, and the publication dates.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl

ESTIMATES, ERRORS = "Response Estimates", "Response Standard Errors"
DATES = "Collection and Reference Dates"
# Sheets of AI Core Questions.xlsx and of the supplement, by level.
CORE_SHEETS = {"national": ("National Estimates", "National SE"),
               "state": ("State Estimates", "State SE"),
               "sector": ("Sector Estimates", "Sector SE")}
SUPPLEMENT_SHEETS = {"national": ("National Response Estimates", "National Standard Errors"),
                     "state": ("State Response Estimates", "State Standard Errors"),
                     "sector": ("Sector Response Estimates", "Sector Standard Errors")}
GEOGRAPHY_COLUMN = {"national": None, "state": "State", "sector": "Sector"}
_AI = re.compile(r"Artificial Intelligence|Super Intelligence|\bAI\b|\bSI\b")
RELABEL = "Super Intelligence"      # the label today's level files print, never a first print
MARKS = ("S",)                      # suppressed; "." (no data) is no value at all


@dataclass
class Row:
    """One answer of one question for one geography, with its printed cells by period (or by
    sub-answer for the supplement)."""

    geography: str
    question_id: str
    question: str
    answer_id: str
    answer: str
    scope: str | None = None
    estimates: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


def _book(path: Path) -> Any:
    return openpyxl.load_workbook(io.BytesIO(path.read_bytes()), read_only=True, data_only=True)


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def plain(text: str) -> str:
    """Question text with its runs of spaces and its curly quotes made plain."""
    return re.sub(r"\s+", " ", text.replace("’", "'").replace("‘", "'")).strip()


def is_ai(question: str) -> bool:
    return bool(_AI.search(question))


def _table(sheet: Any) -> tuple[list[str], list[list[str]]]:
    rows = [[_cell(value) for value in row] for row in sheet.iter_rows(values_only=True)]
    if not rows:
        raise ValueError("empty sheet")
    return rows[0], [row for row in rows[1:] if any(row)]


def _rows(estimates: Any, errors: Any, level: str, columns: list[str]) -> list[Row]:
    """The AI rows of an estimates sheet and its standard-error twin, keyed by ``columns`` (the
    period or sub-answer columns to keep)."""
    out: dict[tuple[str, ...], Row] = {}
    for kind, sheet in (("estimates", estimates), ("errors", errors)):
        header, body = _table(sheet)
        index = {name: i for i, name in enumerate(header) if name}
        geo = GEOGRAPHY_COLUMN[level]
        for name in ("Question ID", "Question", "Answer ID", "Answer", *([geo] if geo else [])):
            if name not in index:
                raise ValueError(f"no {name!r} column")
        scope = index.get("Scope (see data dictionary)")
        for cells in body:
            cells = cells + [""] * (len(header) - len(cells))
            question = plain(cells[index["Question"]])
            if not question or not is_ai(question):
                continue
            row = Row(cells[index[geo]] if geo else "US", cells[index["Question ID"]], question,
                      cells[index["Answer ID"]], plain(cells[index["Answer"]]),
                      cells[scope] if scope is not None else None)
            key = (row.geography, row.scope or "", row.question_id, row.answer_id)
            row = out.setdefault(key, row)
            if row.question != question:
                raise ValueError(f"estimate and error rows disagree on question {row.question_id}")
            target = row.estimates if kind == "estimates" else row.errors
            for column in columns:
                at = _column(header, column, kind)
                if at is not None and cells[at] not in ("", "."):
                    target[column] = cells[at]
    return list(out.values())


def _column(header: list[str], column: str, kind: str) -> int | None:
    """A period column ("202520"), or a supplement column by its estimate name ("Estimate",
    "Estimate - Yes"), whose standard-error twin is "SE" / "SE - Yes"."""
    name = column if kind == "estimates" or column.isdigit() else column.replace("Estimate", "SE")
    return header.index(name) if name in header else None


def periods_in(path: Path, sheet: str) -> list[str]:
    book = _book(path)
    try:
        header, _ = _table(book[sheet])
    finally:
        book.close()
    return sorted(name for name in header if re.fullmatch(r"\d{6}", name))


def level_rows(path: Path, level: str, periods: list[str]) -> list[Row]:
    """The AI rows of a level file (National.xlsx, Sector.xlsx, State.xlsx) for ``periods``."""
    book = _book(path)
    try:
        return _rows(book[ESTIMATES], book[ERRORS], level, periods)
    finally:
        book.close()


def core_rows(path: Path, level: str, periods: list[str]) -> list[Row]:
    """The rows of AI Core Questions.xlsx (the original wording) for ``level`` and ``periods``."""
    book = _book(path)
    try:
        estimates, errors = CORE_SHEETS[level]
        return _rows(book[estimates], book[errors], level, periods)
    finally:
        book.close()


SUPPLEMENT_COLUMNS = ["Estimate", "Estimate - Yes", "Estimate - No", "Estimate - Don't know"]


def supplement_rows(path: Path, level: str) -> list[Row]:
    book = _book(path)
    try:
        estimates, errors = SUPPLEMENT_SHEETS[level]
        return _rows(book[estimates], book[errors], level, SUPPLEMENT_COLUMNS)
    finally:
        book.close()


def publication_dates(path: Path) -> dict[str, date | None]:
    """{period: publication date} from a level file's Collection and Reference Dates sheet
    (None for 202521 to 202523, not collected in the 2025 shutdown)."""
    book = _book(path)
    try:
        rows = list(book[DATES].iter_rows(values_only=True))
    finally:
        book.close()
    header = [_cell(value) for value in rows[0]]
    period, published = header.index("Smpdt"), header.index("Publication Date")
    out: dict[str, date | None] = {}
    for row in rows[1:]:
        key = _cell(row[period]) if len(row) > period else ""
        if not re.fullmatch(r"\d{6}", key):
            continue
        when = row[published]
        out[key] = when.date() if isinstance(when, datetime) else None
    if not out:
        raise ValueError("no publication dates")
    return out


def percent(printed: str) -> float | None:
    """"10.0%" -> 10.0; "S" (suppressed) -> None."""
    if printed in MARKS or not printed:
        return None
    if not printed.endswith("%"):
        raise ValueError(f"not a percent: {printed!r}")
    return float(printed[:-1])
