"""Repost notes in a CBO workbook: "Tables 1-1, 1-2, A-1 and 1-4 corrected Feb 4", "On September
24, 2019, CBO reposted the file again".

A note is a cell whose text says the file or some tables were corrected, revised, updated or
reposted, with a month and day. Its ``tables`` are the table numbers it names, or None when it
names none (the whole file). A date without a year takes the report's year, or the next year when
that would fall before the report day.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

MONTHS = {name: number for number, names in enumerate(
    [("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",),
     ("jun", "june"), ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"),
     ("oct", "october"), ("nov", "november"), ("dec", "december")], start=1) for name in names}
_VERB = re.compile(r"\b(correct(?:ed|ion)|revis(?:ed|ion)|updated|repost(?:ed)?)\b", re.IGNORECASE)
_DATE = re.compile(r"\b(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?"
                   r"(?:,?\s+(\d{4}))?\b", re.IGNORECASE)
TABLE_ID = r"(?:[A-Z]-\d+|\d+-\d+)"
_TABLES = re.compile(r"\b(Supplements? to )?Tables?\s+(" + TABLE_ID + r"(?:\s*(?:,|and|&)\s*(?:and\s+)?" + TABLE_ID + r")*)")
_SENTENCE = re.compile(r"(?<=[.!?”\"])\s+(?=[A-Z])")


@dataclass(frozen=True)
class Note:
    day: date
    tables: frozenset[str] | None
    text: str


def read_notes(texts: list[str], report_day: date) -> list[Note]:
    """Every dated note after ``report_day`` in ``texts``, in date order (duplicates once)."""
    found: dict[tuple[date, frozenset[str] | None], Note] = {}
    for text in (sentence for cell in texts for sentence in _SENTENCE.split(cell)):
        if not _VERB.search(text):
            continue
        match = _DATE.search(text)
        if match is None:
            continue
        month, day = MONTHS[match[1].lower()], int(match[2])
        year = int(match[3]) if match[3] else report_day.year
        try:
            when = date(year, month, day)
            if not match[3] and when < report_day:
                when = date(year + 1, month, day)
        except ValueError:
            continue
        if when <= report_day:
            continue
        named = _TABLES.search(text)
        tables = (frozenset(name + (" Supplement" if named[1] else "") for name in re.findall(TABLE_ID, named[2]))
                  if named else None)
        found.setdefault((when, tables), Note(when, tables, " ".join(text.split())))
    return sorted(found.values(), key=lambda note: (note.day, sorted(note.tables or ())))


def applies(note: Note, table: str | None) -> bool:
    return note.tables is None or (table is not None and table in note.tables)
