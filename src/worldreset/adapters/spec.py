"""What one Source package declares: its Adapter, its catalog entry, its titles, its payload shape.

Every Source lives in its own package ``worldreset/adapters/<package>/``, where ``<package>``
is the Source id with "-" replaced by "_" (``forecast-news`` -> ``forecast_news``). The package's
``__init__.py`` defines ``SPEC = SourceSpec(...)`` and must stay light: it may import only the
standard library, ``worldreset.core`` and this module, because the HTTP service imports every
``SPEC`` at start-up. Parsers and their dependencies belong in the package's ``adapter.py``,
which is imported only when an Adapter actually runs.

A package's files:

- ``__init__.py``: ``SPEC`` (this class), the Source's ``title`` function and its payload shape.
- ``adapter.py``: the Adapter class named by ``SPEC.adapter``; ``Adapter(raw_root, selection)``
  turns retained Raw captures into an ``AdapterRun``.
- ``acquire.py``: ``acquire(raw_root, selection, *, contact_email=None) -> dict`` fetches the
  exact upstream files ``selection`` names, for any time range, and writes the ``selection.json``
  the Adapter reads; ``SAMPLE`` is the selection of the Source's small sample in ``samples/``.
  The same code captures the sample and, run with a selection for 2017-01..2026-08, the full
  backfill. Only a Source whose archive maintainer tooling captures has none (``forecast-news``).
- ``README.md``: the Source card (what it is, Available-at rule and evidence, license, gaps,
  and, for a Source with dense retrieval, a Retrieval section).

``SPEC.shape`` is the Source's payload shape (:class:`PayloadShape`): which shared
handler reads its payloads as text and which payload fields it reads (the body, the public URL,
the document's own title, a native table). The research projection reads payloads only through
it and never guesses from payload keys, so a body under a key the shape does not name is not
text at all; ``tests/adapters/test_registry.py`` projects each Source's sample Records to catch
that. Payload fields the shape does not read as text are shown as values.

``SPEC.retriever`` names the Retriever that ranks the Source's Records in ``search`` (see
``worldreset/research/retrieval/``). Most Sources keep the default, exact BM25; a Source with
long free text can name a Hybrid that adds dense vectors.

The catalog entry is what the research Tools tell agents about the Source. Nothing in it is
inferred from Records; counts and visible date ranges are added at request time from the
Records visible at the As-of time only. Its keys:

- ``name``, ``topics``, ``purpose``: how the ``sources`` Tool describes the Source.
- ``vertical``: the kind of evidence its Records are, one of ``VERTICALS`` (news, reference,
  discussion, documents, statistics, records, markets, forecasts). The full WorldReset service's
  plain search answers with one block per vertical and a Source joins its vertical's block;
  this repository checks the declaration, so every Source arrives there with one.
- ``vertical_of`` (optional): ``{payload_kind: vertical}`` for a Source whose Records are of more
  than one kind of evidence (statements in ``documents``, their rate decisions in
  ``statistics``; an outlook's history in ``statistics``, its projections in ``forecasts``);
  kinds it does not name are in ``vertical``. On a documents-form Source it may name only
  ``table_kinds``: a text search separates a Source's documents from its table rows, never one
  document kind from another.
- ``naming`` (optional; a table-form Source, or the table rows of one with ``table_kinds``): how
  one group of its rows is picked and named, so that a plain search can show it as a card and
  ``read("table:<source>/<key>")`` opens it. ``key`` lists the filter fields (text or whole
  numbers, or ``payload_kind``) whose values pick one measure (statistics), one event subject
  (records) or one question (forecasts); ``label`` names it, a ``str.format`` template over the
  row's payload fields and ``payload_kind``. On a documents-form Source, or one split by
  ``vertical_of``, the key starts with ``payload_kind``, so each group is in one vertical.
  A search finds a group by the words of its label, so the label holds the words a person would
  type (a currency or series name, not only a code), and every row carries the fields the key
  and the label read (``tests/adapters/test_registry.py`` checks the sample rows). One example
  per vertical::

      "naming": {"key": ["series_id"], "label": "{series_title}"}          # statistics: BLS CPI
      "naming": {"key": ["team"], "label": "{team} results"}               # records: match results
      "naming": {"key": ["question_id"], "label": "{question}"}            # forecasts: a market
      "naming": {"key": ["payload_kind"], "label": "Fed funds target"}     # statistics rows of FOMC

- ``fields``: filter names, built with :func:`field`. Each names a real payload key with a
  ``type`` (string, integer, boolean, datetime) and an optional input ``format`` used to
  normalise natural spellings ("2024Q3" -> "2024:Q3"). ``match="contains"`` makes a text
  filter match any part of the stored value, ignoring case ("tesla" finds "Tesla, Inc.").
  The Adapter stores each value as that type (an int, never "101"; a bool; a time; a str in a
  form its ``format`` reads, e.g. "2024:Q3"): search compares integers and booleans as stored,
  so a value of another type matches no filter. ``tests/adapters/test_registry.py`` and
  publication check it (``research.service.stored_value_fits``).
- ``time_semantics``: one sentence on when a Record becomes visible.
- ``versions``: ``"replace"`` when a newer native version supersedes an older one (search
  defaults to the latest visible version), ``"amend"`` when a new version supplements the
  original (both are shown, labelled), or ``None``. Only a ``replace`` Source may emit
  tombstones, the versions that delete a row (``snapshot_rows.py``).
- ``version_fields``: the filters that name a version within one business object (a vintage,
  a survey, a revision). Filtering on one shows the versions it names instead of only the latest.
- ``form``: ``"documents"`` (result list with snippets) or ``"table"`` (compact rows). Table
  Sources are only searched when named, so numeric rows never crowd text search.
- ``table`` (table form, or a documents-form Source with ``table_kinds``): ``columns`` as
  ``(label, payload key)`` pairs listing every value a row's question needs, ``constants`` shown
  once, sort ``order``, and an optional ``combine`` saying how a complete table folds into one
  extra line (first, last, max, min, sum per key).
- ``table_kinds`` (documents form only): the payload kinds that are table rows in a Source that
  publishes documents and the numbers in them together (a statement and its rate decision, a
  release and its series values). Default search shows the documents only; a search naming the
  Source with the filter ``payload_kind`` set to a table kind shows those rows as its table.
- ``table_link`` (with ``table_kinds``): the filter field a document and its rows share (a
  meeting date, a release id). Each document's result and read then say how many rows it has
  visible and give the exact search that lists them.
- ``cover_page``: ``True`` when documents should open, without an anchor, at their first section
  rather than at a cover page.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from worldreset.core.models import Record

FIELD_TYPES = frozenset({"string", "integer", "boolean", "datetime"})
FIELD_FORMATS = frozenset({"quarter", "month", "date", "upper", "lower"})
REQUIRED_KEYS = ("name", "topics", "purpose", "fields", "time_semantics", "versions", "form",
                 "vertical")
# The sections every Source card (the package's README.md) has, in this order.
CARD_SECTIONS = ("Records", "Available-at", "Selection and Raw captures", "License and use",
                 "Gaps and limits")
# Sections a card adds when they apply, each placed right before the section named here.
# "Retrieval": how a Source served by more than exact BM25 is chunked, embedded and evaluated.
OPTIONAL_CARD_SECTIONS = {"Retrieval": "License and use"}
OPTIONAL_KEYS = frozenset({"version_fields", "table", "table_kinds", "table_link", "cover_page",
                           "vertical_of", "naming"})
# The kinds of evidence a search answers with, in the order a plain search shows their blocks
# (design v2, section 4). The full service's search groups by them; here they are declared only.
VERTICALS = ("news", "reference", "discussion", "documents", "statistics", "records", "markets",
             "forecasts")
# The shared handlers a payload shape names; research/projection.py implements each of them.
SHAPE_HANDLERS = {
    "html": "an HTML document; a table row becomes one '| cell | cell' line, headings sections",
    "wikitext": "MediaWiki markup; link and emphasis markup removed, template text kept",
    "text": "plain text",
    "section": 'one headed section {"heading": ..., "text": ...}: the heading line, then the text',
    "values": "no body: every payload field is a value (the table-form Sources)",
}
_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def field(kind: str, meaning: str, unit: str | None = None,
          fmt: str | None = None, match: str | None = None) -> dict[str, Any]:
    """One filterable payload key of a Source, as the research Tools describe it."""
    return {"type": kind, "meaning": meaning, **({"unit": unit} if unit else {}),
            **({"format": fmt} if fmt else {}), **({"match": match} if match else {})}


@dataclass(frozen=True)
class PayloadShape:
    """How one Source's Record payloads read as text: a shared handler and the fields it reads.

    ``body_field`` holds what ``handler`` reads as text; a Record without it projects to no text
    (an image, a link Record), as a sparse Record does. ``url_fields`` say where the Record's
    public URL is, first non-empty wins: a payload field, or ``"provenance.<key>"``.
    ``title_field`` names the document's own title (a headline): dense chunks lead with it, and
    without it with the Source's label. Every other payload field is shown as a value, never as
    text.

    ``table_field`` holds one native table, a dict the shared code reads by these keys: ``id``
    (required), ``title`` (defaults to the id) and ``cells``, a list of dicts. A search card shows
    a table's first eight cells as ``"<measure> <value> <unit>"`` (each cell's ``measure``,
    ``value`` and ``unit``, an absent one left out). The table's other keys and each cell's other
    keys are shown with the values in ``read``.

    ``images`` says some Records are ``payload_kind="image"``, with ``payload["attachment"]``
    holding ``sha256`` (64 lower-case hex digits: the bytes are stored at
    ``attachments/<sha256>.png``), ``bytes`` (their length, checked when served),
    ``media_type`` (``"image/png"``, the only type served) and ``raw_locator`` (the Raw capture
    publication copies the bytes from). Any other key, such as ``width``, is a value.
    """

    handler: str                         # a key of SHAPE_HANDLERS
    body_field: str | None = None        # None only for the "values" handler
    url_fields: tuple[str, ...] = ()
    title_field: str | None = None
    table_field: str | None = None
    images: bool = False


@dataclass(frozen=True)
class SourceSpec:
    """The declarations one Source package contributes to the registry."""

    source_id: str
    adapter: str                                # class name inside the package's adapter.py
    catalog: Mapping[str, Any]
    title: Callable[[Record], str | None]       # a short label; None falls back to a generic one
    shape: PayloadShape                         # how its payloads read as text
    retriever: str = "exact-bm25"               # a name in worldreset.research.retrieval.RETRIEVERS

    def __post_init__(self) -> None:
        problems = catalog_problems(self.catalog) + shape_problems(self.shape, self.catalog)
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", self.retriever):
            problems.append(f"retriever {self.retriever!r} must be a Retriever name such as 'exact-bm25'")
        if not self.source_id or self.source_id != self.source_id.lower():
            problems.insert(0, "source_id must be a nonempty lower-case id such as 'forecast-news'")
        if not self.adapter.isidentifier():
            problems.insert(0, "adapter must name a class in the package's adapter.py")
        if problems:
            raise ValueError(f"invalid SourceSpec for {self.source_id!r}: " + "; ".join(problems))


def catalog_problems(catalog: Mapping[str, Any]) -> list[str]:
    """Everything wrong with a catalog entry, so a new Source fails with one clear message."""
    problems = [f"missing key {key!r}" for key in REQUIRED_KEYS if key not in catalog]
    unknown = set(catalog) - set(REQUIRED_KEYS) - OPTIONAL_KEYS
    problems += [f"unknown key {key!r}" for key in sorted(unknown)]
    for name, spec in dict(catalog.get("fields") or {}).items():
        if spec.get("type") not in FIELD_TYPES:
            problems.append(f"field {name!r} has type {spec.get('type')!r}")
        if spec.get("format") not in (None, *FIELD_FORMATS):
            problems.append(f"field {name!r} has format {spec.get('format')!r}")
        if spec.get("match") not in (None, "contains"):
            problems.append(f"field {name!r} has match {spec.get('match')!r}")
    if catalog.get("versions") not in (None, "replace", "amend"):
        problems.append("versions must be None, 'replace' or 'amend'")
    for name in catalog.get("version_fields") or ():
        if name not in (catalog.get("fields") or {}):
            problems.append(f"version field {name!r} is not one of the Source's fields")
    if catalog.get("form") not in ("documents", "table"):
        problems.append("form must be 'documents' or 'table'")
    problems += _vertical_problems(catalog)
    kinds = catalog.get("table_kinds")
    if kinds is not None and (catalog.get("form") != "documents" or not isinstance(kinds, (list, tuple))
                              or not kinds or not all(isinstance(kind, str) and kind for kind in kinds)):
        problems.append("table_kinds is a non-empty list of payload kinds, on a documents-form Source only")
    link = catalog.get("table_link")
    if kinds and link not in (catalog.get("fields") or {}):
        problems.append("table_link must name the filter field a document and its table rows share")
    if link is not None and not kinds:
        problems.append("only a Source with table_kinds declares table_link")
    if catalog.get("form") == "table" or kinds:
        table = catalog.get("table") or {}
        problems += [f"table needs {key!r}" for key in ("columns", "constants", "order")
                     if key not in table]
    elif "table" in catalog:
        problems.append("only a table-form Source, or one with table_kinds, declares 'table'")
    return problems


def _vertical_problems(catalog: Mapping[str, Any]) -> list[str]:
    """A vertical outside VERTICALS, a malformed ``vertical_of`` or ``naming``."""
    problems = []
    named = ", ".join(VERTICALS)
    if catalog.get("vertical") not in VERTICALS:
        problems.append(f"vertical {catalog.get('vertical')!r} is not one of: {named}")
    split = catalog.get("vertical_of")
    if split is not None:
        if not isinstance(split, Mapping) or not split or not all(
                isinstance(kind, str) and kind and vertical in VERTICALS
                for kind, vertical in split.items()):
            problems.append(f"vertical_of maps payload kinds to verticals ({named}), "
                            "e.g. {\"rate_decision\": \"statistics\"}")
        elif catalog.get("form") == "documents" and (
                set(split) - set(catalog.get("table_kinds") or ())):
            problems.append("on a documents-form Source vertical_of names only table_kinds")
    if "naming" in catalog:
        problems += _naming_problems(catalog)
    return problems


def _naming_problems(catalog: Mapping[str, Any]) -> list[str]:
    """A ``naming`` that cannot pick and name a group of table rows."""
    naming, form = catalog["naming"], catalog.get("form")
    example = 'e.g. {"key": ["tenor"], "label": "US Treasury {tenor} yield"}'
    if not isinstance(naming, Mapping) or set(naming) != {"key", "label"}:
        return [f"naming is a mapping of key and label, {example}"]
    if not (form == "table" or (form == "documents" and catalog.get("table_kinds"))):
        return ["only a table-form Source, or one with table_kinds, declares naming"]
    fields = dict(catalog.get("fields") or {})
    key, problems = naming["key"], []
    # A ref's group key is the values as text, and a read filters on them: plain values only.
    if not (isinstance(key, list) and key and len(set(key)) == len(key) and all(
            name == "payload_kind" or (name in fields and fields[name]["type"] in (
                "string", "integer")) for name in key)):
        problems.append("naming key lists distinct text or whole-number filter fields (or "
                        f"payload_kind), {example}")
    elif (form == "documents" or catalog.get("vertical_of")) and key[0] != "payload_kind":
        # Each group is then of one kind, so of one vertical (vertical_of).
        problems.append("on a documents-form Source, or one split by vertical_of, the naming key "
                        "starts with payload_kind")
    if not (isinstance(naming["label"], str) and naming["label"].strip()):
        problems.append(f"naming label is a str.format template over the row's fields, {example}")
    return problems


def shape_problems(shape: Any, catalog: Mapping[str, Any]) -> list[str]:
    """Everything wrong with a payload shape, given the catalog entry it goes with."""
    if not isinstance(shape, PayloadShape):
        return ["shape must be a PayloadShape(...) saying how the payloads read as text"]
    problems = []
    if shape.handler not in SHAPE_HANDLERS:
        known = ", ".join(SHAPE_HANDLERS)
        problems.append(f"shape handler {shape.handler!r} is not one of: {known}")
    if shape.handler == "values":
        if shape.body_field is not None:
            problems.append("a 'values' shape reads no body_field")
    elif not _is_field(shape.body_field):
        problems.append(f"shape handler {shape.handler!r} needs the payload body_field it reads")
    urls = list(shape.url_fields) if isinstance(shape.url_fields, (tuple, list)) else []
    if not urls or not all(isinstance(name, str) and _is_field(name.removeprefix("provenance."))
                           for name in urls):
        problems.append("shape url_fields must name where the public URL is, e.g. ('url',) or "
                        "('provenance.url',)")
    for name in ("title_field", "table_field"):
        value = getattr(shape, name)
        if value is not None and not _is_field(value):
            problems.append(f"shape {name} {value!r} must be a payload field name or None")
    if not isinstance(shape.images, bool):
        problems.append("shape images must be True or False")
    if (catalog.get("form") == "table") != (shape.handler == "values"):
        problems.append("a table-form Source has the 'values' shape, and only a table-form Source")
    return problems


def _is_field(name: Any) -> bool:
    return isinstance(name, str) and bool(_FIELD.fullmatch(name))
