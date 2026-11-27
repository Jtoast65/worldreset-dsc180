"""Repost notes on a CBO workbook's first sheet: "On February 4, 2020, CBO reposted this file to
correct minor errors in Table 1-1, Table 1-2, and Table A-1, as well as ... in Table 1-4."

Only the first sheet is read: a table's footnote can say "corrected" too ("Values for 2017 through
2021 corrected on January 25, 2017" under 51118-2017-01's Table 1-3), and CBO puts its notes on
the file at the top of the first sheet. One cell can hold several notes (51118-2019-08's later
copy: "On August 23, 2019, CBO reposted ... On September 24, 2019, CBO reposted the file again
..."), so a cell is cut at each date, from the start of the sentence that holds it.

Every date on the first sheet later than the report day starts a note, whatever its verb: a note
moves values later, never earlier, so reading too many is safe and reading too few is a leak. A
note's ``tables`` are every table it names; None (the whole file) when it names none, or names
one the file does not have (``tables_of`` decides).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

MONTHS = {name: number for number, names in enumerate(
    [("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",),
     ("jun", "june"), ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"),
     ("oct", "october"), ("nov", "november"), ("dec", "december")], start=1) for name in names}
_DATE = re.compile(r"\b(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?"
                   r"(?:,?\s+(\d{4}))?\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.!?][”\"']?\s+(?=[A-Z])")
# "Table 1-4", "Tables 1-1 and 1-2", "Supplement to Table 1-4": the numbered tables a note names.
_NUMBERED = re.compile(r"\b(?:[A-Z]-\d+|\d+-\d+)\b")
# "Supplemental Table 2", "Supp. Table 2", "Summary Table 1", and "Table 3" or "Tables 3 and 4"
# in the files that number their tables 1, 2, 3 (51118-2023-05).
_OTHER = re.compile(r"\b(?:(Supplemental|Supp\.?|Summary)\s+)?Tables?\s+(\d+(?:(?:\s*,\s*and\s+|\s*,\s*|\s+and\s+)\d+)*)"
                    r"\b(?!-)", re.IGNORECASE)


@dataclass(frozen=True)
class Note:
    day: date
    refs: frozenset[str]      # the tables it names, as table keys ("1-4", "supplemental 2")
    text: str


def read_notes(texts: list[str], report_day: date) -> list[Note]:
    """Every note dated after ``report_day`` in the first sheet's ``texts``, in date order."""
    found: dict[tuple[date, frozenset[str]], Note] = {}
    for text in texts:
        dates = list(_DATE.finditer(text))
        starts = [_sentence_start(text, match.start()) for match in dates]
        for index, match in enumerate(dates):
            span = text[starts[index]:starts[index + 1] if index + 1 < len(dates) else len(text)]
            when = _day(match, report_day)
            if when is not None and when > report_day:
                named = re.sub(r"[–—‒−]", "-", span)          # "Table 1–4" as the sheets' "Table 1-4"
                refs = frozenset(_NUMBERED.findall(named)) | {
                    f"{'summary' if (kind or '').lower() == 'summary' else 'supplemental'} {number}"
                    if kind else number
                    for kind, numbers in _OTHER.findall(named) for number in re.findall(r"\d+", numbers)}
                found.setdefault((when, refs), Note(when, refs, " ".join(span.split())))
    return sorted(found.values(), key=lambda note: (note.day, sorted(note.refs)))


def tables_of(note: Note, tables: set[str]) -> set[str] | None:
    """The tables of ``tables`` (the file's table keys) a note moves: every sheet that carries a
    number it names ("1-4" names "1-4", "1-4 supplement" and "box 1-4"; "2" names "2" and
    "supplemental 2"): moving one table too many opens it late, one too few opens corrected
    values early. None, the whole file, when it names no table or names one the file does not
    have (a year span read as a table number, a table renamed)."""
    if not note.refs:
        return None
    moved = set()
    for ref in note.refs:
        matching = {table for table in tables
                    if table == ref or table.startswith(f"{ref} ") or table.endswith(f" {ref}")}
        if not matching:
            return None
        moved |= matching
    return moved


def _sentence_start(text: str, at: int) -> int:
    ends = [match.end() for match in _SENTENCE_END.finditer(text, 0, at)]
    return ends[-1] if ends else 0


def _day(match: re.Match[str], report_day: date) -> date | None:
    """The note's date; one printed without a year takes the report's year, or the next year
    when that would fall before the report. None for an impossible date ("February 30")."""
    month, day = MONTHS[match[1].lower()], int(match[2])
    year = int(match[3]) if match[3] else report_day.year
    try:
        when = date(year, month, day)
        if not match[3] and when < report_day:
            when = date(year + 1, month, day)
    except ValueError:
        return None
    return when
