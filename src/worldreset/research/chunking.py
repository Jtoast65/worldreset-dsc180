"""The standard chunker: a Record's projection text cut into title-prefixed passages.

Dense Retrievers embed passages, not whole Records: a vector of a long article blurs what
each part says, and embedding models have an input limit. Every Source that turns dense
retrieval on uses this one chunker, so its rule is versioned (``CHUNKER_VERSION``) and part of
every Source's chunk identity (``chunk_identity``), by which its vector segments are keyed: a
different rule means different chunk texts, offsets and vectors, so stored vectors are rebuilt
rather than silently reused.

The rule:

1. Take the Record's projection text (``projection.project(record).text``), the same text
   ``read`` shows and ``#L`` anchors count, so every chunk can carry an offset into it.
2. Split it into sentences at each run of whitespace that follows ".", "!" or "?".
3. A sentence longer than ``MAX_CHARS`` is broken at its line breaks (a table's rows, a list),
   then a line still too long at the last whitespace before the limit, then hard at the limit.
4. Pack consecutive pieces, joined by one space, while the chunk stays within ``MAX_CHARS``
   characters. Chunks do not overlap.
5. Prepend the title and a blank line: ``f"{title}\\n\\n{body}"``, or the body alone without a
   title. The title is the document's own when the Source declares where it is (its payload
   shape's ``title_field``, e.g. a news headline), even an empty one, and otherwise the Source's
   label (``projection.title``).
6. A Record with no projection text has one title-only chunk, or none without a title.

Each Chunk carries ``start`` and ``end``, offsets into the projection text of its first and
last sentence. ``start`` is the Candidate anchor a dense match opens at
(``line_at(wrap_lines(text), start)``).

The rule is FutureSim's (OpenForecaster/futuresim, ``agents/search_tools/chunking.py``, as
read at commit ``efe796b9``): the article title prepended to every chunk with a blank line,
a split at whitespace after ".", "!" or "?", greedy packing up to 512 tokens x 4 characters
= 2,048 characters, no overlap. Its public table ``shash42/forecast-news-embeddings`` holds
16,207,764 chunks of 7,911,857 articles, about 2.05 chunks per article. The splitter here is
WorldReset's own code, and it differs in two known ways: FutureSim keeps a sentence longer
than 2,048 characters whole (its longest chunk on the August 2026 sample was 7,415
characters), and it cuts the raw Parquet ``content``, while this cuts the projection text
(HTML entities decoded, blank lines and repeated spaces removed). So a public vector is
reused only after ``embedding.PrecomputedTable`` has compared our chunk texts with the
table's ``content`` after whitespace normalisation (``normalise``); a Record whose chunks
differ gets no reused vector and is counted as a coverage gap.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from worldreset.core.models import Record
from worldreset.research.projection import project, projection_identity, shape_of, title

CHUNKER_VERSION = "sentences-2048-title-v1"
MAX_CHARS = 2_048      # FutureSim's 512 tokens x 4 characters; the title is not counted

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
Span = tuple[int, int]     # [start, end) in the projection text


@dataclass(frozen=True)
class Chunk:
    """One passage of a Record: what is embedded, and where it sits in the projection text."""

    index: int     # position among the Record's chunks (FutureSim's chunk_index)
    start: int     # offset of its first sentence in the projection text: the anchor
    end: int       # offset just after its last sentence
    text: str      # title, blank line, then the sentences joined by single spaces


def normalise(text: str) -> str:
    """Whitespace collapsed to single spaces: how chunk texts are compared with others."""
    return " ".join(text.split())


def chunk_title(record: Record) -> str:
    """The title prepended to a Record's chunks.

    The document's own title when its Source's payload shape names a ``title_field`` (a news
    headline; a Record without one gets no title, as in FutureSim), otherwise the Source's label.
    """
    shape = shape_of(record.source_id)
    if shape is not None and shape.title_field:
        return normalise(str(record.payload.get(shape.title_field) or ""))
    return normalise(title(record))


def chunk_identity(source_id: str) -> str:
    """Everything besides its Records that shapes one Source's chunk texts: this rule
    (``CHUNKER_VERSION``), the projection text (``projection_identity(part="text")``) and where
    chunk titles come from: the declared title field, or else the label
    (``projection_identity(part="title")``). Its vector segments are keyed by it. So a new title
    function rebuilds the vectors of a Source whose chunks lead with its label, but not news's,
    whose lead with the headline; a new URL field rebuilds no vectors."""
    shape = shape_of(source_id)
    titles = ({"field": shape.title_field} if shape is not None and shape.title_field
              else {"label": projection_identity(source_id, part="title")})
    body = json.dumps({"chunker": CHUNKER_VERSION, "titles": titles,
                       "text": projection_identity(source_id, part="text")}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def chunk_record(record: Record) -> list[Chunk]:
    """The standard chunks of one Record."""
    return chunk_text(project(record).text, chunk_title(record))


def chunk_text(text: str, title: str = "", limit: int = MAX_CHARS) -> list[Chunk]:
    """Cut projection text into chunks of at most ``limit`` characters, each led by ``title``."""
    head = f"{title}\n\n" if title else ""
    spans = split(text, limit)
    if not spans:
        return [Chunk(0, 0, 0, title)] if title else []
    chunks = []
    for index, pieces in enumerate(spans):
        body = " ".join(text[start:end] for start, end in pieces)
        chunks.append(Chunk(index, pieces[0][0], pieces[-1][1], head + body))
    return chunks


def split(text: str, limit: int = MAX_CHARS) -> list[list[Span]]:
    """The pieces of each chunk, in order: sentence spans packed up to ``limit`` characters."""
    chunks: list[list[Span]] = []
    current: list[Span] = []
    size = 0
    for piece in (piece for sentence in _sentences(text) for piece in _fit(text, sentence, limit)):
        length = piece[1] - piece[0]
        if current and size + 1 + length > limit:
            chunks.append(current)
            current, size = [], 0
        size += length + (1 if current else 0)
        current.append(piece)
    if current:
        chunks.append(current)
    return chunks


def _sentences(text: str) -> list[Span]:
    """Sentence spans: text between runs of whitespace that follow ".", "!" or "?"."""
    spans, start = [], 0
    for gap in _SENTENCE_END.finditer(text):
        spans.append((start, gap.start()))
        start = gap.end()
    spans.append((start, len(text)))
    return [_strip(text, span) for span in spans if text[span[0]:span[1]].strip()]


def _fit(text: str, span: Span, limit: int) -> list[Span]:
    """A sentence as pieces of at most ``limit`` characters: itself when it fits, else its
    lines, and a line still too long cut at its last whitespace before the limit (hard
    without one). Pieces never start or end with whitespace."""
    start, end = span
    if end - start <= limit:
        return [span]
    pieces = []
    for line in re.finditer(r"[^\n]+", text[start:end]):
        lo, hi = _strip(text, (start + line.start(), start + line.end()))
        while hi - lo > limit:
            cut = lo + limit
            while cut > lo and not text[cut].isspace():
                cut -= 1
            stop = cut if cut > lo else lo + limit
            pieces.append(_strip(text, (lo, stop)))
            lo, hi = _strip(text, (stop, hi))
        if hi > lo:
            pieces.append((lo, hi))
    return [piece for piece in pieces if piece[1] > piece[0]]


def _strip(text: str, span: Span) -> Span:
    """``span`` without leading and trailing whitespace."""
    start, end = span
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end
