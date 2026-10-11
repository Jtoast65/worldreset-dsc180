"""Trusted retrieval configuration as one immutable value, read once at the process edge.

``RetrievalSettings`` says which registered Retriever serves a Source instead of the one its
SPEC names, which Embedder turns queries (and, at build time, chunks) into vectors, which
precomputed tables hold document vectors, and the dense Retriever's knobs (``DenseSettings``).
A process builds the value once where it starts: ``api/__main__.py`` from the environment
(``from_environment``), each script from its flags on top of the environment
(``add_arguments`` and ``from_arguments``). It is then passed explicitly to ``create_app``,
``ResearchService``, ``Retrieval`` and every Retriever factory, which receive
``(store, settings)``. Nothing below the edge reads the environment, so what a process runs
with is fixed when it starts, even for a Retriever built lazily at the first search; the
Receipt and the evaluation report describe the value that ran (``overrides_for``, ``report``).
The value is immutable, hashable and picklable, so it can be handed to worker processes.

The environment variables, each with the flag that replaces it for a script's run:

- ``WORLDRESET_RETRIEVERS``: JSON ``{"<source>": "<registered Retriever>"}``, Sources served by
  another Retriever than their SPEC names (flag ``--retriever SOURCE=NAME``).
- ``WORLDRESET_EMBEDDER``: ``fake``, or the URL of an OpenAI-compatible embedding server
  (``http://127.0.0.1:8080/v1``); unset, no dense search is possible (flag ``--embedder``).
- ``WORLDRESET_EMBEDDING_MODEL``: the model that server runs, by default Qwen/Qwen3-Embedding-8B
  (flag ``--embedding-model``).
- ``WORLDRESET_VECTOR_TABLES``: JSON ``{"<source>": "<path to a Lance table>"}``, Sources whose
  document vectors are reused from a precomputed table at build time (flag ``--vector-table``).

The dense knobs have no variable: their defaults are the deployed policy, and tests and
experiments pass other values. A new Retriever with knobs of its own adds a frozen dataclass
like ``DenseSettings`` and a field for it here, so its settings travel the same way and
``report`` states them under the field's name.
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass, field, fields, is_dataclass, replace
from pathlib import Path
from typing import Any, Generic, TypeVar

from worldreset.research.embedding import QWEN3_8B, Embedder, FakeEmbedder, HttpEmbedder

RETRIEVERS_VARIABLE = "WORLDRESET_RETRIEVERS"
EMBEDDER_VARIABLE = "WORLDRESET_EMBEDDER"
EMBEDDING_MODEL_VARIABLE = "WORLDRESET_EMBEDDING_MODEL"
VECTOR_TABLES_VARIABLE = "WORLDRESET_VECTOR_TABLES"

V = TypeVar("V")


class FrozenMapping(Mapping[str, V], Generic[V]):
    """A read-only copy of a mapping, sorted by key, that hashes and pickles like a tuple of
    its items (a ``MappingProxyType`` does neither), so the settings value holding it does too.
    It compares equal to any mapping with the same items."""

    __slots__ = ("_items", "_lookup")

    def __init__(self, items: Mapping[str, V] | Iterable[tuple[str, V]] = ()) -> None:
        self._items: tuple[tuple[str, V], ...] = tuple(sorted(dict(items).items()))
        self._lookup: dict[str, V] = dict(self._items)

    def __getitem__(self, key: str) -> V:
        return self._lookup[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._lookup)

    def __len__(self) -> int:
        return len(self._items)

    def __hash__(self) -> int:
        return hash(self._items)

    def __reduce__(self) -> tuple[Any, ...]:
        return (FrozenMapping, (self._items,))

    def __repr__(self) -> str:
        return repr(self._lookup)


@dataclass(frozen=True)
class DenseSettings:
    """How the dense Retriever searches and indexes vector segments."""

    # Eligible chunk rows a segment reads directly and scores exactly; a closed segment with
    # more is searched through its vector index, when it has one.
    small: int = 20_000
    # Lists the index searches at least. pylance 12 makes about one list per 8,192 rows, so for
    # a month of news (about 150,000 chunks, 18 lists) this reads every list: the index is then
    # an 8-bit scan of the whole month, and only larger segments are searched approximately.
    ann_probes: int = 20
    # Chunks a segment needs before it gets an index; an index is only ever used for more
    # than ``small`` eligible chunks, so the default is one more.
    index_min_chunks: int = 20_001
    # Share of a segment's Records that must have vectors before it gets an index. 1.0 (fully
    # covered) is the rule the design started with; a lower value is equally future-invariant,
    # because Records without vectors are simply absent from the index. Re-running ``prepare``
    # adds the index to segments a lower value now qualifies.
    index_min_coverage: float = 1.0

    def __post_init__(self) -> None:
        if self.small < 0 or self.ann_probes < 1 or self.index_min_chunks < 1:
            raise ValueError(f"dense settings need small >= 0, ann_probes >= 1 and index_min_chunks >= 1: {self}")
        if not 0.0 <= self.index_min_coverage <= 1.0:
            raise ValueError(f"index_min_coverage is a share between 0 and 1, not {self.index_min_coverage}")


@dataclass(frozen=True)
class RetrievalSettings:
    """All trusted retrieval configuration of one process. ``RetrievalSettings()`` is a
    process with nothing configured: every Source on its SPEC's Retriever, no Embedder,
    no precomputed tables and the default dense knobs."""

    retrievers: Mapping[str, str] = field(default_factory=dict)       # Source id -> Retriever name
    embedder: str | None = None                                       # "fake" or an http(s) URL
    embedding_model: str | None = None                                # None: Qwen3-Embedding-8B
    vector_tables: Mapping[str, Path] = field(default_factory=dict)   # Source id -> Lance table
    dense: DenseSettings = field(default_factory=DenseSettings)

    def __post_init__(self) -> None:
        if not all(isinstance(key, str) and isinstance(value, str) for key, value in dict(self.retrievers).items()):
            raise ValueError(f"Retriever overrides map Source ids to Retriever names, not {dict(self.retrievers)!r}")
        embedder = self.embedder or None
        if embedder is not None and embedder != "fake" and not embedder.startswith(("http://", "https://")):
            raise ValueError(f"{EMBEDDER_VARIABLE} (--embedder) must be 'fake' or an http(s) URL, not {embedder!r}")
        # Read-only copies: a caller changing its own dict later changes nothing here.
        object.__setattr__(self, "retrievers", FrozenMapping(self.retrievers))
        object.__setattr__(self, "embedder", embedder)
        object.__setattr__(self, "embedding_model", self.embedding_model or None)
        object.__setattr__(self, "vector_tables", FrozenMapping(
            {source: Path(path) for source, path in dict(self.vector_tables).items()}))

    # --- the process edge ------------------------------------------------------------------

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> RetrievalSettings:
        """The settings the environment variables give (``os.environ`` unless another mapping
        is passed), parsed and checked now. Unset variables leave their defaults."""
        return cls._read(os.environ if environ is None else environ, {})

    @staticmethod
    def add_arguments(parser: argparse.ArgumentParser, *, retrievers: bool = False,
                      vector_tables: bool = False) -> None:
        """The flags of the settings a script takes: the Embedder always, Retriever overrides
        and precomputed tables when asked. ``from_arguments`` reads them."""
        if retrievers:
            parser.add_argument("--retriever", action="append", default=[], type=_pair, metavar="SOURCE=NAME",
                                help=f"serve a Source with this registered Retriever (repeatable; "
                                     f"replaces {RETRIEVERS_VARIABLE})")
        parser.add_argument("--embedder", help=f"'fake' or the URL of an OpenAI-compatible embedding server "
                                               f"(default: {EMBEDDER_VARIABLE})")
        parser.add_argument("--embedding-model", help=f"the model the embedding server runs "
                                                      f"(default: {EMBEDDING_MODEL_VARIABLE})")
        if vector_tables:
            parser.add_argument("--vector-table", action="append", default=[], type=_pair, metavar="SOURCE=PATH",
                                help=f"reuse a precomputed Lance table's vectors for a Source (repeatable; "
                                     f"replaces {VECTOR_TABLES_VARIABLE})")

    @classmethod
    def from_arguments(cls, args: argparse.Namespace, environ: Mapping[str, str] | None = None) -> RetrievalSettings:
        """A script's settings: each flag ``add_arguments`` added and the command line gave
        replaces its environment variable; the others come from the environment."""
        given = {"retrievers": dict(getattr(args, "retriever", None) or ()),
                 "embedder": getattr(args, "embedder", None),
                 "embedding_model": getattr(args, "embedding_model", None),
                 "vector_tables": dict(getattr(args, "vector_table", None) or ())}
        return cls._read(os.environ if environ is None else environ,
                         {name: value for name, value in given.items() if value})

    @classmethod
    def _read(cls, environ: Mapping[str, str], given: Mapping[str, Any]) -> RetrievalSettings:
        def variable(name: str) -> str:
            return environ.get(name, "").strip()

        return cls(
            retrievers=given["retrievers"] if "retrievers" in given else _json_object(
                variable(RETRIEVERS_VARIABLE), RETRIEVERS_VARIABLE, '{"forecast-news": "news-hybrid"}'),
            embedder=given.get("embedder") or variable(EMBEDDER_VARIABLE) or None,
            embedding_model=given.get("embedding_model") or variable(EMBEDDING_MODEL_VARIABLE) or None,
            vector_tables=given["vector_tables"] if "vector_tables" in given else _json_object(
                variable(VECTOR_TABLES_VARIABLE), VECTOR_TABLES_VARIABLE, '{"forecast-news": "/path/table.lance"}'))

    # --- what Retrievers build from it -----------------------------------------------------

    def query_embedder(self, dimension: int) -> Embedder | None:
        """A new Embedder of ``dimension`` components as configured, or None when none is."""
        if self.embedder is None:
            return None
        if self.embedder == "fake":
            return FakeEmbedder(dimension)
        return HttpEmbedder(self.embedder, model=self.embedding_model or QWEN3_8B, dimension=dimension)

    def serving(self, sources: Iterable[str], retriever: str) -> RetrievalSettings:
        """These settings with ``sources`` served by ``retriever``, as an evaluation serves a
        candidate; the other Sources keep their overrides."""
        return replace(self, retrievers={**self.retrievers, **{source: retriever for source in sources}})

    # --- what it says about itself ---------------------------------------------------------

    def overrides_for(self, sources: Iterable[str]) -> dict[str, str]:
        """The Retriever overrides that apply to these Sources, as a search Receipt lists them."""
        return {source: self.retrievers[source] for source in sources if source in self.retrievers}

    def report(self) -> dict[str, Any]:
        """Every setting, JSON-able, for an evaluation report or a build's output: one key per
        field, except that the Embedder's two fields share ``embedder``, whose ``model`` is the
        model the query vectors live in (None without an Embedder). A Retriever's knobs (a
        dataclass field such as ``dense``) appear under the field's name."""
        model = None
        if self.embedder == "fake":
            model = FakeEmbedder.name
        elif self.embedder is not None:
            model = self.embedding_model or QWEN3_8B
        out: dict[str, Any] = {"retrievers": dict(self.retrievers),
                               "embedder": {"setting": self.embedder, "model": model},
                               "vector_tables": {source: str(path) for source, path in self.vector_tables.items()}}
        for item in fields(self):
            if item.name not in out and item.name != "embedding_model":
                value = getattr(self, item.name)
                out[item.name] = asdict(value) if is_dataclass(value) else value
        return out


def override_hint(source_id: str | None, retriever: str) -> str:
    """The trusted override serving a Source with another Retriever, for errors a developer reads."""
    return f"{RETRIEVERS_VARIABLE}='{{\"{source_id or '<source>'}\": \"{retriever}\"}}'"


def _pair(text: str) -> tuple[str, str]:
    """``"a=b"`` -> ``("a", "b")``, for a repeatable ``SOURCE=VALUE`` flag."""
    key, separator, value = text.partition("=")
    if not separator or not key or not value:
        raise argparse.ArgumentTypeError(f"takes SOURCE=VALUE, not {text!r}")
    return key, value


def _json_object(setting: str, variable: str, example: str) -> dict[str, str]:
    """A variable holding a JSON object of strings, or empty when it is unset."""
    if not setting:
        return {}
    try:
        value = json.loads(setting)
    except json.JSONDecodeError as error:
        raise ValueError(f"{variable} must be JSON like {example}: {error}") from error
    if not isinstance(value, dict) or not all(isinstance(item, str) for item in value.values()):
        raise ValueError(f"{variable} must be JSON like {example}")
    return value
