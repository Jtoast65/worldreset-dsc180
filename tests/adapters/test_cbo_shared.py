"""The CBO archive's shared rules on real text and real listings: repost notes, picks of copies,
the report page's day. The note texts are the first sheets' cells of real Wayback copies."""

from __future__ import annotations

from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from functools import partial
from pathlib import Path

import pytest

from worldreset.adapters._cbo.archive import first_opening
from worldreset.adapters._cbo.copies import picks
from worldreset.adapters._cbo.notes import read_notes, tables_of
from worldreset.adapters._cbo.report_page import report_day
from worldreset.adapters._cbo.workbook import TemplateError, open_book, read_sheet
from worldreset.adapters.capture import load_capture
from worldreset.adapters.wayback import CdxRow, read_copy

SAMPLE_BUDGET = Path(__file__).resolve().parents[2] / "samples" / "cbo-projections-archive-budget"

# 51118-2020-01, first copy 20200405092651, first sheet.
NOTE_2020_01 = ("On February 4, 2020, CBO reposted this file to correct minor errors in Table 1-1, "
                "Table 1-2, and Table A-1, as well as errors in the amounts of nondefense funding and "
                "total funding that are adjustments to the caps in Table 1-4. Those corrections do not "
                "affect any numbers in the report itself or any of the rounded numbers that appear in "
                "those tables; they only affect the underlying unrounded amounts.")
# 51118-2019-08, later copy 20190930185047: two notes in one cell.
NOTES_2019_08 = ("On August 23, 2019, CBO reposted this file to correct a typographical error in the "
                 "sheet “Supplement to Table 1-4.” On September 24, 2019, CBO reposted the file again "
                 "to correct errors in the allocation of off-budget and on-budget outlays and deficits "
                 "in Table 1-1; because the changes were offsetting, total outlays and deficits did not "
                 "change.")
TABLES_2020_01 = {"1-1", "1-2", "1-3", "1-3 supplement", "1-4", "A-1", "supplemental 1"}


def test_a_note_names_every_table_of_its_sentence() -> None:
    """Leak regression (review finding 1): the note's list went on past the first "Table", so
    Tables 1-2, A-1 and 1-4 opened at the report day, seven days before their correction."""
    notes = read_notes([NOTE_2020_01], date(2020, 1, 28))
    assert [(note.day, note.refs) for note in notes] == [(date(2020, 2, 4), {"1-1", "1-2", "A-1", "1-4"})]
    assert tables_of(notes[0], TABLES_2020_01) == {"1-1", "1-2", "1-4", "A-1"}


def test_each_dated_sentence_of_a_cell_is_a_note() -> None:
    """Review finding 6: only the first date of a cell was read, so the 2019-09-24 repost of
    Table 1-1 was never seen. A note naming "Supplement to Table 1-4" moves both 1-4 sheets."""
    notes = read_notes([NOTES_2019_08], date(2019, 8, 21))
    assert [(note.day, note.refs) for note in notes] == [
        (date(2019, 8, 23), {"1-4"}), (date(2019, 9, 24), {"1-1"})]
    assert tables_of(notes[0], {"1-1", "1-4", "1-4 supplement"}) == {"1-4", "1-4 supplement"}


@pytest.mark.parametrize(("text", "report", "expected"), [
    # 51135-2019-08: a note of the report day itself changes no value that was ever public.
    ("On August 21, 2019, CBO reposted this file to correct a date that it mentions in footnotes.",
     date(2019, 8, 21), []),
    # 51135-2020-01: a note that names no table moves the whole file.
    (("On February 4, 2020, CBO corrected values for the capital services index for the nonfarm "
      "business sector."), date(2020, 1, 28), [(date(2020, 2, 4), frozenset())]),
    # 51118-2023-05 numbers its tables 1 to 5 and supplemental tables 1 to 4.
    ("On June 2, 2023, CBO corrected Supplemental Table 2 and Table 3.", date(2023, 5, 12),
     [(date(2023, 6, 2), frozenset({"supplemental 2", "3"}))]),
])
def test_notes(text: str, report: date, expected: list) -> None:
    assert [(note.day, note.refs) for note in read_notes([text], report)] == expected


def test_a_note_naming_no_table_of_the_file_moves_the_whole_file() -> None:
    """A note's table that the file does not have (a span read as a number, a renamed table)
    must not leave the corrected table at the report day."""
    note = read_notes(["On March 2, 2020, CBO corrected the projections for 2020-2030."], date(2020, 1, 28))[0]
    assert note.refs == {"2020-2030"}
    assert tables_of(note, TABLES_2020_01) is None
    assert tables_of(read_notes([NOTE_2020_01.replace("Table A-1", "Table A-9")], date(2020, 1, 28))[0],
                     TABLES_2020_01) is None


def test_picks_merge_the_urls_of_one_file() -> None:
    """Review finding 11: 51135-2017-06's original and its expanded repost are one file; a later
    capture of the older URL repeats content already picked; cut-off names and 404s are no copy."""
    base = "https://www.cbo.gov/sites/default/files/recurringdata/51135-2017-06-economicprojections"
    rows = [CdxRow("20170712003158", f"{base}.xlsx", "ORIGINAL", "200", "1"),
            CdxRow("20180305144849", f"{base}2.xlsx", "EXPANDED", "200", "1"),
            CdxRow("20180910211911", f"{base}.xlsx", "ORIGINAL", "200", "1"),
            CdxRow("20181001000000", f"{base}.xlsx", "-", "-", "1"),
            CdxRow("20220119171538", base[:-7], "CUT", "404", "1"),
            CdxRow("20221224151228", f"{base}.xlsx.76", "ODD", "200", "1")]
    assert [(row.timestamp, row.digest) for row in picks(rows, "51135", "2017-06")] == [
        ("20170712003158", "ORIGINAL"), ("20180305144849", "EXPANDED")]


@pytest.mark.parametrize(("page", "expected"), [
    (b'<meta property="article:published_time" content="2017-01-24T10:01:16-05:00" />', date(2017, 1, 24)),
    (b'<meta property="book:release_date" content="Fri, 01/17/2025 - 12:00" />', date(2025, 1, 17)),
    # 54318 (2018-08): the page's own display date, then a related report's date in another field.
    ((b'<div class="field field--name-field-display-date field--type-datetime field--label-hidden '
      b'field__item"><time datetime="2018-08-13T12:00:00Z" class="datetime">August 13, 2018</time>'
      b'</div> <time datetime="2018-05-24T12:00:00Z" class="datetime">May 24, 2018</time>'), date(2018, 8, 13)),
    (b"<title>no date</title>", None),
    ((b'<meta property="article:published_time" content="2017-01-24T10:01:16-05:00" />'
      b'<meta property="book:release_date" content="Fri, 01/27/2017 - 12:00" />'), None),
])
def test_report_day(page: bytes, expected: date | None) -> None:
    assert report_day(page) == expected


@pytest.mark.parametrize(("text", "tables", "moved"), [
    # 51118-2024-06 calls a box's table "Box Table 1-1" (key "box 1-1"): a note naming "Box 1-1"
    # must move it, not only "1-1".
    ("On July 2, 2024, CBO corrected Box 1-1.", {"1-1", "box 1-1", "3-1"}, {"1-1", "box 1-1"}),
    # A list of plain numbers names each one (the files that number their tables 1, 2, 3).
    ("On June 2, 2023, CBO corrected Supplemental Tables 1 and 2.", {"1", "2", "supplemental 1", "supplemental 2",
                                                                     "supplemental 3"},
     {"supplemental 1", "supplemental 2"}),
    ("On June 2, 2023, CBO corrected Tables 3 and 4.", {"3", "4", "5", "supplemental 4"}, {"3", "4", "supplemental 4"}),
    # An en dash, as CBO types some table numbers, names the sheet "Table 1-4".
    ("On March 2, 2020, CBO corrected Table 1–4.", {"1-1", "1-4", "1-4 supplement"}, {"1-4", "1-4 supplement"}),
])
def test_a_note_moves_every_sheet_of_the_tables_it_names(text: str, tables: set[str], moved: set[str]) -> None:
    """Leak class of review finding 1: a sheet a note names that the note's refs did not reach
    kept its corrected values at the report day."""
    [note] = read_notes([text], date(2020, 1, 28))
    assert tables_of(note, tables) == moved


NOTE_2019_05 = ("On May 8, 2019, CBO reposted this file with corrections to Table 3 for projections of gross "
                "federal debt and debt subject to limit.")


def _utc(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp).astimezone(UTC)


# Each case's report day, the copy's Last-Modified (HTTP form, as saved) and the workbook's own
# save time (dcterms:modified), from the real first copies.
@pytest.mark.parametrize(("report", "last_modified", "saved", "texts", "table", "opens"), [
    # 51135-2025-09 and 51135-2026-02: first copies 5 and 6 months late, written on the report
    # day, no note: the report day.
    (date(2025, 9, 12), "Fri, 12 Sep 2025 16:10:53 GMT", "2025-09-11T14:20:44Z", [], "quarterly",
     "2025-09-13T03:59:59.999999Z"),
    (date(2026, 2, 11), "Wed, 11 Feb 2026 15:09:35 GMT", "2026-02-11T12:08:17Z", [], "quarterly",
     "2026-02-12T04:59:59.999999Z"),
    # 51118-2018-04 and 51135-2018-04: the 2018 site migration re-stamped them in July; the
    # workbooks were saved before their report day, so they open at the report day.
    (date(2018, 4, 9), "Tue, 17 Jul 2018 14:46:39 GMT", "2018-04-09T14:14:26Z", [], "4-1",
     "2018-04-10T03:59:59.999999Z"),
    (date(2018, 4, 9), "Mon, 09 Jul 2018 18:55:23 GMT", "2018-04-05T22:36:22Z", [], "quarterly",
     "2018-04-10T03:59:59.999999Z"),
    # 51118-2019-05: saved 2019-05-06, before its note of 2019-05-08, synced 2019-05-11: Table 3
    # opens at the note, the rest at the report day.
    (date(2019, 5, 2), "Sat, 11 May 2019 07:42:50 GMT", "2019-05-06T21:30:36Z", [NOTE_2019_05], "3",
     "2019-05-09T03:59:59.999999Z"),
    (date(2019, 5, 2), "Sat, 11 May 2019 07:42:50 GMT", "2019-05-06T21:30:36Z", [NOTE_2019_05], "1",
     "2019-05-03T03:59:59.999999Z"),
    # 51118-2020-01: saved and served 2020-03-20, after its note of 2020-02-04: the later of the two.
    (date(2020, 1, 28), "Fri, 20 Mar 2020 15:24:10 GMT", "2020-03-20T15:19:32Z", [NOTE_2020_01], "1-1",
     "2020-03-20T15:24:10Z"),
    # A workbook without a save time goes by its Last-Modified; with neither, the report day.
    (date(2018, 4, 9), "Tue, 17 Jul 2018 14:46:39 GMT", None, [], "4-1", "2018-07-17T14:46:39Z"),
    (date(2018, 4, 9), None, None, [], "4-1", "2018-04-10T03:59:59.999999Z"),
])
def test_a_first_copy_opens_at_its_report_day_unless_it_shows_a_later_version(
        report: date, last_modified: str | None, saved: str | None, texts: list[str], table: str,
        opens: str) -> None:
    """A print nothing can trace is accepted at its release (the maintainer's rule); a note, or
    bytes written after the report day and the notes, move it, and never to the capture time. A
    server's re-stamp alone is no later version."""
    opening = first_opening(report, read_notes(texts, report), table, {"1", "3", "4-1", "quarterly", "1-1"},
                            last_modified=None if last_modified is None else parsedate_to_datetime(last_modified),
                            saved=None if saved is None else _utc(saved), copy_url="copy", page_url="page")
    assert opening.at == _utc(opens)


@pytest.mark.parametrize(("cell", "wording"), [
    ("E40", "In Percent of GDP"),            # a unit line over the value columns
    ("A40", "In Percent of GDP"),            # the same line in the label column
])
def test_a_unit_line_the_reader_does_not_know_fails_closed(cell: str, wording: str) -> None:
    """Fail-closed regression (adversarial review finding 2): 51118-2020-03's Table 1 with its
    "As a Percentage of Gross Domestic Product" line reworded read without an error, as a banner
    or a heading, and every value under it kept "billions of dollars"."""
    load = partial(load_capture, SAMPLE_BUDGET)
    book = open_book(read_copy(load, "wayback/20200405091054/51118-2020-03.xlsx"))
    sheet = book["Table 1"]
    assert read_sheet(sheet, "1")                    # as published, it reads
    sheet["E40"] = None
    sheet[cell] = wording
    with pytest.raises(TemplateError, match="unknown unit line"):
        read_sheet(sheet, "1")
