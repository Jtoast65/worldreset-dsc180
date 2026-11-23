"""A euro-indicator release as its page and its PDF publish it.

Two generations of release pages (``https://ec.europa.eu/eurostat/product?code=<code>``
redirects to either):

- up to 2024-02-15 (the last, 6-15022024-ap) the page is a stub holding the lead paragraph and
  links to the EN/DE/FR PDFs; the text and tables are only in the PDF (``pdf_link``,
  ``pdf_text``);
- from 2024-02-20 (the first, 4-20022024-ap) the page holds the release itself, in
  ``<div class="component-euind-content">`` up to the "Get in touch" box (``html_release``):
  sections, tables and, when Eurostat corrected the release later, a "Corrigendum" box at the
  top that says when ("The update was done on 5 February 2026 at 11:00 AM", "(5 March 2025,
  16:00)", "corrected the 29 January 2025 at 18:00 PM").

The PDFs end their text with the press office's contact box, which names staff; it is cut out,
so no Record carries a person's name or phone number.
"""

from __future__ import annotations

import html
import io
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from html.parser import HTMLParser

from worldreset.core.time_rules import at_local, end_of_day

ZONE = "Europe/Luxembourg"
SITE = "https://ec.europa.eu"
_CONTENT = '<div class="component-euind-content'
_CONTACT = "euind-contact"
_NOTICE = re.compile(
    r'<div class="ecl-notification ecl-notification--warning component-euind-topsection".*?'
    r'<div class="ecl-notification__title">([^<]*)</div>\s*'
    r'<div class="ecl-notification__description">(.*?)</div>\s*</div>\s*</div>', re.DOTALL)
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december")
_CORRECTED_ON = re.compile(r"(\d{1,2}) (" + "|".join(_MONTHS) + r")(?:,? (\d{4}))?", re.IGNORECASE)
_CLOCK = re.compile(r"(\d{1,2}):(\d{2})\s*([AP]M)?", re.IGNORECASE)
_BLOCKS = {"p", "div", "section", "h1", "h2", "h3", "h4", "h5", "li", "ul", "ol", "br", "caption"}


@dataclass(frozen=True)
class HtmlRelease:
    text: str                        # the release as published: sections and tables, no corrigendum
    tables: list[list[list[str]]]    # each table's rows of cell texts
    corrigendum: str | None          # the Corrigendum box's text, when the page has one


def html_release(page: str) -> HtmlRelease | None:
    """The release an HTML-era page holds, or None for a PDF-era stub."""
    start = page.find(_CONTENT)
    if start < 0:
        return None
    end = page.find(_CONTACT, start)
    if end < 0:
        raise ValueError("release page without its contact box: cut or changed layout")
    body = page[start:page.rfind("<", start, end)]      # up to the tag that opens the contact box
    notices = [(title.strip(), description) for title, description in _NOTICE.findall(body)]
    unknown = [title for title, _ in notices if title != "Corrigendum"]
    if unknown:
        # A box of another kind may announce a change too: it is read, not dropped.
        raise ValueError(f"release page with a notice box {unknown[0]!r}")
    corrigenda = [_text(description).strip() for _, description in notices]
    if len(corrigenda) > 1:
        raise ValueError("release page with more than one Corrigendum box")
    reader = _Reader()
    reader.feed(_NOTICE.sub("", body))
    reader.close()
    return HtmlRelease(reader.text(), reader.tables, corrigenda[0] if corrigenda else None)


def corrigendum_time(box: str, day: date) -> datetime:
    """When a correction made on ``day`` (the feed's "(CORRIGENDUM <day>)") went public: the
    clock time its Corrigendum box states when the box names that day, else the end of the day
    in Luxembourg. "18:00 PM" is 18:00; "6:00 PM" is 18:00."""
    named = _CORRECTED_ON.search(box)
    clock = _CLOCK.search(box)
    if named is None or clock is None:
        return end_of_day(day, ZONE)
    if (int(named.group(1)), _MONTHS.index(named.group(2).lower()) + 1) != (day.day, day.month):
        return end_of_day(day, ZONE)
    hour = int(clock.group(1))
    if (clock.group(3) or "").upper() == "PM" and hour < 12:
        hour += 12
    return at_local(day, time(hour, int(clock.group(2))), ZONE)


def pdf_link(page: str, code: str) -> str | None:
    """The EN PDF a PDF-era page links (``.../2995521/<id>/<CODE>-EN.pdf/<uuid>?t=<ms>``)."""
    found = re.search(r'href="((?:https://ec\.europa\.eu)?/eurostat/documents/[^"]*/'
                      + re.escape(code) + r'-EN\.pdf[^"]*)"', page, re.IGNORECASE)
    if found is None:
        return None
    link = html.unescape(found.group(1))
    return link if link.startswith("https://") else SITE + link


def pdf_text(data: bytes) -> str:
    """The PDF's text layer; ValueError when the file is cut, unreadable or has no text."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as error:      # pypdf raises many types for a cut or broken file
        raise ValueError(f"unreadable pdf: {type(error).__name__}") from error
    if not text.strip():
        raise ValueError("pdf has no text layer")
    return text


def without_contacts(text: str) -> str:
    """A PDF's text without the press office's contact box, which names staff: from its
    "Eurostat Press Office" line through "Media requests ..."."""
    lines = text.split("\n")
    start = next((i for i, line in enumerate(lines) if "Eurostat Press Office" in line), None)
    if start is None:
        return text
    end = next((i for i in range(start, len(lines)) if "Media requests" in lines[i]), None)
    if end is None:
        raise ValueError("pdf contact box without its 'Media requests' line")
    return "\n".join(lines[:start] + lines[end + 1:])


def _text(fragment: str) -> str:
    reader = _Reader()
    reader.feed(fragment)
    reader.close()
    return reader.text()


class _Reader(HTMLParser):
    """Text with one line per block and one ``| a | b`` line per table row; tables kept apart."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.tables: list[list[list[str]]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "svg"):
            self._skip += 1
        elif tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag in _BLOCKS:
            self._break()

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "svg"):
            self._skip -= 1
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if any(self._row):
                self.tables[-1].append(self._row)
                self.parts.append("\n| " + " | ".join(cell for cell in self._row if cell) + "\n")
            self._row = None
        elif tag in _BLOCKS:
            self._break()

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._cell is not None:
            self._cell.append(data)
        elif self._row is None:
            self.parts.append(data)

    def _break(self) -> None:
        if self._cell is not None:
            self._cell.append(" ")
        else:
            self.parts.append("\n")

    def text(self) -> str:
        lines = (" ".join(line.split()) for line in "".join(self.parts).split("\n"))
        return "\n".join(line for line in lines if line)
