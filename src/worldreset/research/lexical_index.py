"""Exact visible-set BM25 over month segments, without rescanning text.

There is one index per month segment. A segment's Records are ordered by
``(available_at, record_id)``: their local ordinals, which are also the rows of its Lance
dataset. So the Records visible at any As-of time form a prefix of every segment: all of an
earlier month, a prefix of the As-of month, nothing of a later one. An index depends on its
segment's Records alone, so it is built once per segment identity (Source, month, content
digest) and shared by every Source version that holds the segment.

For any eligible subset of the visible prefixes of several segments, N, total length and
per-term document frequency are counted from arrays and postings, never from Record
bodies. Scores use exactly the floating-point operations of the reference formula, so they
equal what a full scan over the same eligible set would compute, however that set is split
into segments (see tests/research/test_lexical_index.py).

``digests`` identify, per Record, everything a rendered view can show or depend on: the
Record's visible fields plus its business object, native order, vintage key, availability
evidence, observed time and public URL. A running hash over them, chained across a Source
version's segments in month order, identifies a Source's visible state for receipts.

``notes`` holds, for each amendment (a filing whose form ends in "/A" in a Source with
``versions="amend"``), the sentence of its own Explanatory Note that says what it changes.
The service shows a note only next to an amendment that is visible at the As-of time.

What crosses segments (which Record a later version supersedes, which Records are versions
of one business object) lives per Source version in ``version_groups.py``; ``base_index.py``
builds, stores and loads both.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import math
import re
import shutil
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np

from worldreset.core.models import Record, model_record_view
from worldreset.research.catalog import RECORD_ATTRIBUTES, fields_for
from worldreset.research.projection import (
    amendment_note,
    project,
    projection_identity,
    search_text,
    source_url,
)
from worldreset.storage.record_store import month_of

INDEX_VERSION = "lexical-v3"      # v3: one index per month segment; v2: per-amendment notes
TOKENIZER = "unicode-word-casefold-v1"
VIEW_DIGEST = "record-view-v1"    # what a per-Record digest covers (see view_fields)
NEVER = np.iinfo(np.int64).max
K1, B = 1.2, 0.75

Identity = tuple[str, str, str]   # a segment's (source_id, month, content digest)


def tokens(text: str) -> list[str]:
    """Unicode word tokenizer, case-folded; punctuation separates native identifiers."""
    return re.findall(r"\w+", text.casefold())


def micros(instant: datetime) -> int:
    """UTC microseconds since the epoch (exact, unlike float timestamps)."""
    delta = instant.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def from_micros(value: int) -> datetime:
    return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=int(value))


def view_fields(record: Record) -> dict[str, Any]:
    """Everything of one Record that a rendered view shows or depends on.

    Its visible fields (``model_record_view``), plus the metadata behind labels and notes:
    the business object and native order (version relations, the latest-version filter),
    the vintage key (a filter), the availability evidence (time notes such as "end of
    2024-11-15 New York"), the observed time (a table's "visible" column) and the public URL.
    A correction to any of these changes the views that show the Record, so it must change
    their identity too. Only the Record's own fields: never anything of another Record.
    """
    evidence = record.availability
    return {**model_record_view(record), "logical_key": record.logical_key,
            "vintage_key": record.vintage_key, "native_order": record.native_order,
            "availability": [evidence.precision, evidence.basis, evidence.source_local_zone],
            "observed_at": record.observed_at, "url": source_url(record)}


def view_digest(record: Record) -> str:
    body = json.dumps(view_fields(record), sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def _running(value: str, digests: list[str], *, keep: bool = True) -> list[str]:
    """Running SHA-256 values over ``digests``, continuing from ``value``: every step, or
    with ``keep=False`` only the last (a one-item list, so a long month allocates nothing)."""
    chain = []
    for record_digest in digests:
        value = hashlib.sha256((value + record_digest).encode()).hexdigest()
        if keep:
            chain.append(value)
    return chain if keep else [value]


@dataclass(eq=False)
class SegmentIndex:
    """The base index of one month segment; every per-Record list is indexed by local ordinal."""

    source_id: str
    month: str                     # "YYYY-MM"
    digest: str                    # the segment's content digest (see RecordStore)
    record_ids: list[str]
    available: np.ndarray          # int64 µs, ascending
    lengths: np.ndarray            # int64 token count of search_text
    digests: list[str]             # view digest per ordinal (view_fields), for view identities
    logical_keys: list[str]
    columns: dict[str, list[Any]]  # filter field -> value per ordinal
    vocab: dict[str, int]
    offsets: np.ndarray            # int64, CSR row offsets per term id
    postings: np.ndarray           # int32 ordinals, ascending within each term
    freqs: np.ndarray              # int32 term frequency per posting
    notes: dict[str, str] = field(default_factory=dict)   # amendment record_id -> its note
    _by_id: dict[str, int] | None = field(default=None, init=False, repr=False)
    _chains: dict[str, list[str]] = field(default_factory=dict, init=False, repr=False)
    _ends: dict[str, str] = field(default_factory=dict, init=False, repr=False)

    @property
    def identity(self) -> Identity:
        return (self.source_id, self.month, self.digest)

    def visible_count(self, as_of_us: int) -> int:
        return int(np.searchsorted(self.available, as_of_us, side="right"))

    def ordinal(self, record_id: str) -> int | None:
        if self._by_id is None:
            self._by_id = {rid: i for i, rid in enumerate(self.record_ids)}
        return self._by_id.get(record_id)

    def running_digest(self, start: str, n_visible: int) -> str:
        """The running hash after this segment's first ``n_visible`` Records, continuing from
        ``start``, the value after every earlier segment of the Source version ("" for none).

        Chained over a Source version's segments in month order, this is one SHA-256 chain
        over the visible prefix in ordinal order: the value one unsegmented index gave. It
        changes when a visible Record is added (a backfill) or changed, never when Records
        later than the As-of time are added. An earlier month needs only its final value; the
        As-of month keeps every step, so later As-of times in the same month reuse them.
        """
        if n_visible == 0:
            return start
        if n_visible < len(self.digests):
            if start not in self._chains:
                self._chains[start] = _running(start, self.digests)
            return self._chains[start][n_visible - 1]
        if start not in self._ends:
            self._ends[start] = (self._chains.get(start) or _running(start, self.digests, keep=False))[-1]
        return self._ends[start]

    def term_postings(self, term: str, n_visible: int) -> tuple[np.ndarray, np.ndarray]:
        """Postings of one term restricted to the visible prefix."""
        tid = self.vocab.get(term)
        if tid is None:
            return np.empty(0, np.int32), np.empty(0, np.int32)
        lo, hi = int(self.offsets[tid]), int(self.offsets[tid + 1])
        ords = self.postings[lo:hi]
        stop = int(np.searchsorted(ords, n_visible, side="left"))
        return ords[:stop], self.freqs[lo:lo + stop]


def build(identity: Identity, records: list[Record]) -> SegmentIndex:
    """Index every Record of one month segment (``RecordStore.segment_records``).

    Records are put in local ordinal order, ``(available_at, record_id)``, the order of the
    segment's rows, so ordinal ``i`` here is row ``i`` of its Lance dataset.
    """
    source_id, month, digest = identity
    ordered = sorted(records, key=lambda record: (record.available_at, record.record_id))
    if any(month_of(record.available_at) != month for record in ordered):
        raise ValueError(f"a segment index holds the Records of one month; some are not in {month}")
    keys = list(fields_for(source_id)) if source_id in _known_sources() else []
    amends = _known_sources().get(source_id, {}).get("versions") == "amend"
    vocab: dict[str, int] = {}
    term_chunks, tf_chunks, ord_chunks, lengths = [], [], [], []
    columns: dict[str, list[Any]] = {key: [] for key in keys}
    notes: dict[str, str] = {}
    for ordinal, record in enumerate(ordered):
        projection = project(record)
        if amends and str(record.payload.get("form", "")).endswith("/A"):
            note = amendment_note(projection)
            if note:
                notes[record.record_id] = note
        words = tokens(search_text(record, projection))
        lengths.append(len(words))
        counts = Counter(words)
        term_ids = np.fromiter((vocab.setdefault(term, len(vocab)) for term in counts), np.int64, len(counts))
        term_chunks.append(term_ids)
        tf_chunks.append(np.fromiter(counts.values(), np.int32, len(counts)))
        ord_chunks.append(np.full(len(counts), ordinal, np.int32))
        for key in keys:
            columns[key].append(getattr(record, key) if key in RECORD_ATTRIBUTES else record.payload.get(key))
    term_ids = np.concatenate(term_chunks) if term_chunks else np.empty(0, np.int64)
    tfs = np.concatenate(tf_chunks) if tf_chunks else np.empty(0, np.int32)
    ords = np.concatenate(ord_chunks) if ord_chunks else np.empty(0, np.int32)
    order = np.argsort(term_ids, kind="stable")    # stable: ordinals stay ascending per term
    counts_per_term = np.bincount(term_ids, minlength=len(vocab)) if len(vocab) else np.empty(0, np.int64)
    offsets = np.concatenate([[0], np.cumsum(counts_per_term)]).astype(np.int64)
    return SegmentIndex(
        source_id=source_id, month=month, digest=digest,
        record_ids=[record.record_id for record in ordered],
        available=np.array([micros(record.available_at) for record in ordered], np.int64),
        lengths=np.array(lengths, np.int64),
        digests=[view_digest(record) for record in ordered],
        logical_keys=[record.logical_key for record in ordered],
        columns=columns, vocab=vocab, offsets=offsets,
        postings=ords[order].astype(np.int32), freqs=tfs[order].astype(np.int32), notes=notes,
    )


def fingerprint(source_id: str) -> str:
    """Everything that shapes an index besides the Records: a persisted index with a
    different fingerprint is stale and must be rebuilt, never silently reused. The Source's
    projection identity covers its payload shape and title, so a change to one
    Source's makes only that Source's indexes stale."""
    fields = sorted(fields_for(source_id)) if source_id in _known_sources() else []
    body = json.dumps({"index": INDEX_VERSION, "tokenizer": TOKENIZER,
                       "projection": projection_identity(source_id),
                       "digest": VIEW_DIGEST, "fields": fields}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def _known_sources() -> dict[str, dict[str, Any]]:
    from worldreset.research.catalog import SOURCES
    return SOURCES


# --- Exact BM25 over eligible subsets of several segments ----------------------------------

@dataclass
class Hits:
    index: SegmentIndex
    eligible: np.ndarray           # sorted ordinals
    n_visible: int
    terms: dict[str, tuple[np.ndarray, np.ndarray]]


def collect(index: SegmentIndex, eligible: np.ndarray, n_visible: int, terms: list[str]) -> Hits:
    """Restrict each query term's postings to the eligible ordinals of one index."""
    mask = np.zeros(n_visible, bool)
    mask[eligible] = True
    restricted = {}
    for term in terms:
        ords, tfs = index.term_postings(term, n_visible)
        keep = mask[ords] if len(ords) else np.empty(0, bool)
        restricted[term] = (ords[keep], tfs[keep])
    return Hits(index, eligible, n_visible, restricted)


def rank(hits: list[Hits], terms: list[str], depth: int | None = None) -> list[tuple[str, float, Hits, int]]:
    """Exact BM25 with statistics from the union of every eligible set.

    The statistics are integer sums and each score is computed per document with the same
    operations in the same term order, so splitting the eligible set into segments changes
    no bit. Returns ``(record_id, score, hits, ordinal)`` for positive scores, ordered by
    descending score then ``record_id``: every match, or with ``depth`` the first ``depth``
    of that order and nothing else.
    """
    return search(hits, terms, depth)[0]


@dataclass(eq=False)
class FullOrder:
    """Where any Record stands in one search's full BM25 order (descending score, then Record
    id), found without sorting every match. Reciprocal rank fusion needs it for a Record that
    another Retriever returned but that ranks below BM25's depth (``fusion.fuse``).

    ``scores`` holds, per entry of ``hits``, a score per visible ordinal (0 for no match);
    ``matched`` the score of every match, with ``owners`` (its entry of ``hits``) and
    ``ordinals`` alongside.
    """

    hits: list[Hits]
    scores: list[np.ndarray]
    matched: np.ndarray
    owners: np.ndarray
    ordinals: np.ndarray
    _ascending: np.ndarray | None = field(default=None, init=False, repr=False)
    _ties: dict[float, list[str]] = field(default_factory=dict, init=False, repr=False)

    def places(self, keys: list[tuple[int, int]]) -> list[int]:
        """The 1-based place of each ``(entry of hits, ordinal)`` in the full order; 0 for a
        Record that does not match. Records scoring higher come first, then those with the
        same score and a smaller Record id."""
        if not keys:
            return []
        if self._ascending is None:
            self._ascending = np.sort(self.matched)
        values = np.array([self.scores[position][ordinal] for position, ordinal in keys], np.float64)
        low = np.searchsorted(self._ascending, values, side="left")
        high = np.searchsorted(self._ascending, values, side="right")
        places = len(self._ascending) - high + 1
        tied = (values > 0) & (high - low > 1)
        if tied.any():
            groups = self._tied(np.unique(values[tied]).tolist())
            for i in np.nonzero(tied)[0].tolist():
                position, ordinal = keys[i]
                places[i] += bisect.bisect_left(groups[float(values[i])], self.hits[position].index.record_ids[ordinal])
        places[values <= 0] = 0
        return places.tolist()

    def _tied(self, scores: list[float]) -> dict[float, list[str]]:
        """The sorted Record ids of every match with each of these scores, gathered in one pass."""
        missing = sorted(score for score in scores if score not in self._ties)
        if missing:
            wanted = np.array(missing, np.float64)          # np.isin, but faster for floats
            nearest = np.searchsorted(wanted, self.matched)
            nearest[nearest == len(wanted)] = 0
            members = np.nonzero(wanted[nearest] == self.matched)[0]
            for score, owner, ordinal in zip(self.matched[members].tolist(), self.owners[members].tolist(),
                                             self.ordinals[members].tolist(), strict=True):
                self._ties.setdefault(score, []).append(self.hits[owner].index.record_ids[ordinal])
            for score in missing:
                self._ties[score].sort()
        return self._ties


def search(hits: list[Hits], terms: list[str],
           depth: int | None = None) -> tuple[list[tuple[str, float, Hits, int]], list[np.ndarray], FullOrder]:
    """``rank``, for each entry of ``hits`` the sorted ordinals of every match (each eligible
    Record that holds a query word, so has a positive score), and the full order those matches
    form, for finding where any of them stands.

    Scores stay in numpy arrays; only the returned Records become Python objects. The cut is
    the first ``depth`` of the full order exactly: the Records scoring above the depth-th
    best score, then, of those tied with it, the ones with the smallest Record ids. Which
    Records tie depends on the eligible sets alone, so the cut is as future-invariant as the
    scores are.
    """
    if not hits:
        return [], [], FullOrder([], [], np.empty(0), np.empty(0, np.int64), np.empty(0, np.int64))
    n = sum(len(item.eligible) for item in hits)
    total = sum(int(item.index.lengths[item.eligible].sum()) for item in hits)
    average = total / n if n else 0
    frequencies = {term: sum(len(item.terms[term][0]) for item in hits) for term in terms}
    found_scores, found_ordinals, found_hits, every_score = [], [], [], []
    for position, item in enumerate(hits):
        scores = np.zeros(item.n_visible, np.float64)
        touched = np.zeros(item.n_visible, bool)
        for term in terms:                        # sorted terms: the reference's addition order
            ords, tfs = item.terms[term]
            if not len(ords):
                continue
            df = frequencies[term]
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            lengths = item.index.lengths[ords]
            scores[ords] += idf * tfs * 2.2 / (tfs + K1 * (0.25 + B * lengths / average))
            touched[ords] = True
        matched = np.nonzero(touched & (scores > 0))[0]
        every_score.append(scores)
        found_ordinals.append(matched)
        found_scores.append(scores[matched])
        found_hits.append(np.full(len(matched), position, np.int64))
    scores = np.concatenate(found_scores)
    ordinals = np.concatenate(found_ordinals)
    owners = np.concatenate(found_hits)          # which entry of ``hits`` each match belongs to

    def record_id(i: int) -> str:
        return hits[owners[i]].index.record_ids[ordinals[i]]

    keep = np.arange(len(scores))
    if depth == 0:
        keep = keep[:0]
    elif depth is not None and len(scores) > depth:
        edge = np.partition(scores, len(scores) - depth)[len(scores) - depth]   # the depth-th best score
        above = np.nonzero(scores > edge)[0]
        tied = np.nonzero(scores == edge)[0]
        # Ties are broken by Record id in the full order, so the cut keeps the smallest ids.
        tied = np.array(sorted(tied.tolist(), key=record_id)[:depth - len(above)], np.int64)
        keep = np.concatenate([above, tied])
    ranked = [(record_id(i), float(scores[i]), hits[owners[i]], int(ordinals[i])) for i in keep.tolist()]
    ranked.sort(key=lambda entry: (-entry[1], entry[0]))
    return ranked, found_ordinals, FullOrder(hits, every_score, scores, owners, ordinals)


# --- Persistence (written by publication scripts; the API only reads) ---------------------
#
# indexes/<INDEX_VERSION>/<source>/segments/<YYYY-MM>/<digest>/
#     meta.json    identity, fingerprint and counts: enough to tell whether the index is current
#     data.json    per ordinal: Record ids, view digests, logical keys, filter columns; notes; vocabulary
#     arrays.npz   available, lengths and the postings (CSR offsets, ordinals, term frequencies)

def segment_dir(root: Path, identity: Identity) -> Path:
    source_id, month, digest = identity
    return Path(root) / "indexes" / INDEX_VERSION / source_id / "segments" / month / digest


def is_current(root: Path, identity: Identity) -> bool:
    """Whether a complete index of this segment, with today's fingerprint, is stored."""
    path = segment_dir(root, identity) / "meta.json"
    if not path.exists():
        return False
    meta = json.loads(path.read_text(encoding="utf-8"))
    return ((meta.get("source_id"), meta.get("month"), meta.get("digest")) == tuple(identity)
            and meta.get("fingerprint") == fingerprint(identity[0]))


def save(index: SegmentIndex, root: Path) -> None:
    """Write the index beside its directory and rename it into place, so an index directory
    only ever holds a complete index. A stale one (another fingerprint) is replaced."""
    directory = segment_dir(root, index.identity)
    directory.parent.mkdir(parents=True, exist_ok=True)
    temporary = directory.with_name(f".{directory.name}.{uuid4().hex}.tmp")
    temporary.mkdir()
    np.savez(temporary / "arrays.npz", available=index.available, lengths=index.lengths,
             offsets=index.offsets, postings=index.postings, freqs=index.freqs)
    data = {"record_ids": index.record_ids, "digests": index.digests, "logical_keys": index.logical_keys,
            "columns": index.columns, "notes": index.notes, "vocab": sorted(index.vocab, key=index.vocab.get)}
    (temporary / "data.json").write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
    meta = {"index_version": INDEX_VERSION, "tokenizer": TOKENIZER, "fingerprint": fingerprint(index.source_id),
            "source_id": index.source_id, "month": index.month, "digest": index.digest,
            "records": len(index.record_ids), "terms": len(index.vocab), "postings": len(index.postings)}
    (temporary / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    if directory.exists():
        shutil.rmtree(directory)
    temporary.rename(directory)


def load(root: Path, identity: Identity) -> SegmentIndex | None:
    """The stored index of one segment, or None when it is missing or stale."""
    if not is_current(root, identity):
        return None                      # stale: built by another projection/tokenizer/catalog
    directory = segment_dir(root, identity)
    data = json.loads((directory / "data.json").read_text(encoding="utf-8"))
    arrays = np.load(directory / "arrays.npz")
    source_id, month, digest = identity
    return SegmentIndex(
        source_id=source_id, month=month, digest=digest, record_ids=data["record_ids"],
        available=arrays["available"], lengths=arrays["lengths"], digests=data["digests"],
        logical_keys=data["logical_keys"], columns=data["columns"],
        vocab={term: i for i, term in enumerate(data["vocab"])}, offsets=arrays["offsets"],
        postings=arrays["postings"], freqs=arrays["freqs"], notes=data["notes"],
    )
