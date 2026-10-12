"""Agent research service: ``sources``, ``search`` and ``read`` over the time-gated store.

A request resolves the Published head once (or restores a cursor's pinned
Environment). Each Source version is seen through its visible prefix at the request's
As-of time: the base index of every month segment holding a visible Record, and nothing
later (``research/base_index.py``). Eligibility, version labels, empty-result hints and
tables are computed from those Records only; each Source's Retriever then ranks inside its
eligible sets (``research/retrieval/``), returning at most its depth, and a listing (no
query) is merged in time order only as far as its page (``research/listing_order.py``). A
page's Records are read from their own segments by local ordinal. Each response has
structured fields, the rendered ``view`` the model reads, and a trusted ``receipt``; the MCP
layer forwards only the view and puts the receipt in ``_meta``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from secrets import token_urlsafe
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

from worldreset.core.models import TOMBSTONE, Record
from worldreset.research import lexical_index as lx
from worldreset.research import listing_order, render
from worldreset.research.base_index import BaseIndexes, Part, VisiblePrefix
from worldreset.research.catalog import COMMON_FIELDS, SOURCES, fields_for
from worldreset.research.embedding import EmbeddingUnavailable
from worldreset.research.models import ReadRequest, SearchRequest, SourcesRequest
from worldreset.research.projection import (
    HEADER_ROWS,
    best_hit,
    line_at,
    metadata_matches,
    native_table,
    project,
    section_lines,
    section_start,
    snippet,
    source_url,
    structured_data,
    table_span,
    title,
    wrap_lines,
)
from worldreset.research.retrieval import (
    Candidate,
    Retrieval,
    RetrievalSettings,
    RetrieverFactory,
    Scope,
)
from worldreset.storage.record_store import EnvironmentManifest, RecordStore, month_of

POLICY = "available-at-v0"
IMPLEMENTATION = "agent-research-v5"   # v5: bounded ranking depth, listings paged, view identity
READ_CHARS = 6000         # an anchored or short read
PREVIEW_CHARS = 2500      # an unanchored long document: the start plus its section map
LONG_DOCUMENT = 20_000
CONTEXT_LINES = 5         # a match opens up to this many lines earlier, within its section ...
TABLE_CONTEXT = 40        # ... or at the first row of its table, up to this many lines earlier
TABLE_CAPTION = 3         # short lines above a table shown with it (its title and unit)
CAPTION_CHARS = 80
DOC_LIMIT, DOC_MAX = 10, 50
ROW_LIMIT, ROW_MAX = 100, 200
HINT_VALUES = 8
RANKINGS_KEPT = 64        # recent searches whose ranking their cursor pages reuse
TABLE_SOURCES = frozenset(source for source, spec in SOURCES.items() if spec["form"] == "table")
# Per documents-form Source that also publishes table rows: the payload kinds of those rows.
TABLE_KINDS = {source: frozenset(spec["table_kinds"]) for source, spec in SOURCES.items()
               if spec.get("table_kinds")}
# "<id>", "<id>#L<n>" (a line to show in context) or "<id>#L<a>-L<b>" (exactly those lines).
_REF = re.compile(r"^(?P<id>.+?)(?:#L?(?P<line>\d+)(?:-L?(?P<last>\d+))?)?$")


class ResearchError(Exception):
    """A request the agent can fix; ``retry`` is a concrete call to try next."""

    def __init__(self, code: str, message: str, *, status: int = 400,
                 retry: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code, self.status, self.retry = code, status, retry
        self.detail = {"code": code, "message": message, **({"retry": retry} if retry else {})}

    def body(self) -> dict[str, Any]:
        return {"error": self.detail, "view": render.error_view(self.code, str(self), self.retry)}


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str,
                                     separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class Cursor:
    request: dict[str, Any]     # the original arguments as supplied
    args: dict[str, Any]        # their normalised form
    as_of: datetime
    environment: str
    offset: int


@dataclass(frozen=True)
class Ranking:
    """What the Retrievers returned for one search: its Candidates best first (at most the
    Retrievers' depths), how many Records they matched, which ones per segment (``stored``, see
    ``compact``), the name of what ranked them and its coverage statement."""

    candidates: tuple[Candidate, ...]
    total: int
    stored: dict[tuple[str, str, str], tuple[np.ndarray, int]]
    retriever: str
    coverage: dict[str, Any]
    beyond: tuple[Candidate, ...] = ()       # returned by a fusion's parts, not kept (Ranked.beyond)

    @staticmethod
    def compact(scopes: list[Scope], matched: list[np.ndarray]) -> dict[tuple[str, str, str], tuple[np.ndarray, int]]:
        """Each segment's matched ordinals in the smaller of two forms: the ordinals (int32), or
        a bit per visible Record. A broad query over a million Records then keeps 125 KB."""
        stored = {}
        for scope, ordinals in zip(scopes, matched, strict=True):
            if 4 * len(ordinals) <= scope.n_visible // 8:
                stored[scope.index.identity] = (ordinals.astype(np.int32), -1)
            else:
                bits = np.zeros(scope.n_visible, bool)
                bits[ordinals] = True
                stored[scope.index.identity] = (np.packbits(bits), scope.n_visible)
        return stored

    def matched(self, identity: tuple[str, str, str]) -> np.ndarray:
        """The sorted local ordinals matched in one segment."""
        values, bits = self.stored.get(identity, (np.empty(0, np.int32), -1))
        if bits < 0:
            return values.astype(np.int64)
        return np.nonzero(np.unpackbits(values, count=bits))[0]


# --- Input normalisation ------------------------------------------------------------------

_QUARTER = re.compile(r"^(\d{4})\s*[:\-/ ]?\s*q\s*([1-4])$", re.IGNORECASE)
_QUARTER_FIRST = re.compile(r"^q\s*([1-4])\s*[:\-/ ]?\s*(\d{4})$", re.IGNORECASE)
_MONTH = re.compile(r"^(\d{4})\s*[-/.]?\s*(\d{1,2})$")
# A day: the same separator twice ("2025-01-01", "2025/1/1") or exactly eight digits.
# "2025-11" (a month) is not a day and stays an error where a time is needed.
_DATE = re.compile(r"^(\d{4})(?:([-/.])(\d{1,2})\2(\d{1,2})|(\d{2})(\d{2}))$")


def _format(value: Any, fmt: str | None) -> str:
    """Normalise a natural spelling to the stored form; unknown shapes pass through."""
    text = " ".join(str(value).split())
    if fmt == "quarter":
        if match := _QUARTER.match(text):
            return f"{match[1]}:Q{match[2]}"
        if match := _QUARTER_FIRST.match(text):
            return f"{match[2]}:Q{match[1]}"
    elif fmt == "month":
        if (match := _MONTH.match(text)) and 1 <= int(match[2]) <= 12:
            return f"{match[1]}-{int(match[2]):02d}"
    elif fmt == "date":
        if match := _DATE.match(text):
            month, day = (match[3], match[4]) if match[2] else (match[5], match[6])
            return f"{match[1]}-{int(month):02d}-{int(day):02d}"
    elif fmt == "upper":
        return text.upper()
    elif fmt == "lower":
        return text.lower()
    return text


def instant(value: Any, name: str, *, upper: bool = False) -> datetime:
    """A date or ISO time; date-only and naive values are read as UTC.

    A date-only upper bound (``until``, a range ``to``) covers that whole day. Dates may be
    written 2025-01-01, 20250101 or 2025/1/1.
    """
    text = _format(str(value).strip(), "date")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as error:
        raise ResearchError("invalid_filter", f"{name} needs a date or ISO time, e.g. 2026-08-15 "
                                              "or 2026-08-15T12:00:00Z.") from error
    parsed = (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).astimezone(UTC)
    if upper and re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        parsed += timedelta(days=1, microseconds=-1)
    return parsed


def field_spec(source: str | None, key: str) -> dict[str, Any]:
    """A filter's catalog entry. Without a Source only the common Record fields exist.

    Types always come from the catalog, never from what is published, so an unpublished
    Source and one with nothing visible yet render the same filter identically.
    """
    return fields_for(source)[key] if source else COMMON_FIELDS[key]


def _coerce(source: str | None, key: str, value: Any, *, upper: bool = False) -> Any:
    spec = field_spec(source, key)
    kind = spec["type"]
    if kind == "integer":
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str) and re.fullmatch(r"\s*-?\d+\s*", value):
            return int(value)
        raise ResearchError("invalid_filter", f"{key} needs a whole number, e.g. {key}=7.")
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in ("true", "yes", "1"):
            return True
        if text in ("false", "no", "0"):
            return False
        raise ResearchError("invalid_filter", f"{key} needs true or false.")
    if kind == "datetime":
        return lx.micros(instant(value, key, upper=upper))
    return _format(value, spec.get("format"))


# The form ``_format`` gives a recognised spelling of each of these formats, and so every
# filter input on such a field; upper and lower apply to inputs and stored values alike.
_FORMAT_FORMS = {"quarter": re.compile(r"\d{4}:Q[1-4]"), "month": re.compile(r"\d{4}-\d{2}"),
                 "date": re.compile(r"\d{4}-\d{2}-\d{2}")}


def stored_value_fits(spec: Mapping[str, Any], value: Any) -> bool:
    """Whether a filter field's stored payload value can match the filters on that field.

    A filter input is coerced to the field's declared type (``_coerce``), but the stored column
    keeps integers and booleans as they are and normalises text and times as inputs are
    (``ResearchService._column``). So an integer field must hold an int (not a bool, and not
    "101", which equals no number), a boolean field a bool, a time field a value ``instant``
    reads, and a text field a str that its ``format``, if any, normalises to the form inputs
    take ("2024:Q3", "2024-09", "2024-09-30"). None is no value: it never matches, and is allowed.
    """
    kind = spec["type"]
    if value is None:
        return True
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "datetime":
        try:
            instant(value, "value")
        except ResearchError:
            return False
        return True
    form = _FORMAT_FORMS.get(spec.get("format"))
    return isinstance(value, str) and (form is None or bool(form.fullmatch(_format(value, spec["format"]))))


def mistyped_filter_value(fields: Mapping[str, Mapping[str, Any]], records: Iterable[Record]) -> str | None:
    """The first stored filter value no filter on its field can match, said for the Source's
    author, or None. ``fields`` is a catalog's ``fields``; Records without a field pass.

    Nothing else catches such a value: the Adapter's own tests and the dry run pass, and once
    served ``{"cik": 101}``, ``"101"`` and every range on it find nothing, while the empty
    result lists 101 among the visible values. The Source package contract and publication
    both call this, so the mistake is caught before it is served.
    """
    for record in records:
        for key, spec in fields.items():
            value = record.payload.get(key)
            if not stored_value_fits(spec, value):
                declared = spec["type"] + (f" (format {spec['format']!r})" if spec.get("format") else "")
                return (f"filter field {key!r} is declared {declared}, but {record.record_id} stores "
                        f"{value!r} ({type(value).__name__}), which no filter on {key!r} can match")
    return None


def _single(source: str | None, key: str, value: Any) -> dict[str, Any]:
    """One filter value: equality; a date alone on a time field is that whole UTC day;
    on a text field matched by containment, a case-insensitive part of the value."""
    spec = field_spec(source, key)
    if spec.get("match") == "contains":
        needle = " ".join(str(value).split()).casefold()
        if not needle:
            raise ResearchError("invalid_filter", f'{key} needs some text to look for, e.g. {key}="tesla".')
        return {"contains": needle}
    day = _format(str(value).strip(), "date")
    if spec["type"] == "datetime" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return {"from": _coerce(source, key, day), "to": _coerce(source, key, day, upper=True),
                "day": day}
    return {"eq": _coerce(source, key, value)}


def _condition(source: str | None, key: str, value: Any) -> dict[str, Any]:
    """``7`` -> equality, ``[a, b]`` -> any of, ``{"from": a, "to": b}`` -> inclusive range.

    A date-only value on a time field means the whole UTC day ("2025-01-01" -> 00:00 to
    23:59:59.999999); a value for a containment field (``match="contains"``) matches any
    part of the stored text, ignoring case. A range whose start is after its end is an
    error, as for since/until, rather than a silent empty result.
    """
    if isinstance(value, dict):
        unknown = set(value) - {"from", "to"}
        if unknown or not value:
            raise ResearchError("invalid_filter", f"A range for {key} uses from and/or to, "
                                                  f'e.g. {{"from": "2024:Q1", "to": "2024:Q4"}}.')
        if field_spec(source, key).get("match") == "contains":
            raise ResearchError("invalid_filter", f"{key} matches part of a name, so it takes text "
                                                  f'or a list of texts, e.g. {{"{key}": "tesla"}}.')
        bounds = {bound: _coerce(source, key, item, upper=bound == "to") for bound, item in value.items()}
        try:
            backwards = "from" in bounds and "to" in bounds and bounds["from"] > bounds["to"]
        except TypeError:                      # mixed kinds of value: nothing to compare
            backwards = False
        if backwards:
            raise ResearchError("invalid_filter", f"The range for {key} runs backwards: from ({value['from']}) "
                                f"is after to ({value['to']}), so no record can match.")
        return bounds
    if isinstance(value, list):
        if not value:
            raise ResearchError("invalid_filter", f"{key} needs at least one value.")
        conditions = [_single(source, key, item) for item in value]
        if all(set(condition) == {"eq"} for condition in conditions):
            return {"in": [condition["eq"] for condition in conditions]}
        return {"any": conditions}
    return _single(source, key, value)


def _test(actual: Any, condition: dict[str, Any]) -> bool:
    if actual is None:
        return False
    if "any" in condition:
        return any(_test(actual, item) for item in condition["any"])
    if "contains" in condition:
        return condition["contains"] in str(actual).casefold()
    if "eq" in condition:
        return actual == condition["eq"]
    if "in" in condition:
        return actual in condition["in"]
    try:
        return (("from" not in condition or actual >= condition["from"])
                and ("to" not in condition or actual <= condition["to"]))
    except TypeError:
        return False


def _display(condition: dict[str, Any], kind: str | None = None) -> str:
    def show(value: Any) -> str:
        return lx.from_micros(value).isoformat() if kind == "datetime" else str(value)
    if "any" in condition:
        return " or ".join(_display(item, kind) for item in condition["any"])
    if "contains" in condition:
        return f'contains "{condition["contains"]}"'
    if "day" in condition:
        return f"{condition['day']} (whole day)"
    if "eq" in condition:
        return show(condition["eq"])
    if "in" in condition:
        return " or ".join(show(item) for item in condition["in"])
    return (f"{show(condition['from']) if 'from' in condition else '…'} to "
            f"{show(condition['to']) if 'to' in condition else '…'}")


class ResearchService:
    """``settings`` is the trusted retrieval configuration (``research/retrieval/settings.py``):
    which registered Retriever serves a Source instead of the one its SPEC names, the query
    Embedder and the Retrievers' knobs. When it is None the environment is read once, here,
    and never again: not at the first search either. ``registry`` (default
    ``RETRIEVERS``) is where Retriever names are looked up, so a test or an evaluation can serve
    an unregistered variant. No request can change either, and every search Receipt lists the
    overrides that applied to it."""

    def __init__(self, store: RecordStore, *, settings: RetrievalSettings | None = None,
                 registry: Mapping[str, RetrieverFactory] | None = None) -> None:
        self.store = store
        self.cursors: dict[str, Cursor] = {}
        self.indexes = BaseIndexes(store)
        self._columns: dict[tuple[tuple[str, str, str], str], list[Any]] = {}
        self._tombstones: dict[tuple[str, str, str], np.ndarray] = {}
        self.retrieval = Retrieval(store, RetrievalSettings.from_environment() if settings is None else settings,
                                   registry)
        self._rankings: OrderedDict[tuple[str, int, str], Ranking] = OrderedDict()
        self._lock = threading.Lock()

    # --- shared helpers -------------------------------------------------------------------

    def _visible(self, manifest: EnvironmentManifest, names: list[str],
                 as_of_us: int) -> dict[str, VisiblePrefix]:
        """The visible prefix of each named Source the Environment publishes."""
        return {name: self.indexes.visible(manifest.sources[name], as_of_us)
                for name in names if name in manifest.sources}

    def _column(self, index: lx.SegmentIndex, key: str) -> list[Any]:
        """A filter column normalised exactly like filter inputs."""
        cache_key = (index.identity, key)
        if cache_key not in self._columns:
            spec = fields_for(index.source_id)[key]
            values = []
            for raw in index.columns.get(key, [None] * len(index.record_ids)):
                if raw is None:
                    values.append(None)
                elif spec["type"] == "datetime":
                    values.append(lx.micros(instant(raw, key)))
                elif spec["type"] in ("integer", "boolean"):
                    values.append(raw)
                else:
                    values.append(_format(raw, spec.get("format")))
            self._columns[cache_key] = values
        return self._columns[cache_key]

    @staticmethod
    def _names_table_rows(source: str | None, filters: dict[str, Any]) -> bool:
        """Whether a search shows a documents-form Source's table rows: its ``payload_kind``
        filter names only table kinds. Naming table and document kinds together is refused."""
        kinds = TABLE_KINDS.get(source or "")
        if not kinds or "payload_kind" not in filters:
            return False
        condition = filters["payload_kind"]                  # {"eq": kind} or {"in": [kinds]}
        named = {condition["eq"]} if "eq" in condition else set(condition.get("in", ()))
        if not named:
            return False
        if named <= kinds:
            return True
        if named & kinds:
            raise ResearchError("invalid_filter", f"{source} shows either its documents or its table rows "
                                f"({', '.join(sorted(kinds))}) in one search; name the table kinds alone.")
        return False

    def _table_row(self, index: lx.SegmentIndex) -> np.ndarray:
        """Per local ordinal: whether the Record is a table row of a documents-form Source."""
        key = ("table-row", *index.identity)
        if key not in self._tombstones:
            kinds = TABLE_KINDS.get(index.source_id, frozenset())
            column = index.columns.get("payload_kind") or [None] * len(index.record_ids)
            self._tombstones[key] = np.fromiter((kind in kinds for kind in column), bool, len(index.record_ids))
        return self._tombstones[key]

    def _tombstone(self, index: lx.SegmentIndex) -> np.ndarray:
        """Per local ordinal: whether the Record is a tombstone (``core.models.TOMBSTONE``). A
        tombstone only hides the versions it supersedes; it is never a result or a count."""
        if index.identity not in self._tombstones:
            kinds = index.columns.get("payload_kind") or [None] * len(index.record_ids)
            self._tombstones[index.identity] = np.fromiter((kind == TOMBSTONE for kind in kinds), bool,
                                                           len(index.record_ids))
        return self._tombstones[index.identity]

    def _visible_tombstones(self, prefix: VisiblePrefix) -> int:
        return sum(int(self._tombstone(part.index)[:part.n_visible].sum()) for part in prefix.parts)

    def _reach(self, prefix: VisiblePrefix, source: str) -> dict[str, Any] | None:
        """How far a Source reaches at the As-of time: its visible Records (tombstones left out;
        documents and table rows apart for a Source with ``table_kinds``) and their time span."""
        if not prefix.count:
            return None          # an empty visible prefix looks exactly like an unpublished Source
        reach: dict[str, Any] = {"records": prefix.count - self._visible_tombstones(prefix),
                                 "first": lx.from_micros(prefix.first()).isoformat(),
                                 "last": lx.from_micros(prefix.last()).isoformat()}
        if source in TABLE_KINDS:
            rows = sum(int((self._table_row(part.index)[:part.n_visible]
                            & ~self._tombstone(part.index)[:part.n_visible]).sum()) for part in prefix.parts)
            reach |= {"documents": reach["records"] - rows, "table_rows": rows}
        return reach

    def _linked_rows(self, prefix: VisiblePrefix, record: Record) -> dict[str, Any] | None:
        """For a document of a Source with ``table_link``: how many of its table rows are
        visible (latest versions only, where versions replace) and the search that lists them."""
        source = record.source_id
        link = SOURCES.get(source, {}).get("table_link")
        if not link or record.payload_kind in TABLE_KINDS.get(source, ()) or record.payload.get(link) is None:
            return None
        value, count = record.payload[link], 0
        replace = SOURCES[source]["versions"] == "replace"
        for part in prefix.parts:
            index, n = part.index, part.n_visible
            column = index.columns.get(link) or [None] * len(index.record_ids)
            rows, gone = self._table_row(index), self._tombstone(index)
            superseded = prefix.superseded(part) if replace else None
            count += sum(1 for i in range(n) if rows[i] and not gone[i] and column[i] == value
                         and (superseded is None or superseded[i] > prefix.as_of_us))
        kinds = sorted(TABLE_KINDS[source])
        return {"rows": count, "search": {"source": source, "filters": {
            "payload_kind": kinds[0] if len(kinds) == 1 else kinds, link: value}}}

    @staticmethod
    def _latest(source: str, args: dict[str, Any]) -> bool:
        """Whether only the latest visible version of each business object is eligible.

        The default for ``replace`` Sources, unless ``versions="all"`` is given or a filter
        names a version itself (a vintage, survey, revision ...): asking for one shows it.
        """
        spec = SOURCES[source]
        if spec["versions"] != "replace" or args["versions"] == "all":
            return False
        named = any(key == "vintage_key" or key in spec.get("version_fields", ()) for key in args["filters"])
        return args["versions"] == "latest" or not named        # an explicit "latest" still holds

    def _eligible(self, prefix: VisiblePrefix, part: Part, source: str, args: dict[str, Any]) -> np.ndarray:
        """Local ordinals of one segment's visible prefix that pass every filter of a search."""
        index, n, as_of_us = part.index, part.n_visible, prefix.as_of_us
        mask = ~self._tombstone(index)[:n]
        if source in TABLE_KINDS and args.get("form") != "table":
            mask &= ~self._table_row(index)[:n]           # default and document searches: documents only
        if self._latest(source, args):
            # The latest version as of the search's end: its until, or else the As-of time. A
            # version after that end never hides an earlier one (asking for the board of an
            # earlier day shows that day's board).
            end = as_of_us if args["until"] is None else min(as_of_us, args["until"])
            mask &= prefix.superseded(part)[:n] > end          # used only as a filter, never returned
        if args["since"] is not None:
            mask &= index.available[:n] >= args["since"]
        if args["until"] is not None:
            mask &= index.available[:n] <= args["until"]
        for key, condition in args["filters"].items():
            column = self._column(index, key)
            mask &= np.fromiter((_test(column[i], condition) for i in range(n)), bool, n)
        return np.nonzero(mask)[0]

    def _relation(self, prefix: VisiblePrefix, part: Part, ordinal: int) -> str | None:
        """Version relation computed from visible versions of the same business object only.

        It reads the indexes alone, so a search can fold every ranked Record's relation into
        its view identity, not only the relations on the page shown. Versions may sit in other
        segments; each is read from its own segment's index.
        """
        policy = SOURCES.get(prefix.source_id, {}).get("versions")
        if policy is None:
            return None
        index, as_of_us = part.index, prefix.as_of_us
        record_id = index.record_ids[ordinal]
        visible = prefix.versions(part, ordinal)          # (part, ordinal) of each visible version
        if policy == "amend":
            # Each amendment carries the sentence of its own Explanatory Note that says what it
            # changes. It appears only next to an amendment that is itself visible.
            def noted(version: tuple[Part, int]) -> str:
                other = version[0].index.record_ids[version[1]]
                note = version[0].index.notes.get(other)
                return f"{other} — “{note}”" if note else other

            parts = []
            accession, original = index.columns["accession"][ordinal], index.columns["amendment_of"][ordinal]
            own = index.notes.get(record_id)
            if original:
                target = next((p.index.record_ids[o] for p, o in visible
                               if p.index.columns["accession"][o] == original), None)
                parts.append((f"amends {target}" if target else f"amends accession {original}")
                             + (f" — “{own}”" if own else ""))
            elif own:
                parts.append(f"amendment — “{own}”")
            later = [(p, o) for p, o in visible if accession and p.index.columns["amendment_of"][o] == accession]
            if later:
                parts.append("amended by " + ", ".join(noted(version) for version in later))
            return " · ".join(parts) or None
        rows = [(p, o) for p, o in visible if not self._tombstone(p.index)[o]]
        current = [(p, o) for p, o in visible if prefix.superseded(p)[o] > as_of_us]
        if current and all(self._tombstone(p.index)[o] for p, o in current):
            # The latest visible version is a deletion: the object is gone from the Source.
            p, o = current[0]
            return f"deleted from the source as of {lx.from_micros(int(p.index.available[o])).isoformat()}"
        if len(rows) <= 1:
            return None
        if len(current) > 1:
            return f"one of {len(rows)} visible versions, no single latest"
        if any(p.segment.month == part.segment.month and o == ordinal for p, o in current):
            return f"latest of {len(rows)} visible versions"
        return f"superseded by {current[0][0].index.record_ids[current[0][1]]}" if current else None

    def _rank(self, key: tuple[str, int, str], query: str, scopes: Callable[[], list[Scope]],
              sources: list[str], *, reuse: bool) -> Ranking:
        """The Retrievers' answer for one search, keyed by everything that shapes it (the
        Environment version, the As-of time and the arguments other than the order and page
        size). A cursor page (``reuse``) takes its search's answer while it is among the last
        RANKINGS_KEPT; a new search, or a cursor whose answer was dropped, ranks again, which
        gives the same answer because Retrievers are deterministic. ``scopes`` is called
        only when the Retrievers rank, so a reused page does not recompute eligibility."""
        if reuse:
            with self._lock:
                if (kept := self._rankings.get(key)) is not None:
                    self._rankings.move_to_end(key)
                    return kept
        built = scopes()
        found, retriever = self.retrieval.search(query, built, sources=sources)
        ranking = Ranking(tuple(found.candidates), sum(len(ordinals) for ordinals in found.matched),
                          Ranking.compact(built, found.matched), retriever,
                          self.retrieval.coverage(built, sources=sources), tuple(found.beyond))
        with self._lock:
            self._rankings[key] = ranking
            self._rankings.move_to_end(key)
            while len(self._rankings) > RANKINGS_KEPT:
                self._rankings.popitem(last=False)
        return ranking

    def _receipt(self, as_of: datetime, environment: str, view: Any, **extra: Any) -> dict[str, Any]:
        return {"effective_as_of": as_of.isoformat(), "environment_manifest_id": environment,
                "policy_version": POLICY, "implementation_id": IMPLEMENTATION,
                "visible_view_id": digest(view), **extra}

    # --- sources --------------------------------------------------------------------------

    def sources(self, request: SourcesRequest) -> dict[str, Any]:
        as_of = request.context.as_of
        as_of_us = lx.micros(as_of)
        environment = self.store.resolve().environment_version
        manifest = self.store.resolve(environment)
        terms = {term.rstrip("s") for term in lx.tokens(request.topic or "")}
        items = []
        for source_id in sorted(SOURCES):
            spec = SOURCES[source_id]
            haystack = lx.tokens(" ".join([source_id, spec["name"], spec["purpose"], *spec["topics"]]))
            if terms and not terms & {word.rstrip("s") for word in haystack}:
                continue
            visible = None
            ref = manifest.sources.get(source_id)
            if ref is not None:
                visible = self._reach(self.indexes.visible(ref, as_of_us), source_id)
            items.append({"source": source_id, "name": spec["name"], "purpose": spec["purpose"],
                          "filters": {name: _filter_label(item) for name, item in spec["fields"].items()},
                          "versions": spec["versions"], "form": spec["form"],
                          "table_kinds": sorted(TABLE_KINDS.get(source_id, ())), "visible": visible})
        response = {"as_of": as_of.isoformat(), "sources": items}
        response["view"] = render.sources_view(response)
        if not items:
            response["view"] += f"\nNo source matches topic {request.topic!r}; call sources() without a topic."
        response["receipt"] = self._receipt(as_of, environment, items)
        return response

    # --- search ---------------------------------------------------------------------------

    def _arguments(self, request: SearchRequest) -> tuple[dict[str, Any], str, int]:
        supplied = request.model_dump(exclude_none=True, exclude={"context", "cursor"})
        if request.cursor:
            state = self.cursors.get(request.cursor)
            if state is None:
                raise ResearchError("cursor_expired", "This cursor is no longer available; run the "
                                    "search again without a cursor.", status=410)
            if request.context.as_of != state.as_of or any(
                    state.request.get(key) != value for key, value in supplied.items()):
                raise ResearchError("cursor_query_mismatch", "A cursor already fixes the query, "
                                    "filters and page size; pass only the cursor.",
                                    retry={"tool": "search", "arguments": {"cursor": request.cursor}})
            try:
                self.store.resolve(state.environment)
            except (FileNotFoundError, KeyError, ValueError) as error:
                raise ResearchError("invalid_view", "The cursor's view is unavailable; run the search "
                                    "again without a cursor.", status=409) from error
            return state.args, state.environment, state.offset
        source = request.source.strip().lower() if request.source else None
        if source is not None and source not in SOURCES:
            raise ResearchError("unknown_source", f"Unknown source {request.source!r}. Sources: "
                                + ", ".join(sorted(SOURCES)) + ".",
                                retry={"tool": "sources", "arguments": {}})
        query = " ".join((request.query or "").split()) or None
        if query is not None and not lx.tokens(query):
            raise ResearchError("invalid_request", "The query needs at least one word or number.")
        filters = {}
        for key, value in (request.filters or {}).items():
            allowed = fields_for(source) if source else COMMON_FIELDS
            if key not in allowed:
                hint = (f"Filters for {source}: {', '.join(allowed)}." if source
                        else "Name a source to use its filters (see sources()).")
                raise ResearchError("invalid_filter", f"Unknown filter {key!r}. {hint}",
                                    retry=None if source else {"tool": "sources", "arguments": {}})
            filters[key] = _condition(source, key, value)
        table = source in TABLE_SOURCES or self._names_table_rows(source, filters)
        limit = min(request.limit or (ROW_LIMIT if table else DOC_LIMIT), ROW_MAX if table else DOC_MAX)
        args = {"query": query, "source": source, "filters": filters, "form": "table" if table else "documents",
                "since": lx.micros(instant(request.since, "since")) if request.since else None,
                "until": lx.micros(instant(request.until, "until", upper=True)) if request.until else None,
                "sort": request.sort, "versions": request.versions, "limit": limit}
        if args["since"] is not None and args["until"] is not None and args["since"] > args["until"]:
            raise ResearchError("invalid_request", f"since ({request.since}) is after until ({request.until}); "
                                "no record can be visible in that window.")
        return args, self.store.resolve().environment_version, 0

    def search(self, request: SearchRequest) -> dict[str, Any]:
        as_of = request.context.as_of
        as_of_us = lx.micros(as_of)
        args, environment, offset = self._arguments(request)
        manifest = self.store.resolve(environment)
        source = args["source"]
        names = [source] if source else sorted(name for name in SOURCES if name not in TABLE_SOURCES)
        prefixes = self._visible(manifest, names, as_of_us)
        part_of = {part.index.identity: part for prefix in prefixes.values() for part in prefix.parts}
        # One Scope per segment holding a visible Record; eligible ordinals are local to it.
        # A segment is closed when its month ended before the As-of month began. Built only
        # when needed: a cursor page that reuses its search's ranking needs none.
        as_of_month = month_of(as_of)
        built: list[list[Scope]] = []

        def scopes() -> list[Scope]:
            if not built:
                built.append([Scope(part.segment, part.index,
                                    self._eligible(prefixes[part.segment.source_id], part, part.segment.source_id,
                                                   args),
                                    part.n_visible, closed=part.segment.month < as_of_month)
                              for part in part_of.values()])
            return built[0]

        form = args["form"]
        query_terms = lx.tokens(args["query"] or "")
        # Each entry: (record_id, score, the Record's segment part, its local ordinal).
        ranked: list[tuple[str, float | None, Part, int]] | None = None
        page: list[tuple[str, float | None, Part, int]]
        retriever, anchors, coverage = "listing", {}, {}
        if args["query"]:
            # Retrievers rank only inside each segment's eligible set (retrieval/base.py), and
            # each returns at most its depth, so everything below is bounded by those depths.
            key = (environment, as_of_us, json.dumps({name: value for name, value in args.items()
                                                      if name not in ("sort", "limit")},
                                                     sort_keys=True, default=str))
            try:
                ranking = self._rank(key, args["query"], scopes, names, reuse=request.cursor is not None)
            except EmbeddingUnavailable as error:
                # Never a silent fall-back to another ranking: the search fails and says why.
                # The cause (a URL, a missing vector segment) is for trusted callers; the
                # rendered view the model reads leaves it out.
                failure = ResearchError("retriever_unavailable", "Search ranking is unavailable: the "
                                        "vectors it needs cannot be computed or read. Try again later.",
                                        status=503)
                failure.detail["cause"] = str(error)
                raise failure from error
            retriever, coverage = ranking.retriever, ranking.coverage
            ranked = [(c.record_id, c.score, part_of[c.index.identity], c.ordinal) for c in ranking.candidates]
            anchors = {c.record_id: c.anchor for c in ranking.candidates if c.anchor is not None}
            # ``total`` counts every Record the Retrievers matched (exact BM25: every eligible
            # Record holding a query word), however few of them they ranked.
            total = ranking.total
            if args["sort"] in ("newest", "oldest"):
                # Every matched Record in time order, merged only as far as this page; a Record
                # among the Retrievers' best keeps its score, one beyond them has none. The
                # view identity covers the Retrievers' list in the same order.
                newest = args["sort"] == "newest"
                scores = {(c.index.identity, c.ordinal): c.score for c in ranking.candidates}
                matched = [Scope(part.segment, part.index, ranking.matched(identity), part.n_visible)
                           for identity, part in part_of.items()]
                page = [(scope.index.record_ids[o], scores.get((scope.index.identity, o)),
                         part_of[scope.index.identity], o)
                        for scope, o in listing_order.page(matched, newest=newest, start=offset,
                                                           stop=offset + args["limit"])]
                ranked.sort(key=lambda entry: entry[0])
                ranked.sort(key=lambda entry: int(entry[2].index.available[entry[3]]), reverse=newest)
                pageable = total
                order = f"{args['sort']} visible first"
            else:
                # Relevance pages go through the Retrievers' list, at most their depths.
                page = ranked[offset:offset + args["limit"]]
                pageable = len(ranked)
                order = "by relevance"
        elif form == "table" and args["sort"] in (None, "relevance"):
            # Without a query nothing is ranked: "relevance" means the default order. Tables
            # read in their native key order (period, vintage, open time ...), sorted in full.
            listed = [(scope.index.record_ids[o], None, part_of[scope.index.identity], int(o))
                      for scope in scopes() for o in scope.eligible]
            order_keys = SOURCES[source]["table"]["order"]
            columns = {identity: [self._column(part.index, key) for key in order_keys]
                       for identity, part in part_of.items()}
            listed.sort(key=lambda entry: tuple(
                (column[entry[3]] is None, column[entry[3]] if column[entry[3]] is not None else 0)
                for column in columns[entry[2].index.identity]) + (entry[0],))
            order = None
            total = pageable = len(listed)
            page = listed[offset:offset + args["limit"]]
        else:
            # Ordered by when records became visible here, not by their own dates; merged in
            # time order only as far as this page (listing_order.py).
            newest = args["sort"] != "oldest"
            total = pageable = sum(len(scope.eligible) for scope in scopes())
            page = [(scope.index.record_ids[o], None, part_of[scope.index.identity], o)
                    for scope, o in listing_order.page(scopes(), newest=newest, start=offset,
                                                       stop=offset + args["limit"])]
            order = f"{'newest' if newest else 'oldest'} visible first"
        records = self._fetch(page, as_of)
        latest = bool(source) and self._latest(source, args)
        # A filter that names a version (a vintage, a survey ...) shows every version it names.
        named = (bool(source) and SOURCES[source]["versions"] == "replace" and not latest
                 and args["versions"] is None)
        response: dict[str, Any] = {
            "as_of": as_of.isoformat(), "form": form, "total": total, "offset": offset,
            "scope": {"source": source, "query": args["query"],
                      "filters": {key: _display(value, field_spec(source, key)["type"])
                                  for key, value in args["filters"].items()},
                      "since": lx.from_micros(args["since"]).isoformat() if args["since"] is not None else None,
                      "until": lx.from_micros(args["until"]).isoformat() if args["until"] is not None else None,
                      "versions": "latest" if latest else "all" if args["versions"] == "all" or named else None,
                      "order": order}}
        if source:
            # How far the named Source reaches at this As-of time (its visible prefix only).
            prefix = prefixes.get(source)
            response["scope"]["visible"] = self._reach(prefix, source) if prefix else None
        if form == "table":
            response |= self._table(source, [records[rid] for rid, *_ in page],
                                    complete=offset == 0 and len(page) == total)
            if latest and not args["query"]:
                # Older visible versions the latest-only default left out, so "1 row" is not
                # mistaken for "1 version".
                every = sum(len(self._eligible(prefix, part, name, {**args, "versions": "all"}))
                            for name, prefix in prefixes.items() for part in prefix.parts)
                response["older_versions"] = every - total
        else:
            response["results"] = [self._card(records[rid], prefixes[part.segment.source_id], part, ordinal,
                                              score, query_terms, anchors.get(rid))
                                   for rid, score, part, ordinal in page]
        if not total and args["filters"]:
            response["hints"] = self._hints(source, prefixes, args["filters"])
        if pageable < total:
            # A relevance order holds only the Retrievers' best; the render says where it ends.
            response["ranked"] = pageable
        cursor = None
        if offset + len(page) < pageable:
            cursor = token_urlsafe(18)
            self.cursors[cursor] = Cursor(request.model_dump(exclude_none=True, exclude={"context", "cursor"}),
                                          args, as_of, environment, offset + len(page))
        response["cursor"] = cursor
        response["view"] = render.search_view(response)
        # The view identity covers, through one running digest of each Source's visible
        # Records, everything those Records and the arguments determine: which Records are
        # eligible, a listing's order, relation labels, the Source's reach, older-version
        # counts, hints. For a query it also covers the ranked list the cursor pages through,
        # at most the Retrievers' depths, because a ranking may depend on more than the visible
        # Records (vectors, the query's embedding). A backfill changes it; a future-only append
        # cannot (the visible prefix stays the same Records in the same order).
        view: dict[str, Any] = {
            "args": args, "as_of": as_of.isoformat(),
            # Only Sources with visible Records: an empty prefix looks like an unpublished Source.
            "visible": {name: prefix.digest() for name, prefix in prefixes.items() if prefix.count}}
        if ranked is not None:
            view["ranked"] = [(part.index.digests[o], score) for _, score, part, o in ranked]
            if ranking.beyond:
                # Records a fusion's parts returned but could not keep: still matches, and a
                # dense part's depend on its vectors.
                view["beyond"] = [(c.index.digests[c.ordinal], c.score) for c in ranking.beyond]
        # Trusted callers learn exactly which segment indexes produced the response, which
        # Retriever overrides applied, and how much of the eligible set a dense Retriever
        # could rank (only Records with vectors).
        overrides = self.retrieval.settings.overrides_for(names) if args["query"] else {}
        response["receipt"] = self._receipt(
            as_of, environment, view, retriever=retriever, index_version=lx.INDEX_VERSION,
            indexes={name: [f"{part.segment.month}:{part.segment.digest}" for part in prefix.parts]
                     for name, prefix in prefixes.items()},
            **({"retriever_overrides": overrides} if overrides else {}),
            **({"coverage": coverage} if coverage else {}))
        return response

    def _fetch(self, page: list, as_of: datetime) -> dict[str, Record]:
        """The page's Records, each read by ordinal from its own segment (no scan for ids)."""
        wanted: dict[tuple[str, str, str], tuple[Part, list[int]]] = {}
        for _, _, part, ordinal in page:
            wanted.setdefault(part.index.identity, (part, []))[1].append(ordinal)
        records = {}
        for part, ordinals in wanted.values():
            for ordinal, record in zip(ordinals, self.store.segment_records_at(part.segment, ordinals, as_of=as_of),
                                       strict=True):
                if record.record_id != part.index.record_ids[ordinal]:
                    raise RuntimeError(f"segment {part.segment.month} of {part.segment.source_id} "
                                       "and its index disagree")
                records[record.record_id] = record
        return records

    def _card(self, record: Record, prefix: VisiblePrefix, part: Part, ordinal: int, score: float | None,
              query_terms: list[str], anchor: int | None = None) -> dict[str, Any]:
        projection = project(record)
        lines = wrap_lines(projection.text)
        item: dict[str, Any] = {"id": record.record_id, "ref": record.record_id, "title": title(record),
                                "date": record.available_at.isoformat(), "date_note": time_note(record),
                                "relation": self._relation(prefix, part, ordinal), "snippet": None}
        hit = best_hit(projection.text, query_terms) if query_terms and lines else None
        # A match that shares no query word (a dense Retriever's) opens where the Retriever says.
        position = hit[0] if hit is not None else anchor if lines else None
        if position is not None:
            number = line_at(lines, position)
            item["snippet"] = snippet(projection, lines, number)
            item["ref"] = f"{record.record_id}#L{number + 1}"
        elif query_terms:
            fields = metadata_matches(record, query_terms)
            item["snippet"] = ("matched fields: " + ", ".join(fields[:6])) if fields else (
                snippet(projection, lines, self._opening(record, projection, lines)) if lines else None)
        elif lines:
            item["snippet"] = snippet(projection, lines, self._opening(record, projection, lines))
        table = native_table(record)
        if table is not None and table.get("cells"):
            item["values"] = "; ".join(
                f"{cell.get('measure', '')} {cell.get('value', '')} {cell.get('unit', '')}".strip()
                for cell in table["cells"][:8])
        if record.payload_kind == "image":
            item["image"] = True
        if (linked := self._linked_rows(prefix, record)) is not None:
            item["table"] = linked
        if score is not None:
            item["score"] = score            # trusted JSON only; the rendered view shows order
        return item

    def _table(self, source: str, records: list[Record], *, complete: bool) -> dict[str, Any]:
        """One compact table: shared constants once, a row per Record, and, when every
        eligible row is on this page and the Source declares how, a line combining them."""
        spec = SOURCES[source]["table"]
        constants = {}
        for key in spec["constants"]:
            values = {json.dumps(record.payload.get(key), sort_keys=True) for record in records}
            if len(values) == 1 and records and records[0].payload.get(key) is not None:
                constants[key] = records[0].payload[key]
        shared = len({record.available_at for record in records}) == 1
        captured = bool(records) and all(record.availability.basis == "exact_payload_capture"
                                         for record in records)
        # A row visible exactly at its own observed time (a candle at its close) needs no column.
        at_observation = bool(records) and all(record.observed_at == record.available_at
                                               for record in records)
        if shared and records:
            note = time_note(records[0])
            constants["visible"] = render.when(records[0].available_at.isoformat()) + (f" ({note})" if note else "")
        elif at_observation:
            constants["visible"] = "each row at its close"
            shared = True
        elif captured:
            constants["visible"] = "archive capture times"
        # record_ids run parallel to rows for trusted callers; the rendered table omits them
        # (a row is cited by its Source and key columns).
        table = {"columns": [name for name, _ in spec["columns"]] + ([] if shared else ["visible"]),
                 "rows": [[record.payload.get(key) for _, key in spec["columns"]]
                          + ([] if shared else [record.available_at.isoformat()]) for record in records],
                 "record_ids": [record.record_id for record in records],
                 "constants": constants}
        if not shared:
            table["visible_notes"] = [time_note(record) for record in records]
        # Rows combine only when they are one series: every identifying constant (symbol,
        # interval ...) the rows carry is shared, so 1h and 1d candles never add up.
        series = all(key in constants for key in spec["constants"]
                     if any(record.payload.get(key) is not None for record in records))
        if complete and len(records) > 1 and spec.get("combine") and series:
            table["combined"], table["combined_note"] = _combine(spec, records)
        return table

    def _hints(self, source: str | None, prefixes: dict[str, VisiblePrefix],
               filters: dict[str, Any]) -> dict[str, list[Any]]:
        """Visible values of each filtered field, so a silent empty becomes a fixable input."""
        hints = {}
        for key in filters:
            seen: set[Any] = set()
            for part in (part for prefix in prefixes.values() for part in prefix.parts):
                if key in part.index.columns or key in COMMON_FIELDS:
                    column = self._column(part.index, key)
                    seen.update(value for value in column[:part.n_visible] if value is not None)
            ordered = sorted(seen, key=lambda value: (str(type(value)), value))
            hints[key] = [lx.from_micros(value).isoformat() if field_spec(source, key)["type"] == "datetime" else value
                          for value in ordered[:HINT_VALUES]]
        return hints

    # --- read -----------------------------------------------------------------------------

    def read(self, request: ReadRequest) -> dict[str, Any]:
        as_of = request.context.as_of
        as_of_us = lx.micros(as_of)
        match = _REF.match(request.ref.strip())
        record_id = match["id"].strip() if match else request.ref.strip()
        line = int(match["line"]) if match and match["line"] else None
        last = int(match["last"]) if match and match["last"] else None
        if line is not None and last is not None and last < line:
            line, last = last, line                      # "#L20-L10" means lines 10 to 20
        environment = self.store.resolve().environment_version
        manifest = self.store.resolve(environment)
        found = self._locate(manifest, record_id, as_of_us)
        if found is None:
            # Not yet visible and nonexistent IDs are indistinguishable.
            raise ResearchError("not_found", f"No visible record {record_id!r} at this date. Use a ref "
                                "returned by search.", status=404)
        prefix, part, ordinal = found
        record = self._fetch([(record_id, None, part, ordinal)], as_of)[record_id]
        projection = project(record)
        lines = wrap_lines(projection.text)
        response: dict[str, Any] = {
            "as_of": as_of.isoformat(), "id": record.record_id, "title": title(record),
            "date": record.available_at.isoformat(), "date_note": time_note(record),
            "relation": self._relation(prefix, part, ordinal),
            "url": source_url(record),
            "lines": {"from": 0, "to": 0, "total": len(lines)}, "content": [], "sections": [],
            "match": None, "pinned": [], "found": None, "values": None, "image": None, "next": None,
            "note": None, "table": self._linked_rows(prefix, record)}
        if lines:
            total = len(lines)
            sections = [[" ".join(title.split()), number] for title, number in section_lines(projection, lines)]
            start = min(max((line or 1) - 1, 0), total - 1)
            # A single "#L<n>" is a match: it opens with the lines that explain it (its table's
            # header, or the sentences before it). A range "#L<a>-L<b>" shows exactly a..b.
            focus = start if line is not None and last is None else None
            if line and line > total:
                focus = None
                start = self._context(projection, lines, total - 1)[0]
                response["note"] = f"L{line} is past the end (L{total}); showing the last lines."
            if request.find:
                needle = request.find.casefold()
                found = [i for i in range(total) if needle in lines[i][1].casefold()]
                # The first match at or after the ref's line, else the first from the top.
                first = next((i for i in found if i >= start), found[0] if found else None)
                if first is None:
                    response["note"] = f"{request.find!r} does not occur in this record."
                else:
                    focus, last, response["note"] = first, None, None
                    response["found"] = {"text": request.find, "lines": [i + 1 for i in found],
                                         "in_tables": [i + 1 for i in found
                                                       if table_span(projection, lines[i][0]) is not None]}
            budget = READ_CHARS
            if focus is not None:
                start, pinned = self._context(projection, lines, focus)
                response["match"] = focus + 1
                response["pinned"] = [[i + 1, lines[i][1]] for i in pinned]
            elif line is None and len(projection.text) > LONG_DOCUMENT:
                budget = PREVIEW_CHARS
                response["note"] = response["note"] or ("Long document: showing its start. Jump with "
                                                        "ref#L<n> from the sections, or use find.")
                opening = self._opening(record, projection, lines)
                if opening > 0 and not request.find:
                    # A filing's cover page and contents list say little: start at its first section.
                    start = opening
                    response["note"] = (f"Long document: cover page L1–L{opening} skipped. Jump with "
                                        "ref#L<n> from the sections, or use find.")
            stop = total if last is None else min(max(last, start + 1), total)
            end, size = start, 0
            while end < stop and (end == start or (focus is not None and end <= focus)
                                  or size + len(lines[end][1]) <= budget):
                size += len(lines[end][1]) + 1
                end += 1
            response["lines"] = {"from": start + 1, "to": end, "total": total}
            response["content"] = [[i + 1, lines[i][1]] for i in range(start, end)]
            # A lone "Introduction" says nothing the line numbers do not; a range (a "more:" page
            # or a citation) does not repeat the map the first look already showed.
            response["sections"] = ([] if [title for title, _ in sections] == ["Introduction"]
                                    or last is not None else sections)
            if end < total:
                # "more" is exactly the next page (inside a requested range, up to its end), so
                # "#L<a>-L<b>" always means those lines and never repeats one.
                limit = last if last is not None and end < last <= total else total
                following, size = end, 0
                while following < limit and (following == end or size + len(lines[following][1]) <= READ_CHARS):
                    size += len(lines[following][1]) + 1
                    following += 1
                response["next"] = f"{record.record_id}#L{end + 1}-L{following}"
        values = structured_data(record)
        if record.payload_kind == "image":
            response["image"] = self._image(record)
        elif (not lines or native_table(record) is not None or record.source_id in TABLE_SOURCES
              or record.payload_kind in TABLE_KINDS.get(record.source_id, ())):
            response["values"] = values
        response["view"] = render.read_view(response)
        response["receipt"] = self._receipt(as_of, environment, {
            # The Record's own view fields (time note, URL, version metadata included) and the
            # relation, whose labels come from other visible versions.
            "record": lx.view_fields(record), "ref": request.ref, "find": request.find,
            "relation": response["relation"]})
        return response

    def _locate(self, manifest: EnvironmentManifest, record_id: str,
                as_of_us: int) -> tuple[VisiblePrefix, Part, int] | None:
        """Where a visible Record lives: its Source's visible prefix, its segment, its ordinal.

        Only the visible segments' indexes are consulted, so a later Record is as unknown as a
        nonexistent one. The Source its id names ("<source>:...") is tried first.
        """
        named = record_id.split(":", 1)[0]
        for name in sorted(SOURCES, key=lambda source: (source != named, source)):
            if name not in manifest.sources:
                continue
            prefix = self.indexes.visible(manifest.sources[name], as_of_us)
            for part in prefix.parts:
                ordinal = part.index.ordinal(record_id)
                if ordinal is not None and ordinal < part.n_visible:
                    return prefix, part, ordinal
        return None

    @staticmethod
    def _context(projection: Any, lines: list[tuple[int, str]], focus: int) -> tuple[int, list[int]]:
        """Where a window showing line ``focus`` starts, and table header lines to pin above it.

        Inside a table: the table's first row (its header) and up to TABLE_CAPTION short lines
        right above it, which usually name the table and its unit ("(in millions)"); never more
        than TABLE_CONTEXT lines up. Elsewhere: CONTEXT_LINES lines up. Neither crosses the
        start of the section, and at most half the read budget comes before the focus. When
        the table's header rows end up above the window, they are returned to be pinned.
        """
        position = lines[focus][0]
        table = table_span(projection, position)
        if table is not None:
            first = line_at(lines, table[0])
            floor = line_at(lines, section_start(projection, table[0]))
            start = first
            while (start > floor and first - start < TABLE_CAPTION
                   and len(lines[start - 1][1]) <= CAPTION_CHARS and not lines[start - 1][1].startswith("| ")):
                start -= 1
            start = max(start, focus - TABLE_CONTEXT)
        else:
            start = max(focus - CONTEXT_LINES, line_at(lines, section_start(projection, position)))
        while start < focus and sum(len(text) + 1 for _, text in lines[start:focus]) > READ_CHARS // 2:
            start += 1
        pinned: list[int] = []
        if table is not None and line_at(lines, table[0]) < start:
            header_rows = projection.text[table[0]:table[1]].split("\n")[:HEADER_ROWS]
            row_starts = [table[0]]
            for row in header_rows[:-1]:
                row_starts.append(row_starts[-1] + len(row) + 1)
            pinned = [line_at(lines, offset) for offset in row_starts if line_at(lines, offset) < start]
        return start, pinned

    @staticmethod
    def _opening(record: Record, projection: Any, lines: list[tuple[int, str]]) -> int:
        """Where an unanchored look at a document starts: line 0, or for a Source whose
        documents open with a cover page (filings), its first real section."""
        if not SOURCES.get(record.source_id, {}).get("cover_page"):
            return 0
        return next((number - 1 for name, number in section_lines(projection, lines)
                     if name != "Introduction"), 0)

    def _image(self, record: Record) -> dict[str, Any] | None:
        attachment = record.payload.get("attachment", {})
        digest_value = attachment.get("sha256")
        if not isinstance(digest_value, str) or not re.fullmatch(r"[0-9a-f]{64}", digest_value):
            return None
        path = self.store.root / "attachments" / f"{digest_value}.png"
        if not path.exists():
            return None
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest_value:
            raise RuntimeError("visible image attachment differs from its Record")
        return {"media_type": attachment.get("media_type", "image/png"),
                "base64": base64.b64encode(data).decode("ascii")}


def time_note(record: Record) -> str | None:
    """How to read a Record's visible time, when the UTC instant alone misleads.

    "archive capture" when only a capture proves it; "end of 2024-11-15 New York" when the
    evidence gives only the day (or month) and the gate is that local day's last instant,
    so the UTC date (2024-11-16 04:59:59.999999Z) is not taken for the release day.
    """
    if record.availability.basis == "exact_payload_capture":
        return "archive capture"
    zone = record.availability.source_local_zone
    if record.availability.precision == "exact" or not zone:
        return None
    local = record.available_at.astimezone(ZoneInfo(zone))
    if (local.hour, local.minute, local.second, local.microsecond) != (23, 59, 59, 999_999):
        return None
    return f"end of {local:%Y-%m-%d} {zone.rsplit('/', 1)[-1].replace('_', ' ')}"


def _combine(spec: dict[str, Any], records: list[Record]) -> tuple[list[Any], str]:
    """One line combining every row of a complete table, aligned with its columns, and the
    words that say how ("first open, highest high, ..., summed volume_btc, ...").

    Rows are taken in the table's native key order; "first"/"last" keep a row's value,
    "max"/"min" compare numerically, "sum" adds exactly (decimal strings stay exact). The
    key column says how many rows were combined. A value missing from any row leaves its
    cell empty.
    """
    rows = sorted(records, key=lambda record: tuple(str(record.payload.get(key)) for key in spec["order"]))
    line: list[Any] = []
    how_words = {"first": "first", "last": "last", "max": "highest", "min": "lowest"}
    named, summed = [], []
    for name, key in spec["columns"]:
        how = spec["combine"].get(key)
        values = [record.payload.get(key) for record in rows]
        if how is None:
            line.append(f"all {len(rows)} rows above" if key == spec["order"][0] else None)
            continue
        if how == "sum":
            summed.append(name)
        else:
            named.append(f"{how_words[how]} {name}")
        numbers = [_decimal(value) for value in values]
        if any(number is None for number in numbers):
            line.append(None)               # a missing or non-numeric value: no combined value
        elif how in ("first", "last"):
            line.append(values[0] if how == "first" else values[-1])
        elif how in ("max", "min"):
            line.append(values[numbers.index((max if how == "max" else min)(numbers))])
        else:
            total = sum(numbers, Decimal(0))
            line.append(int(total) if all(isinstance(value, int) for value in values) else format(total, "f"))
    note = ", ".join(named + ([f"summed {', '.join(summed)}"] if summed else []))
    return line, note


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _filter_label(spec: dict[str, Any]) -> str:
    kind, fmt = spec["type"], spec.get("format")
    if kind == "integer":
        return "number"
    if kind == "boolean":
        return "true/false"
    if kind == "datetime":
        return "time, a whole day, or {from, to}"
    if spec.get("match") == "contains":
        return "any part of the name"
    return {"quarter": "e.g. 2024:Q3", "month": "YYYY-MM", "date": "YYYY-MM-DD"}.get(fmt, "text")
