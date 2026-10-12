"""Deterministic, Record-local text projection for the agent research Tools.

Everything here looks at one Record only: it never consults later versions, corpus
statistics, or a language model. The same wrapped lines back both search snippets
(``#L<n>`` anchors) and ``read`` windows, so an anchor always opens the cited line.

A payload is read only as its Source's declared payload shape says (``SPEC.shape``):
one of the shared handlers below and the payload fields it reads. Nothing here guesses from
which keys a payload happens to have. What a Source declares, together with the version of the
shared rules, is its projection identity (``projection_identity``), which every persisted index
derived from projected Records is keyed by.

HTML tables keep their cell boundaries: each row becomes one ``| cell | cell`` line, with
empty and lone "$" cells dropped, so a number stays in the column of its header. "|" is
not a word character, so the words BM25 ranks are those of the flat text: the same words
in the same order. (One deliberate difference: text written directly before a table's
first row no longer runs into the word in front of the table.)
"""

from __future__ import annotations

import hashlib
import json
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from functools import cache
from html import unescape
from html.parser import HTMLParser
from itertools import pairwise
from typing import Any

from worldreset.adapters.registry import specs
from worldreset.adapters.spec import PayloadShape
from worldreset.core.models import TOMBSTONE, Record
from worldreset.research.code_digest import reached_code_digest

# The version of the shared projection rules: the handlers, sections, tables, titles, search
# text and amendment notes. Bump it whenever they change what gets indexed, embedded or stored
# with an index; every Source's projection identity then changes and its indexes are rebuilt.
# A change one Source makes (its payload shape or title function) needs no bump: it changes
# only that Source's projection identity.
PROJECTION_RULES = "search-text-v5"    # v5: payloads read through each Source's declared shape
LINE_WIDTH = 100        # display lines wrap at spaces; anchors count these lines
SNIPPET_CHARS = 240     # a snippet is whole lines up to about this many characters
SNIPPET_LINES = 3
HEADER_ROWS = 2         # rows of its table shown before a hit inside a table
HEADER_CHARS = 120      # each such header row is cut at a cell boundary near this length
NOTE_CHARS = 200        # an amendment's explanatory sentence, at most
TOC_CHARS = 120         # a contents entry: at most this many characters before the next heading ...
TOC_RUN = 3             # ... and no sentence; this many in a row are a contents list
INDEX_SHARE = 0.6       # a table whose rows are mostly filing headings (at least 3) is a contents/index
PAGED_RUN = 5           # plain headings ending in page references this many in a row are a contents list
_BLOCKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}
_HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_VOID = {"br", "img", "meta", "link", "hr", "input"}
# Line breaks inside an HTML text node are spaces (outside <pre>): hard-wrapped source text
# must not split one sentence across display lines.
_TEXT_BREAKS = re.compile(r"[\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029]")
# Marker lines around each top-level HTML table in the parser output; project() removes
# them and keeps the table's character span instead.
_TABLE_START, _TABLE_END = "\x02", "\x03"
ROW_WIDTH = 400         # a table row up to this long stays one display line (one #L anchor)
# A cell holding only one of these closes the number in the cell before it: "(1,234" ")".
_CLOSERS = {")", "%", ")%", "%)"}
_NUMBER_START = re.compile(r"^(?:[(\-−–.]?\d|[—–-]$)")              # what a "$" sign can precede
_NUMBER = re.compile(r"^\(?[-−–]?\d[\d,]*(?:\.\d+)?\)?$")
_YEAR = re.compile(r"^(?:19|20)\d\d$")                               # a column header, not a value
_HEADING = re.compile(
    r"^(?:item\s+\d+[a-z]?[. :—-]|part\s+[ivx]+\b|explanatory\s+note\b|"
    r"table\s+of\s+contents$|signatures$|management.s\s+discussion\b|"
    r"notes\s+to\s+(?:the\s+)?(?:consolidated\s+)?financial\s+statements)", re.IGNORECASE
)
# A page reference as contents lists and cross-reference indexes write it: "4", "4-5, 7-14",
# "F-1", "ii", "(a)". Roman pages are lower-case, so a heading ending in "CIVIL" is not one.
# A letter prefix needs its hyphen ("F-1"), so "Q4" in a title is not a page.
_PAGE = (r"(?:(?i:(?:[a-z]-)?\d{1,3}(?:\s*[-–]\s*(?:[a-z]-)?\d{1,3})?(?:\s*,\s*(?:[a-z]-)?\d{1,3}"
         r"(?:\s*[-–]\s*(?:[a-z]-)?\d{1,3})?)*)|[ivxlc]{1,6}|\((?i:[a-z0-9])\))")
_PAGE_REF = re.compile(rf"^{_PAGE}$")                        # a whole table cell
_TRAILING_PAGE = re.compile(rf"(?<=\S)\s+{_PAGE}$")          # the end of a heading line, after its title
_LABEL = re.compile(r"^(?:item\s+\d+[a-z]?|part\s+[ivx]+)\b[.:]?\s*", re.IGNORECASE)
_SENTENCE_IN = re.compile(r"[a-z]{2,}[.!?](?:\s|$)", re.IGNORECASE)   # body text ("NONE." too)
# A cell that answers an Item ("Incorporated by reference to the Proxy Statement") rather than
# naming it: a lower-case word that is not a title's small word.
_SMALL_WORDS = frozenset(("a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "of", "on",
                          "or", "the", "to", "with"))


def _closes(previous: str, cell: str) -> bool:
    """Whether a lone ")" or "%" cell finishes the number in the cell before it."""
    if cell.startswith(")"):
        return previous.startswith("(") and ")" not in previous
    return bool(_NUMBER.match(previous)) and not _YEAR.match(previous)


def _row_cells(row: list[str]) -> list[str]:
    """The visible cells of one table row, in order, so values line up with their header.

    Empty cells are layout only. A lone "$" before a number is that number's currency
    sign and is dropped; a "$" heading a column ("$ change") stays. A lone ")" or "%"
    joins the number before it: "(1,234" ")" reads "(1,234)", "(9)" "%" reads "(9)%".
    """
    cells = [cell for cell in row if cell]
    out: list[str] = []
    for i, cell in enumerate(cells):
        if cell == "$" and i + 1 < len(cells) and _NUMBER_START.match(cells[i + 1]):
            continue
        if cell in _CLOSERS and out and _closes(out[-1], cell):
            out[-1] += cell
            continue
        out.append(cell)
    return out


class ReadableHTML(HTMLParser):
    """Drop hidden/non-content nodes; render each table row as one ``| a | b`` line.

    Text inside a table cell is buffered and written when its row ends. Text between the
    cells of a row continues the previous cell, exactly as it ran together in a flat text
    rendering, and every place where the flat text had a break (a row, a nested table, a
    stray end tag) still separates words, so the words do not depend on how rows are laid
    out. A table nested in a cell is written into that cell (its cells separated by spaces).
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[str] = []
        self.tables: list[list[list[str]]] = []
        self.table_stack: list[dict[str, Any]] = []
        self.headings: set[str] = set()
        self.heading_start: int | None = None
        self.pre = 0                          # open <pre> elements: their line breaks are kept

    def _target(self, depth: int | None = None) -> list[str]:
        """Where text goes now, looking only at the outermost ``depth`` open tables.

        The innermost open cell; else, inside an open row, the previous cell (reopened);
        else the page itself.
        """
        for state in reversed(self.table_stack[:depth]):
            if state["cell"] is not None:
                return state["cell"]
            if state["row"] is not None:
                state["cell"] = [state["row"].pop()] if state["row"] else []
                return state["cell"]
        return self.parts

    def _separate(self, depth: int | None = None) -> None:
        """A word break at the current place: a newline on the page, a space in a cell."""
        target = self._target(depth)
        target.append("\n" if target is self.parts else " ")

    def _in_row(self) -> bool:
        return any(state["row"] is not None or state["cell"] is not None
                   for state in self.table_stack)

    def _end_cell(self, state: dict[str, Any]) -> None:
        # The cell keeps its raw text (with any trailing break) until the row ends: text that
        # later reopens it must still be separated from it exactly as in the flat text.
        if state["cell"] is None:
            return
        text = "".join(state["cell"])
        state["cell"] = None
        if state["row"] is None:
            state["row"] = []
        state["row"].append(text)

    def _end_row(self, state: dict[str, Any]) -> None:
        """End the open row of the innermost table (``state``) and write it out."""
        self._end_cell(state)
        row, state["row"] = state["row"], None
        if row is None:
            return
        row = [" ".join(cell.split()) for cell in row]
        if any(row):
            state["rows"].append(row)         # native cells, for structured table metadata
        cells = _row_cells(row)
        target = self._target(len(self.table_stack) - 1)    # an enclosing table's cell, or the page
        if not cells:
            target.append("\n" if target is self.parts else " ")   # an empty row still breaks words
        elif target is self.parts:
            self.parts.append("\n| " + " | ".join(cells) + "\n")
        else:
            target.append(" " + " ".join(cells) + " ")

    def _end_table(self) -> None:
        state = self.table_stack[-1]
        self._end_row(state)
        self.table_stack.pop()
        if state["rows"]:
            self.tables.append(state["rows"])
        if self.table_stack:
            self._separate()                  # a nested table ends: a break in its cell
        else:
            self.parts.append(f"\n{_TABLE_END}\n")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        hidden = (tag in {"script", "style", "head", "ix:hidden"}
                  or "hidden" in attr or re.search(
                      r"(?:display\s*:\s*none|visibility\s*:\s*hidden)",
                      attr.get("style") or "", re.IGNORECASE))
        if self.hidden or hidden:
            if tag not in _VOID:
                self.hidden.append(tag)
            return
        if tag == "pre":
            self.pre += 1
        if tag == "table":
            if self.table_stack:
                self._separate()              # a nested table starts: a break in its cell
            else:
                self.parts.append(f"\n{_TABLE_START}\n")
            self.table_stack.append({"rows": [], "row": None, "cell": None})
            return
        if self.table_stack and tag == "tr":
            state = self.table_stack[-1]
            self._end_row(state)              # a previous row left open ends here
            state["row"] = []
            return
        if tag in {"td", "th"}:
            if not self.table_stack:          # a stray cell outside any table: a separator only
                self.parts.append("\t")
                return
            state = self.table_stack[-1]
            self._end_cell(state)             # a previous cell left open ends here
            if state["row"] is None:
                state["row"] = []
            state["cell"] = []
            return
        if tag in _BLOCKS:
            target = self._target()
            target.append("\n" if target is self.parts else " ")
        if tag in _HEADING_TAGS and not self._in_row():
            self.heading_start = len(self.parts)

    def handle_endtag(self, tag: str) -> None:
        if self.hidden:
            if tag in self.hidden:
                index = len(self.hidden) - 1 - self.hidden[::-1].index(tag)
                del self.hidden[index:]
            return
        if tag in _HEADING_TAGS and self.heading_start is not None:
            self.headings.add(" ".join("".join(self.parts[self.heading_start:]).split()))
            self.heading_start = None
        if tag == "pre":
            self.pre = max(0, self.pre - 1)
        if self.table_stack and tag in {"td", "th"}:
            self._end_cell(self.table_stack[-1])
            return
        if self.table_stack and tag == "tr":
            state = self.table_stack[-1]
            if state["row"] is None and state["cell"] is None:
                self._separate()              # a stray </tr> broke words in the flat text too
            else:
                self._end_row(state)
            return
        if tag == "table":
            if self.table_stack:
                self._end_table()
            else:
                self.parts.append("\n")
            return
        if tag in _BLOCKS:
            target = self._target()
            target.append("\n" if target is self.parts else " ")

    def handle_data(self, data: str) -> None:
        if self.hidden:
            return
        # The marker characters never come from a document (they become plain separators).
        data = data.replace(_TABLE_START, " ").replace(_TABLE_END, " ")
        self._target().append(data if self.pre else _TEXT_BREAKS.sub(" ", data))

    def parse_marked_section(self, i: int, report: int = 1) -> int:
        """Skip a marked section HTMLParser cannot read ("<![foo[x]]>", "<![ x"), instead of
        raising and failing the whole Source's index; its content is not text."""
        try:
            return super().parse_marked_section(i, report)
        except (AssertionError, ValueError):
            end = self.rawdata.find(">", i + 3)
            return end + 1 if end >= 0 else len(self.rawdata)

    def flush(self) -> None:
        """Write out tables the document left open, so no cell text is lost."""
        self.hidden.clear()
        while self.table_stack:
            self._end_table()


@dataclass(frozen=True)
class Projection:
    text: str
    sections: list[dict[str, Any]]
    tables: list[dict[str, Any]]
    # Character spans [start, end) of each top-level HTML table in ``text``, in order.
    table_spans: tuple[tuple[int, int], ...] = ()


def _wikitext(text: str) -> str:
    # Retain template contents as source text, but remove ordinary link markup.
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    text = re.sub(r"\[\[(?:[^]|]+\|)?([^]]+)\]\]", r"\1", text)
    text = re.sub(r"\[(https?://\S+)\s+([^]]+)\]", r"\2 (\1)", text)
    return re.sub(r"'{2,5}", "", text)


def shape_of(source_id: str) -> PayloadShape | None:
    """The payload shape a registered Source declares in its SPEC; None for an unregistered
    Source, whose Records have no text (their whole payload is values)."""
    known = specs().get(source_id)
    return known.shape if known else None


def project(record: Record) -> Projection:
    """The Record's text, sections and tables, read as its Source's payload shape declares.

    The shape's handler reads its ``body_field``: "html" (tables as rows, headings as sections),
    "wikitext", "text", or "section" (a heading line, then its text). A Record without that field
    (an image, a link Record, a table-form Source's values) has no text.
    """
    shape = shape_of(record.source_id)
    body = record.payload.get(shape.body_field) if shape is not None and shape.body_field else None
    tables: list[dict[str, Any]] = []
    html_headings: set[str] = set()
    html = bool(body) and shape.handler == "html"
    if not body:
        text = ""
    elif html:
        parser = ReadableHTML()
        parser.feed(str(body))
        parser.flush()
        text = "".join(parser.parts)
        html_headings = parser.headings
        tables = [{"id": f"table-{i + 1}", "title": " ".join(rows[0])[:160],
                   "rows": rows, "format": "html_cells",
                   "metadata": {"layout": "Native row/cell order; merged colspan/rowspan cells are not expanded into a rectangular grid."}}
                  for i, rows in enumerate(parser.tables)]
    elif shape.handler == "wikitext":
        text = _wikitext(str(body))
    elif shape.handler == "section":
        text = body["heading"] + "\n" + body["text"]
    elif shape.handler == "text":
        text = str(body)
    else:
        raise ValueError(f"{record.source_id}: payload shape handler {shape.handler!r} reads no body")
    text = unescape(text).replace("\xa0", " ")
    kept: list[str] = []
    spans: list[tuple[int, int]] = []
    offset, table_start = 0, None
    for raw in text.splitlines():
        line = re.sub(r"[\t \r\f\v]+", " ", raw).strip()
        if html and line == _TABLE_START:
            table_start = offset
        elif html and line == _TABLE_END:
            if table_start is not None and offset > table_start:
                spans.append((table_start, offset - 1))      # up to the end of its last row
            table_start = None
        elif line:
            kept.append(line)
            offset += len(line) + 1
    text = "\n".join(kept)
    sections = _sections(text, html_headings, tuple(spans))
    table = native_table(record)
    if table is not None:
        tables.append({"id": table["id"], "title": table.get("title", table["id"]),
                       "rows": table.get("cells", []), "format": "native_rows",
                       "metadata": {key: value for key, value in table.items() if key != "cells"}})
    return Projection(text, sections, tables, tuple(spans))


# --- Sections ----------------------------------------------------------------------------

def _heading_title(line: str, html_headings: set[str]) -> tuple[str, bool, bool] | None:
    """For a line that starts a section: its title, whether it ends in a page reference (a
    contents or index entry: "| Item 10. | Directors | 1", "Item 1. Business 4-5"), and
    whether it is a filing-style heading ("Item 7.", "PART II", "Explanatory Note", a "Table
    of Contents" back-link). Only filing-style headings appear in contents lists; wiki and
    <h1-6> titles are always sections."""
    if len(line) > 180:
        return None
    wiki = re.fullmatch(r"={2,6}\s*(.*?)\s*={2,6}", line)
    if wiki:
        return wiki[1], False, False
    if line.startswith("| "):
        # A heading may be laid out as a table row: "| ITEM 7. | Management's Discussion".
        cells = line[2:].split(" | ")
        if _HEADING.search(cells[0]):
            return " ".join(cells), len(cells) > 1 and bool(_PAGE_REF.match(cells[-1])), True
        return None
    if _HEADING.search(line):
        return line, bool(_TRAILING_PAGE.search(_LABEL.sub("", line))), True
    return (line, False, False) if line in html_headings else None


def _section_keys(titles: list[str]) -> list[str]:
    """A comparison key per heading: "part ii item 1" for items (numbered within their
    Part, so a 10-Q's two "Item 1" differ), otherwise the title without case or end marks.

    An Item numbered lower than the one before it, with no Part heading between them, starts
    a new list (an index after the body, without Part rows): its Part is unknown ("part  item 1").
    """
    keys, part, last = [], "", (0, "")
    for title in titles:
        text = " ".join(title.casefold().split())
        if match := re.match(r"part\s+([ivx]+)\b", text):
            part, last = match[1], (0, "")
            keys.append(f"part {part}")
        elif match := re.match(r"item\s+(\d+)([a-z]?)\b", text):
            number = (int(match[1]), match[2])
            if number < last:
                part = ""
            last = number
            keys.append(f"part {part} item {match[1]}{match[2]}")
        else:      # "Explanatory Note 1" in a contents list keys like the note itself
            keys.append(_TRAILING_PAGE.sub("", text).rstrip(" .:;,-—"))
    return keys


def _answers(row: str) -> bool:
    """Whether a table row's cells after its heading say something about the Item."""
    words = re.findall(r"[A-Za-z][A-Za-z'’-]+", " ".join(row[2:].split(" | ")[1:]))
    return any(word.islower() and word not in _SMALL_WORDS for word in words)


def _without_toc(candidates: list[tuple[int, str, bool, bool]], text: str,
                 table_spans: tuple[tuple[int, int], ...]) -> list[tuple[int, str]]:
    """Drop contents lists, cross-reference indexes and page back-links; keep every body section.

    ``candidates`` are ``(offset, title, ends_in_page_reference, filing_style)`` in document
    order. Only filing-style headings are ever dropped, and only on evidence; a heading that
    is merely repeated stays (a duplicate entry in the map costs less than a lost section).
    1. A heading ending in a page reference is a contents or index entry when that is
       corroborated: it is a table row, its key recurs, or it stands in a row of PAGED_RUN
       plain headings that all end in page references ("ITEM 3. ... See Note 15" alone, or
       next to "ITEM 15. EXHIBITS (a)", is a body heading).
    2. A table whose rows are mostly filing headings (at least three) is a contents list or an
       index when its rows mostly end in page references, or when most of its keys recur
       elsewhere and its rows do not mostly answer the Items ("Incorporated by reference to
       ..." makes a table body, as in a Part III cross-reference table).
    3. Outside tables, headings whose entries (text up to the next filing heading) are short
       and hold no sentence form runs, through entries already dropped; a run never names a
       key twice, so the body's own "PART I" right after a list starts afresh. A run of at
       least TOC_RUN such headings is a plain-text contents list: its headings that recur
       elsewhere go, and so does the heading right after it when that heading's entry is long
       (a list's last item that absorbed boilerplate) and recurs later. If every copy of a key
       was caught this way, the copy from the shortest run stays (a contents list names most
       headings, a run in the body a few), then the one spanning most text to the next
       heading of its level, then the later one. A run that lost most of its recurring
       headings this way is a list, so its headings that occur once go too, but only those
       between its first and last recurring one (a title line of its own, such as "Management's
       Discussion and Analysis" under "Item 7."; the body's first heading can end a run).
    4. "Table of Contents" repeated is a back-link on every page: every copy goes.
    """
    starts = [table_start for table_start, _ in table_spans]

    def table_of(offset: int) -> int | None:
        index = bisect_right(starts, offset) - 1
        return index if index >= 0 and offset < table_spans[index][1] else None

    filing = [i for i, candidate in enumerate(candidates) if candidate[3]]
    keys = dict(zip(filing, _section_keys([candidates[i][1] for i in filing]), strict=True))
    # An Item named before any Part (a contents list without Part rows) is the Item of that
    # number in the one Part that has it ("Item 7." -> "part ii item 7"); a 10-Q's "Item 1",
    # in both Parts, stays apart.
    parts_of: dict[str, set[str]] = {}
    for key in keys.values():
        if match := re.fullmatch(r"part \S+ item (\S+)", key):
            parts_of.setdefault(match[1], set()).add(key)
    for i, key in keys.items():
        if (match := re.fullmatch(r"part  item (\S+)", key)) and len(parts_of.get(match[1], ())) == 1:
            keys[i] = next(iter(parts_of[match[1]]))
    tables = {i: table_of(candidates[i][0]) for i in filing}
    copies = Counter(keys.values())
    paged = {i for i in filing if candidates[i][2]}
    paged_run: dict[int, int] = {}            # length of the row of page-referenced headings
    streak: list[int] = []
    for i in [*filing, None]:
        if i is not None and i in paged:
            streak.append(i)
            continue
        paged_run.update({j: len(streak) for j in streak})
        streak = []
    drop = {i for i in paged if tables[i] is not None or copies[keys[i]] > 1 or paged_run[i] >= PAGED_RUN}
    by_table: dict[int, list[int]] = {}
    for i in filing:
        if tables[i] is not None:
            by_table.setdefault(tables[i], []).append(i)
    unpaged_elsewhere = Counter(keys[i] for i in filing if i not in paged)
    for table, members in by_table.items():
        rows = text[table_spans[table][0]:table_spans[table][1]].count("\n| ") + 1
        if len(members) < 3 or len(members) < INDEX_SHARE * rows:
            continue
        mine = Counter(keys[i] for i in members if i not in paged)
        recurring = sum(unpaged_elsewhere[keys[i]] > mine[keys[i]] for i in members)
        answering = sum(_answers(text[candidates[i][0]:text.find("\n", candidates[i][0]) % (len(text) + 1)])
                        for i in members)
        if 2 * sum(i in paged for i in members) > len(members) or (
                2 * recurring > len(members) and 2 * answering <= len(members)):
            drop.update(members)

    order = [i for i in filing if keys[i] != "table of contents"]
    next_filing = {a: (candidates[b][0] if b is not None else len(text))
                   for a, b in zip(order, [*order[1:], None][:len(order)], strict=True)}

    def entry(i: int) -> str:            # what follows the heading line, up to the next filing heading
        end = next_filing.get(i, len(text))
        line_end = text.find("\n", candidates[i][0])
        return text[line_end + 1 if 0 <= line_end < end else end:end].strip()

    level = {i: 0 if keys[i].startswith("part ") and " item " not in keys[i] else 1 for i in filing}
    next_part, next_any, ends_at = len(text), len(text), {}
    for i in reversed(order):                # the next heading of the same or a higher level
        ends_at[i] = next_part if level[i] == 0 else next_any
        next_any = candidates[i][0]
        if level[i] == 0:
            next_part = candidates[i][0]

    def span(i: int) -> int:
        return ends_at.get(i, len(text)) - candidates[i][0]

    remaining = [i for i in filing if i not in drop]
    counts = Counter(keys[i] for i in remaining)
    short = {i for i in remaining if tables[i] is None and len(entry(i)) <= TOC_CHARS
             and not _SENTENCE_IN.search(entry(i))}
    listed = {i for i in short if counts[keys[i]] > 1}
    position = {i: index for index, i in enumerate(filing)}
    kept_by_key: dict[str, list[int]] = {}
    for i in remaining:
        kept_by_key.setdefault(keys[i], []).append(i)
    caught: set[int] = set()
    run_size: dict[int, int] = {}
    runs: list[list[int]] = []               # every run caught as a possible list
    run: list[int] = []
    run_keys: set[str] = set()
    for i in [*filing, None]:
        inside = i is not None and (i in drop or i in short)
        if inside and keys[i] not in run_keys:
            run.append(i)
            run_keys.add(keys[i])
            continue
        if sum(j in drop or j in listed for j in run) >= TOC_RUN and any(j in listed for j in run):
            caught.update(j for j in run if j in listed)
            run_size.update({j: len(run) for j in run})
            runs.append(run)
            after = filing[position[run[-1]] + 1] if position[run[-1]] + 1 < len(filing) else None
            if (after is not None and after not in drop and len(entry(after)) > TOC_CHARS
                    and kept_by_key[keys[after]][-1] > after):
                caught.add(after)         # a list's last entry, followed by boilerplate
                run_size[after] = len(run)
        run, run_keys = ([i], {keys[i]}) if inside else ([], set())
    for key in {keys[i] for i in caught}:
        same = kept_by_key[key]
        if all(i in caught for i in same):
            caught.discard(max(same, key=lambda i: (-run_size.get(i, 0), span(i), i)))
    for members in runs:
        named = [j for j in members if j in listed]
        if 2 * sum(j in caught for j in named) > len(named):          # a list, not the body
            inside = members[members.index(named[0]) + 1:members.index(named[-1])]
            caught.update(j for j in inside if j not in listed)
    drop |= caught
    if sum(keys[i] == "table of contents" for i in filing if i not in drop) > 1:
        drop.update(i for i in filing if keys[i] == "table of contents")
    return [candidates[i][:2] for i in range(len(candidates)) if i not in drop]


def _sections(text: str, html_headings: set[str],
              table_spans: tuple[tuple[int, int], ...] = ()) -> list[dict[str, Any]]:
    """Headings with character spans, after contents lists and index entries are removed."""
    candidates: list[tuple[int, str, bool, bool]] = []
    offset = 0
    for line in text.split("\n"):
        heading = _heading_title(line, html_headings)
        if heading:
            candidates.append((offset, *heading))
        offset += len(line) + 1
    sections = [{"id": f"section-{i + 1}", "title": title, "start": start}
                for i, (start, title) in enumerate(_without_toc(candidates, text, table_spans))]
    if not sections or sections[0]["start"] != 0:
        sections.insert(0, {"id": "introduction", "title": "Introduction", "start": 0})
    for i, section in enumerate(sections):
        section["end"] = sections[i + 1]["start"] if i + 1 < len(sections) else len(text)
    return sections


# --- Amendment notes ---------------------------------------------------------------------

# A period ends a sentence unless it closes one of these abbreviations ("Tesla, Inc.") or
# an initial ("John J. Smith"), and even then when a usual sentence opener follows
# ("... in Part I. No other changes ..."); "Form 10-K." always ends one.
_ABBREVIATION = re.compile(r"(?:\b(?:No|Nos|Inc|Corp|Co|Ltd|LLC|Messrs|Mr|Mrs|Ms|Dr|St|Jr|Sr|vs|"
                           r"U\.S|e\.g|i\.e|Reg|Sec|Art)|(?:^|\s)[A-Z])\.$")
_OPENER = re.compile(r"[“\"‘'(]*(?:This|The|These|That|We|Our|It|In|On|As|At|Accordingly|"
                     r"Consequently|Except|No|Such|Other|Any|All|Each|For|Pursuant|Unless|If)\b")
_SENTENCE_END = re.compile(r"[.!?][”\"’')]*\s+(?=[“\"‘'(]*[A-Z])")
# A sentence about the filing itself ...
_SUBJECT = re.compile(r"\bamendment\b|\b10-[KQ]/A\b|\bthis (?:report|filing)\b", re.IGNORECASE)
# ... that states its purpose (strong) or only that it amends the original (weak).
_PURPOSE = re.compile(r"\b(?:being filed|is filed|are filed|purpose|solely|restates?|to restate|"
                      r"corrects?|to correct|to (?:include|file|furnish|provide|add|reflect|replace|"
                      r"update|disclose)|(?:to amend|amends?)\s+(?:part|item)s?\b)", re.IGNORECASE)
_AMENDS = re.compile(r"\bamends?\b", re.IGNORECASE)
# The sentence that bounds the scope: "This Amendment does not otherwise change ...".
_UNCHANGED = re.compile(r"\b(?:does|do|will) not(?: otherwise)? (?:change|amend|modify|update|restate)\b|"
                        r"\bno other changes?\b", re.IGNORECASE)
_DEFINED_TERM = re.compile(r"\s*\([^()]*[“\"][^()]*\)")       # (the “Original Form 10-K”)
_CONNECTIVE = re.compile(r"^(?:Accordingly|Consequently|Therefore|As a result|In addition|"
                         r"Additionally|Furthermore|Further),\s*", re.IGNORECASE)
UNCHANGED_CHARS = 90    # room the scope-bounding sentence gets inside NOTE_CHARS


def _sentences(text: str) -> list[str]:
    sentences, start = [], 0
    for match in _SENTENCE_END.finditer(text):
        if _ABBREVIATION.search(text[start:match.start() + 1]) and not _OPENER.match(text, match.end()):
            continue
        sentences.append(text[start:match.end()].strip())
        start = match.end()
    if text[start:].strip():
        sentences.append(text[start:].strip())
    return sentences


def _tidy(sentence: str) -> str:
    """Without defined-term parentheses and a leading "Accordingly,"; capitalised."""
    text = _CONNECTIVE.sub("", _DEFINED_TERM.sub("", sentence)).strip()
    return text[:1].upper() + text[1:]


def _shorten(text: str, limit: int) -> str:
    """``text`` cut at a word boundary to at most ``limit`` characters, marked with "…"."""
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit - 1)
    return text[:cut if cut > 0 else limit - 1].rstrip(" ,;:") + "…"


def amendment_note(projection: Projection) -> str | None:
    """What an amendment changes, quoted from its own Explanatory Note (≤ NOTE_CHARS).

    The first sentence about the filing that states its purpose ("this Amendment ... is
    being filed solely to amend Part III ..."); else the first that only says it amends the
    original; else the note's first sentence. When the note also bounds the scope ("does not
    otherwise change ... the Original Form 10-K"), that sentence follows, so an agent can
    tell from the label alone whether, say, revenue is affected. Defined-term parentheses
    and a leading "Accordingly," are dropped. Only the amendment's own text is read.
    """
    notes = [section for section in projection.sections
             if re.match(r"explanatory\s+note\b", section["title"], re.IGNORECASE)]
    if not notes:
        return None
    # The note itself, not a contents entry that kept its heading: the one with the most text.
    section = max(notes, key=lambda section: section["end"] - section["start"])
    body = []
    for number, line in enumerate(projection.text[section["start"]:section["end"]].split("\n")):
        if number == 0:      # the heading, and any text that follows it on the same line
            line = re.sub(r"^\|?\s*explanatory\s+note\b[\s.:—-]*", "", line, flags=re.IGNORECASE)
        body.append(line[2:].replace(" | ", " ") if line.startswith("| ") else line)
    sentences = _sentences(" ".join(" ".join(body).split()))
    if not sentences:
        return None
    about = [sentence for sentence in sentences if _SUBJECT.search(sentence)]
    purpose = next((sentence for sentence in about if _PURPOSE.search(sentence)), None) or next(
        (sentence for sentence in about if _AMENDS.search(sentence)), sentences[0])
    bound = next((sentence for sentence in sentences
                  if sentence is not purpose and _UNCHANGED.search(sentence)), None)
    if bound is None:
        return _shorten(_tidy(purpose), NOTE_CHARS)
    second = _shorten(_tidy(bound), UNCHANGED_CHARS)
    first = _shorten(_tidy(purpose), NOTE_CHARS - len(second) - 3)
    parts = [first, second] if sentences.index(purpose) < sentences.index(bound) else [second, first]
    return parts[0] + (" " if parts[0].endswith("…") else " … ") + parts[1]


def source_url(record: Record) -> str | None:
    """The public URL of the Record's own document: the first non-empty field among its Source's
    declared ``url_fields`` (a payload field, or ``"provenance.<key>"``), else None."""
    shape = shape_of(record.source_id)
    for name in shape.url_fields if shape is not None else ():
        key = name.removeprefix("provenance.")
        holder = record.provenance if key != name else record.payload
        if holder.get(key):
            return str(holder[key])
    return None


def native_table(record: Record) -> dict[str, Any] | None:
    """The Record's native table (``{"id", "title", "cells", ...}`` in its Source's declared
    ``table_field``), or None."""
    shape = shape_of(record.source_id)
    table = record.payload.get(shape.table_field) if shape is not None and shape.table_field else None
    return table if isinstance(table, dict) else None


def structured_data(record: Record) -> dict[str, Any]:
    """Every payload field but the body the Source's shape reads as text: complete numbers,
    distributions and native tables, without the long prose."""
    shape = shape_of(record.source_id)
    body = shape.body_field if shape is not None else None
    return {key: value for key, value in record.payload.items() if key != body}


def title(record: Record) -> str:
    """A short human label that carries the content period, form and version when known.

    Each Source writes its own label (``title`` in its package); an unregistered Source or an
    empty label falls back to the document's own title (the shape's ``title_field``) or the
    Record's logical key.
    """
    known = specs().get(record.source_id)
    if record.payload_kind == TOMBSTONE:
        # A deletion has no content for the Source's title function to read.
        return f"{record.source_id} {record.logical_key} (deleted)"
    text = known.title(record) if known else None
    if not text:
        own = record.payload.get(known.shape.title_field) if known and known.shape.title_field else None
        text = str(own or f"{record.source_id} {record.logical_key}")
    return " ".join(text.split())[:240]


def projection_identity(source_id: str, *, part: str = "all") -> str:
    """Everything besides its Records that shapes what this module gives for one Source.

    A digest of the shared rules (``PROJECTION_RULES``), the Source's declared payload shape and
    all the code its title function reaches in ``worldreset`` (``code_digest``: helpers it
    imports, constants, a factory's captured values). Every persisted artifact derived from
    projected Records (a segment's BM25 index, vector segments, a new Retriever's own index)
    keys itself by this per Source, so changing one Source's shape or title rebuilds that
    Source's artifacts and no other's. ``part`` narrows it for an artifact that reads less:
    ``"text"`` is what ``project(record).text`` depends on (the rules, the handler and the body
    field), ``"title"`` what ``title(record)`` depends on (the rules, the title function and
    the title field it falls back to).
    """
    known = specs().get(source_id)
    shape = known.shape if known else None
    if part == "text":
        parts: dict[str, Any] = {"handler": shape and shape.handler, "body": shape and shape.body_field}
    elif part == "title":
        parts = {"title": _title_digest(known.title) if known else None,
                 "title_field": shape and shape.title_field}
    elif part == "all":
        parts = {"shape": asdict(shape) if shape else None,
                 "title": _title_digest(known.title) if known else None}
    else:
        raise ValueError(f"part must be 'all', 'text' or 'title', not {part!r}")
    body = json.dumps({"rules": PROJECTION_RULES, "part": part, **parts}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


@cache
def _title_digest(function: Callable[..., Any]) -> str:
    """The code a title function reaches, read once per process (the code it runs)."""
    return reached_code_digest(function)


def search_text(record: Record, projection: Projection) -> str:
    """The text BM25 ranks: title, compact structured values, then the readable body."""
    return title(record) + "\n" + json.dumps(structured_data(record), ensure_ascii=False) + "\n" + projection.text


# --- Display lines -----------------------------------------------------------------------

def wrap_lines(text: str, width: int = LINE_WIDTH) -> list[tuple[int, str]]:
    """Split projection text into display lines ``(start offset, text)``.

    Lines break at newlines and, when longer than ``width``, at the last space before
    the limit, so a number or word is never split unless one token exceeds the width.
    A table row (``| a | b``) up to ROW_WIDTH characters stays one line, so one ``#L``
    anchor is one row; a longer row wraps like prose, never so that its continuation
    starts with "|" and looks like a row of its own.
    """
    lines: list[tuple[int, str]] = []
    offset = 0
    for raw in text.split("\n"):
        limit = len(raw) if raw.startswith("| ") and len(raw) <= ROW_WIDTH else width
        start = 0
        while start < len(raw):
            stop = len(raw)
            if stop - start > limit:
                cut = raw.rfind(" ", start, start + limit + 1)
                while cut > start and raw.startswith("|", cut + 1):
                    cut = raw.rfind(" ", start, cut)
                # A cut that would leave a line of just "|" is no cut: break the long token.
                stop = cut if cut > start and raw[start:cut].strip(" |") else start + limit
            lines.append((offset + start, raw[start:stop]))
            start = stop
            while start < len(raw) and raw[start] == " ":
                start += 1
        offset += len(raw) + 1
    return lines


def line_at(lines: list[tuple[int, str]], position: int) -> int:
    """0-based index of the display line that contains a character offset."""
    starts = [start for start, _ in lines]
    return max(0, bisect_right(starts, position) - 1)


def table_span(projection: Projection, position: int) -> tuple[int, int] | None:
    """The character span of the HTML table that contains ``position``, if any."""
    spans = projection.table_spans
    index = bisect_right([start for start, _ in spans], position) - 1
    return spans[index] if index >= 0 and position < spans[index][1] else None


def section_start(projection: Projection, position: int) -> int:
    """The character offset where the section containing ``position`` begins."""
    return max((section["start"] for section in projection.sections if section["start"] <= position),
               default=0)


def _joined(text: str, lines: list[tuple[int, str]], first: int, last: int) -> str:
    """Display lines ``first``..``last - 1``: " / " between source lines, a space within one."""
    out = [lines[first][1]]
    for i in range(first + 1, last):
        previous_end = lines[i - 1][0] + len(lines[i - 1][1])
        out.append((" / " if "\n" in text[previous_end:lines[i][0]] else " ") + lines[i][1])
    return "".join(out)


def _cut_row(row: str, limit: int = HEADER_CHARS) -> str:
    """A table row shortened at a cell boundary near ``limit`` characters."""
    if len(row) <= limit:
        return row
    cut = row.rfind(" | ", 0, limit)
    if cut <= 0:
        cut = row.rfind(" ", 0, limit)
    return (row[:cut] if cut > 0 else row[:limit]) + " …"


def snippet(projection: Projection, lines: list[tuple[int, str]], index: int,
            budget: int = SNIPPET_CHARS) -> str:
    """Whole display lines from ``index`` until about ``budget`` characters.

    Source lines are joined by " / ", so table rows and paragraphs stay apart. A hit
    inside a table is preceded by the table's first HEADER_ROWS rows (its header), then
    "…" when rows between the header and the hit are left out.
    """
    if not lines:
        return ""
    text = projection.text
    cursor, size = index, 0
    while cursor < len(lines) and cursor - index < SNIPPET_LINES and (
            cursor == index or size + len(lines[cursor][1]) <= budget):
        size += len(lines[cursor][1]) + 1
        cursor += 1
    body = _joined(text, lines, index, cursor)
    tail = "…" if cursor < len(lines) else ""
    table = table_span(projection, lines[index][0])
    row_start = text.rfind("\n", 0, lines[index][0]) + 1
    if table is None or row_start <= table[0]:
        return ("…" if index > 0 else "") + body + tail
    before = text[table[0]:row_start - 1].split("\n")       # whole rows above the hit's row
    header = " / ".join(_cut_row(row) for row in before[:HEADER_ROWS])
    gap = " / … / " if len(before) > HEADER_ROWS else " / "
    return ("…" if table[0] > 0 else "") + header + gap + body + tail


def section_lines(projection: Projection, lines: list[tuple[int, str]]) -> list[tuple[str, int]]:
    """Section headings with their 1-based display line, in document order."""
    out, seen = [], set()
    for section in projection.sections:
        if section["end"] <= section["start"]:
            continue
        number = line_at(lines, section["start"]) + 1
        if number not in seen:
            seen.add(number)
            out.append((section["title"][:80], number))
    return out


def best_hit(text: str, terms: list[str]) -> tuple[int, list[str]] | None:
    """Character offset of the best query-term window in ``text`` and the terms it covers."""
    selected = _excerpt_match(text, terms)
    if selected is None:
        return None
    _, match, covered = selected
    return match, covered


def _excerpt_match(text: str, terms: list[str]) -> tuple[int, int, list[str]] | None:
    """Choose a small source-local window by term coverage, then adjacent query phrases,
    then a match inside a table (its row holds the exact figure under its header).

    Window sizes are measured without the table-cell separators ("| " opening a row,
    " | " between cells), so how rows are laid out does not move the choice. Token
    case-folding matches lexical search. No corpus statistics or document ranking enter
    this presentation decision.
    """
    term_set = set(terms)
    separators = [match.end() for match in re.finditer(r"(?m)^\| | \| ", text)]

    def compact(position: int) -> int:          # each separator counts as one space
        return position - 2 * bisect_right(separators, position)

    hits = []                                  # (compact start, real start, token index, token)
    token_index = 0
    for word in re.finditer(r"\w+", text):
        for token in re.findall(r"\w+", word.group().casefold()):
            if token in term_set:
                hits.append((compact(word.start()), word.start(), token_index, token))
            token_index += 1
    if not hits:
        return None
    starts = [hit[0] for hit in hits]
    query_pairs = set(pairwise(terms))
    best = None
    window = 420
    candidates = sorted({start for hit in hits for start in (max(0, hit[0] - 100), hit[0])})
    for start in candidates:
        inside = hits[bisect_left(starts, start):bisect_right(starts, start + window - 1)]
        covered = {item[3] for item in inside}
        phrases = [(left, right) for left, right in pairwise(inside)
                   if right[2] == left[2] + 1 and (left[3], right[3]) in query_pairs]
        pair_coverage = len({(left[3], right[3]) for left, right in phrases})
        match = phrases[0][0][1] if phrases else inside[0][1]
        in_table = text.startswith("| ", text.rfind("\n", 0, match) + 1)
        # First occurrence settles equal windows, keeping repeated calls deterministic.
        score = (len(covered), pair_coverage, in_table, -start)
        if best is None or score > best[0]:
            best = (score, start, match, sorted(covered))
    return best[1], best[2], best[3]


def metadata_matches(record: Record, terms: list[str]) -> list[str]:
    """Structured field names whose values contain a query term (for metadata-only hits)."""
    matched, term_set = [], set(terms)

    def visit(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, f"{path}.{key}" if path else key)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{path}[{index}]")
        elif term_set.intersection(re.findall(r"\w+", (path + " " + str(value)).casefold())):
            matched.append(path)

    visit(structured_data(record), "")
    return matched
