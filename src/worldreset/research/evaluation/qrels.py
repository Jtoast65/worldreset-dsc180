"""Qrels: the judged queries a Source's Retrievers are evaluated on, one JSON object per line.

One line is one query::

    {"id": "q01",
     "query": "Which NBA team will acquire Giannis Antetokounmpo by June 30, 2026?",
     "as_of": "2026-08-16T23:59:59.999999+00:00",
     "source": "forecast-news",
     "relevant": {"forecast-news:3f2a...": 2, "forecast-news:9b1c...": 1},
     "not_relevant": ["forecast-news:77de..."],
     "provenance": {"method": "labelled", "labeller": "...", "spot_check": "...", ...}}

- ``query`` is searched exactly as written, at the As-of time ``as_of`` (an ISO time with
  its zone), within the Source ``source`` (``null`` searches every document Source).
- ``relevant`` maps Record ids to grades: whole numbers from 1 up, higher is more relevant.
  Every query needs at least one; a query without a relevant Record says nothing about a
  ranking. The labelling task (``labelling.py``) grades 0 to 2.
- ``not_relevant`` lists Records that were judged and found not relevant (grade 0). It is
  optional and changes no metric; it lets the report say how much of each top 10 was judged
  at all, which matters when a new Retriever surfaces Records nobody looked at.
- ``provenance`` says where the judgements came from. ``method`` is required and is one of
  ``METHODS``; the rest (labeller, spot check, the Question a query came from) is free.

Judged Records must be visible at the query's As-of time in the Environment version being
evaluated (``invisible`` checks this before any search), so qrels can never reward a
Retriever for revealing a later Record.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.registry import specs
from worldreset.research import lexical_index as lx
from worldreset.research.base_index import BaseIndexes
from worldreset.storage.record_store import EnvironmentManifest, RecordStore

# Where judgements may come from. A report built on anything but "labelled" says so loudly.
METHODS = {
    "labelled": "graded by an LLM or a person from a pool of candidates (see labelling.py)",
    "synthetic": "written together with a synthetic store, for tests",
    "smoke": "derived mechanically from a ranking (e.g. BM25's top 3): proves the pipeline runs, "
             "measures nothing",
}
KEYS = {"id", "query", "as_of", "source", "relevant", "not_relevant", "provenance"}


class QrelsError(ValueError):
    """A qrels file that cannot be evaluated; the message names the line and the field."""


@dataclass(frozen=True)
class Query:
    """One search to run: its text, As-of time and Source scope (None: every document Source)."""

    id: str
    query: str
    as_of: datetime
    source: str | None


@dataclass(frozen=True)
class JudgedQuery(Query):
    """One line of a qrels file: a Query and its judgements."""

    relevant: dict[str, int] = field(default_factory=dict)
    not_relevant: tuple[str, ...] = ()
    provenance: dict[str, Any] = field(default_factory=dict)

    @property
    def judged(self) -> set[str]:
        """Every Record id with a judgement, relevant or not."""
        return set(self.relevant) | set(self.not_relevant)

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "query": self.query, "as_of": self.as_of.isoformat(), "source": self.source,
                "relevant": dict(self.relevant), "not_relevant": list(self.not_relevant),
                "provenance": self.provenance}


def parse(entry: Any, where: str = "qrels") -> JudgedQuery:
    """One qrels entry, checked field by field; ``where`` names it in errors ("line 3")."""
    def fail(message: str) -> QrelsError:
        return QrelsError(f"{where}: {message}")

    if not isinstance(entry, dict):
        raise fail("an entry is a JSON object")
    missing = {"id", "query", "as_of", "relevant", "provenance"} - set(entry)
    if missing:
        raise fail(f"missing {', '.join(sorted(missing))}")
    if unknown := set(entry) - KEYS:
        raise fail(f"unknown field(s) {', '.join(sorted(unknown))}; fields: {', '.join(sorted(KEYS))}")
    identifier, query = entry["id"], entry["query"]
    if not isinstance(identifier, str) or not identifier.strip():
        raise fail("id must be a non-empty string")
    if not isinstance(query, str) or not lx.tokens(query):
        raise fail("query must be text with at least one word or number")
    try:
        as_of = datetime.fromisoformat(str(entry["as_of"]))
    except ValueError as error:
        raise fail(f"as_of {entry['as_of']!r} is not an ISO time") from error
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise fail("as_of needs a zone, e.g. 2026-08-16T23:59:59.999999+00:00")
    source = entry.get("source")
    if source is not None and source not in specs():
        raise fail(f"unknown Source {source!r}; use a registered Source id or null for every Source")
    relevant = entry["relevant"]
    if not isinstance(relevant, dict) or not relevant:
        raise fail("relevant maps at least one Record id to a grade; a query with no relevant Record "
                   "cannot be evaluated (drop it)")
    for record_id, grade in relevant.items():
        if not isinstance(grade, int) or isinstance(grade, bool) or grade < 1:
            raise fail(f"grade of {record_id!r} is {grade!r}; relevant grades are whole numbers from 1 up "
                       "(list judged non-relevant Records under not_relevant)")
    not_relevant = entry.get("not_relevant") or []
    if not isinstance(not_relevant, list) or not all(isinstance(item, str) for item in not_relevant):
        raise fail("not_relevant is a list of Record ids")
    if both := set(relevant) & set(not_relevant):
        raise fail(f"{min(both)!r} is both relevant and not relevant")
    provenance = entry["provenance"]
    if not isinstance(provenance, dict) or provenance.get("method") not in METHODS:
        raise fail(f"provenance needs a method, one of: {', '.join(METHODS)}")
    return JudgedQuery(identifier.strip(), " ".join(query.split()), as_of, source, dict(relevant),
                       tuple(dict.fromkeys(not_relevant)), provenance)


def validate(entries: Sequence[JudgedQuery]) -> list[JudgedQuery]:
    """A whole file: at least one entry and unique ids."""
    if not entries:
        raise QrelsError("the qrels file has no entries")
    seen: set[str] = set()
    for entry in entries:
        if entry.id in seen:
            raise QrelsError(f"id {entry.id!r} appears twice")
        seen.add(entry.id)
    return list(entries)


def load(path: Path) -> list[JudgedQuery]:
    """Read and check a qrels JSONL file (blank lines are skipped)."""
    entries = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as error:
            raise QrelsError(f"line {number}: not JSON ({error.msg})") from error
        entries.append(parse(value, f"line {number}"))
    return validate(entries)


def dump(entries: Iterable[JudgedQuery], path: Path) -> None:
    """Write qrels as JSONL, one entry per line, in the given order."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(entry.to_json(), ensure_ascii=False) + "\n" for entry in entries),
                    encoding="utf-8")


def methods(entries: Iterable[JudgedQuery]) -> list[str]:
    """The provenance methods a set of qrels uses, sorted."""
    return sorted({entry.provenance["method"] for entry in entries})


def invisible(store: RecordStore, manifest: EnvironmentManifest, entries: Sequence[JudgedQuery]) -> list[str]:
    """Problems: judged Records that are not visible at their query's As-of time in this
    Environment version (absent, published later, or in another Source than the query's).

    Empty when every judgement can be checked against a search of this version.
    """
    indexes = BaseIndexes(store)
    visible: dict[tuple[str | None, int], set[str]] = {}
    problems = []
    for entry in entries:
        as_of_us = lx.micros(entry.as_of)
        key = (entry.source, as_of_us)
        if key not in visible:
            names = [entry.source] if entry.source else sorted(manifest.sources)
            visible[key] = set()
            for name in names:
                if name in manifest.sources:
                    prefix = indexes.visible(manifest.sources[name], as_of_us)
                    for part in prefix.parts:
                        visible[key].update(part.index.record_ids[:part.n_visible])
        if missing := sorted(entry.judged - visible[key]):
            problems.append(f"{entry.id}: {len(missing)} judged Record(s) not visible at {entry.as_of.isoformat()} "
                            f"in {entry.source or 'any Source'} of Environment version "
                            f"{manifest.environment_version}, e.g. {missing[0]}")
    return problems
