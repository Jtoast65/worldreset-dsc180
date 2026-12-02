"""One BLS news release: its archive page, a release-day copy of the current page, and which of
them is the first print.

BLS keeps every release at ``/news.release/archives/<stem>_MMDDYYYY.htm`` and the latest one at
``/news.release/<stem>.nr0.htm``. It corrects an archived release in place: the page then prints
a note ("(NOTE: This news release was reissued on March 10, 2022, ...)") and its footer's "Last
Modified Date" moves to the day of the change, and sometimes only the date moves (JOLTS
2020-06-09: Last Modified June 24, 2020, no note). So today's archive page is the release as
first printed only when it has no reissue note and was last modified on the release day.

The rule (Xinyue, 2026-11-28), applied by :func:`prints`:

- the first print is a release-day copy of the current page (a Wayback capture on the release
  day, after the release time, that prints this release's date), or else today's archive page if
  it has no reissue note and its Last Modified Date is the release day; it opens at the release
  time (10:00 a.m. Eastern, as the page's embargo line prints);
- a reissue is another print, opening at the end of the day it was made: the later of the day
  the note prints and the Last Modified Date (America/New_York), and only when it differs from
  the first print;
- with neither, the first print is a Gap and today's archive page opens at the end of that day.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from worldreset.core.time_rules import at_local, end_of_day

ZONE = "America/New_York"
BASE_URL = "https://www.bls.gov"
_MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_LONG_DATE = r"([A-Z][a-z]+\.? \d{1,2}, \d{4})"
_EMBARGO = re.compile(r"For release (\d{1,2}):(\d{2}) ([ap])\.m\. \((?:ET|EST|EDT)\)\s+"
                      r"(?:[A-Z][a-z]+day,\s+)?" + _LONG_DATE)
_LAST_MODIFIED = re.compile(r"Last Modified Date:\s*</strong>\s*" + _LONG_DATE, re.IGNORECASE)
_REISSUE = re.compile(r"\((?:NOTE|Note): This (?:news )?release was reissued (?:on )?"
                      r"(?:[A-Z][a-z]+day, )?" + _LONG_DATE)
# The contact lines under the embargo line: BLS office telephone numbers and mailboxes. They are
# no one's personal data, but a Record keeps no contact block (as the ECB Sources), so they go.
_CONTACT_LINE = re.compile(r"^(?:Technical information|Media contact):.*$", re.MULTILINE)


def long_date(text: str) -> date:
    """"February 5, 2026" or "Sept. 5, 2026" as a date."""
    month, day, year = re.sub(r"[.,]", "", text).split()
    return date(int(year), _MONTHS[month[:3].lower()], int(day))


def decode(body: bytes) -> str:
    """A BLS page as text: UTF-8, or Windows-1252 for the pages saved in it (2026's say neither)."""
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return body.decode("cp1252", errors="replace")


@dataclass(frozen=True)
class Page:
    """What a release page says about itself."""

    release_day: date
    release_time: datetime          # UTC
    last_modified: date | None      # a Wayback copy of the current page has a footer too
    reissued_on: date | None
    reissue_note: str | None
    text: str

    @classmethod
    def read(cls, markup: str) -> Page:
        found = _EMBARGO.search(markup)
        if found is None:
            raise ValueError("no 'For release ...' line")
        hour, minute, half, printed = found.groups()
        clock = time(int(hour) % 12 + (12 if half == "p" else 0), int(minute))
        day = long_date(printed)
        modified = _LAST_MODIFIED.search(markup)
        note = _REISSUE.search(markup)
        note_text = None
        if note:
            end = markup.find(")", note.start())
            note_text = re.sub(r"\s+", " ", markup[note.start() + 1:end]).strip()
        return cls(day, at_local(day, clock, ZONE),
                   long_date(modified.group(1)) if modified else None,
                   long_date(note.group(1)) if note else None, note_text, release_text(markup))


def release_text(markup: str) -> str:
    """The release's text as printed: its ``<pre>`` blocks, without the contact lines."""
    blocks = re.findall(r"<pre[^>]*>(.*?)</pre>", markup, re.DOTALL | re.IGNORECASE)
    if not blocks:
        raise ValueError("page has no <pre> text")
    text = html.unescape(re.sub(r"<[^>]+>", "", "\n".join(blocks)))
    text = _CONTACT_LINE.sub("", text.replace("\r", "").replace("\t", " "))
    lines = [line.rstrip() for line in text.split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if len(text) < 500:
        raise ValueError("release text too short")
    return text


@dataclass(frozen=True)
class Print:
    """One print of a release: which file, when it opens and why."""

    kind: str               # "first_print" or "reissue"
    markup: str
    capture: Any            # the CapturedArtifact read
    opens: datetime
    precision: str          # AvailabilityEvidence precision
    basis: str              # AvailabilityEvidence basis
    rule: str               # the rule, for the evidence reference
    day: date               # the day this print was made


def prints(release_day: date, archive: tuple[str, Any], copy: tuple[str, Any, datetime] | None,
           content: Callable[[str], object]) -> tuple[list[Print], str | None]:
    """The prints of one release, first print first, and the reason the first print is a Gap
    (None when it is not).

    ``archive`` is today's archive page (markup, capture); ``copy`` a Wayback copy of the current
    page (markup, capture, capture time) or None; ``content`` reads what a print says (its text
    and values), so two files that differ only in page furniture are one print.
    """
    archive_markup, archive_capture = archive
    page = Page.read(archive_markup)
    if page.release_day != release_day:
        raise ValueError(f"the archive page prints release day {page.release_day}, "
                         f"not {release_day}")
    first: Print | None = None
    gap = None
    if copy is not None:
        copy_markup, copy_capture, taken = copy
        copied = Page.read(copy_markup)
        local = taken.astimezone(ZoneInfo(ZONE))
        if copied.release_day == release_day and local.date() == release_day \
                and taken >= copied.release_time:
            first = Print("first_print", copy_markup, copy_capture, copied.release_time, "exact",
                          "source_declared_time",
                          f"rule=release-day-copy-{taken:%Y%m%d%H%M%S}-embargo-{ZONE}", release_day)
        else:
            gap = "release_day_copy_not_of_this_release"
    if first is None and page.reissued_on is None and page.last_modified == release_day:
        first = Print("first_print", archive_markup, archive_capture, page.release_time, "exact",
                      "source_declared_time",
                      f"rule=archive-last-modified-on-release-day-embargo-{ZONE}", release_day)
        gap = None
    if first is None:
        gap = gap or ("reissued_and_no_release_day_copy" if page.reissued_on
                      else "last_modified_after_release_day_and_no_release_day_copy")
    # Today's archive page is a later print unless it is the first print or says the same.
    if first is not None and (first.markup is archive_markup
                              or content(first.markup) == content(archive_markup)):
        return [first], None
    days = [day for day in (page.reissued_on, page.last_modified) if day is not None]
    made = max(days) if days else None
    if made is None or made < release_day:
        raise ValueError(f"the archive page of {release_day} gives no day it was changed")
    reissue = Print("reissue", archive_markup, archive_capture, end_of_day(made, ZONE),
                    "day", "direct_public_time",
                    f"rule=archive-reissued-{page.reissued_on}-last-modified-{page.last_modified}"
                    f"-end-of-day-{ZONE}", made)
    return ([first] if first else []) + [reissue], gap


def archive_url(stem: str, day: date) -> str:
    return f"{BASE_URL}/news.release/archives/{stem}_{day:%m%d%Y}.htm"


def current_url(stem: str) -> str:
    return f"{BASE_URL}/news.release/{stem}.nr0.htm"


def listed_releases(listing: str, stem: str) -> list[date]:
    """The release days an archive listing (``/bls/news-release/<program>.htm``) links to."""
    days = {date(int(y), int(m), int(d)) for m, d, y in
            re.findall(rf"/news\.release/archives/{stem}_(\d\d)(\d\d)(\d{{4}})\.htm", listing)}
    return sorted(days)
