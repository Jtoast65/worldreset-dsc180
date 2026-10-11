"""The standard chunker: FutureSim's rule on ordinary text, bounded chunks on the rest, and
offsets that open the right display line."""

from __future__ import annotations

import random
import re
from datetime import UTC, datetime
from itertools import pairwise

from worldreset.core.models import AvailabilityEvidence, Record
from worldreset.research.chunking import MAX_CHARS, chunk_record, chunk_text, chunk_title, normalise
from worldreset.research.projection import line_at, project, wrap_lines

WHEN = datetime(2026, 8, 1, tzinfo=UTC)
WORDS = ["storm", "rate", "court", "vote", "wheat", "price", "senate", "drought", "bank", "port"]


def record(source: str, payload: dict) -> Record:
    return Record(f"{source}:a", source, "fixture", "a", "a", None, WHEN,
                  AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text", payload, {}, "fixture")


def futuresim_rule(title: str, content: str, limit: int = MAX_CHARS) -> list[str]:
    """FutureSim's published rule, written out independently as this test's oracle: split at
    whitespace after . ! ?, pack greedily with single spaces, title and a blank line first."""
    if not content.strip():
        return [title] if title else []
    chunks, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", content.strip()):
        if current and len(current) + len(sentence) + 1 > limit:
            chunks.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}" if current else sentence
    chunks.append(current)
    return [f"{title}\n\n{chunk}" if title else chunk for chunk in chunks]


def article(rng: random.Random, sentences: int) -> str:
    """Raw article text: sentences of 4-60 words, some paragraph breaks and double spaces."""
    out = []
    for _ in range(sentences):
        words = " ".join(rng.choices(WORDS, k=rng.randint(4, 60)))
        out.append(words.capitalize() + rng.choice([".", ".", "!", "?"]))
        out.append(rng.choice([" ", " ", "  ", "\n\n", "\n"]))
    return "".join(out).strip()


def test_ordinary_articles_chunk_exactly_as_futuresim_after_whitespace_normalisation() -> None:
    rng = random.Random(4)
    for _ in range(200):
        text = article(rng, rng.randint(1, 80))
        news = record("forecast-news", {"title": "Ports  close as storm nears", "text": text})
        ours = [chunk.text for chunk in chunk_record(news)]
        theirs = futuresim_rule("Ports  close as storm nears", text)
        assert [normalise(t) for t in ours] == [normalise(t) for t in theirs]
        assert all(len(t.split("\n\n", 1)[1]) <= MAX_CHARS for t in ours)


def test_each_chunk_is_a_span_of_the_projection_text_and_opens_its_display_line() -> None:
    rng = random.Random(5)
    text = article(rng, 120)
    news = record("forecast-news", {"title": "Wheat prices", "text": text})
    projection = project(news).text
    lines = wrap_lines(projection)
    chunks = chunk_record(news)
    assert len(chunks) > 3
    for index, chunk in enumerate(chunks):
        assert chunk.index == index
        body = chunk.text.split("\n\n", 1)[1]
        assert normalise(projection[chunk.start:chunk.end]) == normalise(body)
        assert projection[chunk.start:].startswith(body[:40])
        start, line = lines[line_at(lines, chunk.start)]
        assert start <= chunk.start < start + len(line)        # the anchor's line holds it
    # Chunks follow each other: nothing is skipped, nothing overlaps.
    assert normalise(" ".join(c.text.split("\n\n", 1)[1] for c in chunks)) == normalise(projection)
    assert all(a.end < b.start for a, b in pairwise(chunks))


def test_a_sentence_longer_than_the_limit_is_cut_at_spaces_and_a_long_token_hard() -> None:
    sentence = " ".join(["word"] * 1500) + "."                     # 7,500 characters, one sentence
    token = "x" * 5000
    text = f"Short opening. {sentence} {token} Closing words."
    chunks = chunk_text(text, "Title")
    bodies = [chunk.text.removeprefix("Title\n\n") for chunk in chunks]
    assert all(len(body) <= MAX_CHARS for body in bodies)
    assert max(map(len, bodies)) == MAX_CHARS                       # the token is cut hard
    assert normalise(" ".join(bodies)).replace(" ", "") == normalise(text).replace(" ", "")
    assert [chunk.start for chunk in chunks] == sorted({chunk.start for chunk in chunks})
    # FutureSim would have kept the long sentence whole: such a Record fails verification.
    assert len(futuresim_rule("Title", text)[1]) > MAX_CHARS


def test_cuts_inside_a_long_line_skip_any_whitespace() -> None:
    for space in (" ", "\u2009", "\u3000"):
        chunks = chunk_text(f"abcde{space}fgh{space}{space}ijklmnop", "T", 5)
        assert [chunk.text for chunk in chunks] == ["T\n\nabcde", "T\n\nfgh", "T\n\nijklm", "T\n\nnop"]
        text = f"abcde{space}fgh{space}{space}ijklmnop"
        assert all(not text[chunk.start].isspace() for chunk in chunks)


def test_titles_empty_text_and_no_title() -> None:
    [only] = chunk_text("", "Headline only")
    assert only.text == "Headline only" and (only.start, only.end) == (0, 0)
    assert chunk_text("", "") == []
    [plain] = chunk_text("One sentence. Two sentences.", "")
    assert plain.text == "One sentence. Two sentences." and (plain.start, plain.end) == (0, 28)
    # The document's own title, even an empty one; else the Source's label.
    assert chunk_title(record("forecast-news", {"title": " Storm  nears ", "text": "x"})) == "Storm nears"
    assert chunk_title(record("forecast-news", {"title": None, "text": "x"})) == ""
    assert chunk_record(record("forecast-news", {"title": None, "text": "Body."}))[0].text == "Body."
    label = chunk_title(record("fixture-wiki-revisions", {"page_id": 7, "revision_id": 9, "wikitext": "x"}))
    assert label == "Wiki page 7, revision 9"


def test_tables_in_the_projection_text_keep_their_rows_whole() -> None:
    rows = "".join(f"<tr><td>Segment {i}</td><td>$</td><td>{i * 1000:,}</td><td>{i * 7}%</td></tr>"
                   for i in range(400))
    html = f"<p>Revenue by segment follows.</p><table>{rows}</table><p>The table ends. Then prose.</p>"
    filing = record("fixture-amended-filing", {"primary_html": html, "form": "10-K", "cik": 1})
    projection = project(filing)
    assert projection.table_spans                                   # the rows are "| cell | cell" lines
    chunks = chunk_record(filing)
    assert len(chunks) > 1 and all(len(c.text.split("\n\n", 1)[1]) <= MAX_CHARS for c in chunks)
    table_rows = [line for line in projection.text.split("\n") if line.startswith("| ")]
    assert len(table_rows) == 400
    for row in table_rows:                                          # every row sits whole in one chunk
        assert sum(row in chunk.text for chunk in chunks) == 1
