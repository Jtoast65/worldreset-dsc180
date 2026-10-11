"""The Retriever seam: every registered Retriever keeps the contract in retrieval/base.py.

The contract runs over each registered Retriever (exact BM25, dense vectors and the news
hybrid, with the fake Embedder) and over a Hybrid of exact BM25 with a toy vector Retriever.
The corpus is published twice into one store: "now" holds the Records up to the As-of time,
"future" adds Records after it, inside the As-of month (March) and in later months. So
January and February are closed segments shared by both Environment versions, and each has a
vector index; March is fully visible in "now" and cut in "future", and is searched exactly
in both. Scopes are built as the research service builds them.
"""

from __future__ import annotations

import hashlib
import random
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from worldreset.adapters.registry import specs
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.research import lexical_index as lx
from worldreset.research.base_index import BaseIndexes
from worldreset.research.embedding import FakeEmbedder
from worldreset.research.retrieval import (
    RETRIEVERS,
    Candidate,
    DenseSettings,
    DenseVectors,
    ExactBM25,
    Hybrid,
    Retrieval,
    RetrievalSettings,
    Scope,
    reciprocal_rank_fusion,
)
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore, month_of

AS_OF = datetime(2025, 3, 15, tzinfo=UTC)
WORDS = ["storm", "rate", "filing", "wheat", "price", "survey", "vintage", "revision", "news", "court"]
WIKI, TABLE = "fixture-wiki-revisions", "fixture-survey-distribution"     # fixture Sources (tests/fixture_sources)
SOURCES = ("forecast-news", WIKI)
NOTHING = RetrievalSettings()                        # every Source on its SPEC's Retriever
# The fake Embedder, and every closed segment searched through its index, however small.
CONTRACT = RetrievalSettings(embedder="fake", dense=DenseSettings(small=0))


class ToyVectors:
    """Cosine similarity of hashed bag-of-words vectors, computed per Record from its own text."""

    name = "toy-vectors"

    def __init__(self, store=None, texts: dict[str, str] | None = None) -> None:
        self.texts = texts or {}

    @staticmethod
    def vector(text: str) -> np.ndarray:
        out = np.zeros(16)
        for word in lx.tokens(text):
            out[int(hashlib.sha256(word.encode()).hexdigest(), 16) % 16] += 1.0
        return out / (np.linalg.norm(out) or 1.0)

    def prepare(self, manifest):
        return {}

    def rank(self, query, scopes):
        target = self.vector(query)
        found = []
        for scope in scopes:
            for ordinal in scope.eligible:
                score = float(self.vector(self.texts[scope.index.record_ids[ordinal]]) @ target)
                if score > 0:
                    found.append(Candidate(scope.index, int(ordinal), score, anchor=0))
        found.sort(key=lambda candidate: (-candidate.score, candidate.record_id))
        return found


def records(source: str, seed: int, count: int, start: datetime, days: int) -> list[Record]:
    """Records whose words sit in the body field their Source's payload shape declares."""
    rng = random.Random(seed)
    body = specs()[source].shape.body_field
    out = []
    for i in range(count):
        when = start + timedelta(seconds=rng.randrange(days * 86_400))
        out.append(Record(f"{source}:{seed}-{i}", source, "fixture", f"k{i}", f"v{i}", 1, when,
                          AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text",
                          {body: " ".join(rng.choices(WORDS, k=rng.randint(3, 25)))}, {}, "fixture"))
    return out


def past() -> dict[str, list[Record]]:
    return {"forecast-news": records("forecast-news", 1, 60, AS_OF - timedelta(days=50), 50),
            WIKI: records(WIKI, 2, 40, AS_OF - timedelta(days=50), 50)}


def later() -> dict[str, list[Record]]:
    """Records after the As-of time: the rest of March and the next month."""
    after = AS_OF + timedelta(microseconds=1)
    return {source: records(source, 9 + n, 80, after, 30) for n, source in enumerate(SOURCES)}


def texts() -> dict[str, str]:
    return {r.record_id: r.payload[specs()[r.source_id].shape.body_field]
            for group in (past(), later()) for items in group.values() for r in items}


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    """One store, two Environment versions ("now", "future"), every vector segment built with
    the fake Embedder; even tiny closed segments get a vector index."""
    store = RecordStore(tmp_path_factory.mktemp("worlds"))
    now = {source: store.stage(AdapterRun("now", source, {}, tuple(items))) for source, items in past().items()}
    manifests = {"now": store.publish(now)}
    future = {source: store.stage(AdapterRun("later", source, {}, tuple(items)), base_source_version=now[source])
              for source, items in later().items()}
    manifests["future"] = store.publish(future)
    builder = DenseVectors(store, RetrievalSettings(dense=DenseSettings(index_min_chunks=1)), embedder=FakeEmbedder())
    for manifest in manifests.values():
        builder.prepare(manifest)
    return store, manifests


def scopes(worlds, world: str, keep=lambda ordinal: True) -> list[Scope]:
    """One Scope per segment holding a visible Record, as the research service builds them;
    ``keep`` filters local ordinals."""
    store, manifests = worlds
    indexes = BaseIndexes(store)
    out = []
    for _, ref in sorted(manifests[world].sources.items()):
        for segment in store.source_version(ref).segments:
            if segment.first_available_at > AS_OF:
                break                                    # a later month: never part of a search
            index = indexes.segment(segment)
            n = index.visible_count(lx.micros(AS_OF))
            out.append(Scope(segment, index, np.array([o for o in range(n) if keep(o)], dtype=np.int64), n,
                             closed=segment.month < month_of(AS_OF)))
    return out


# Registered Retrievers cut at a depth the fixture exceeds, so the contract also holds at a cut.
CUT = {"exact-bm25 top 5": lambda store, settings: ExactBM25(top_k=5),
       "news-hybrid top 5": lambda store, settings: Hybrid("news-hybrid", [ExactBM25(top_k=5),
                                                                          DenseVectors(store, settings, top_k=5)])}
DENSE = {"dense-qwen3-8b-1024", "news-hybrid", "news-hybrid top 5"}


def contestant(name: str, store, settings: RetrievalSettings):
    if name == "toy-hybrid":
        return Hybrid("toy-hybrid", [ExactBM25(), ToyVectors(texts=texts())])
    if name in CUT:
        return CUT[name](store, settings)
    return RETRIEVERS[name](store, settings)


def listing(ranked: list[Candidate]) -> list[tuple[str, float, int | None]]:
    return [(c.record_id, c.score, c.anchor) for c in ranked]


def test_every_source_names_a_registered_retriever() -> None:
    assert {spec.retriever for spec in specs().values()} <= set(RETRIEVERS)


@pytest.mark.parametrize("name", [*sorted(RETRIEVERS), "toy-hybrid", *CUT])
def test_retriever_keeps_the_contract(name, worlds) -> None:
    retriever = contestant(name, worlds[0], CONTRACT)  # closed segments go through their index
    query = "storm price revision"
    now = scopes(worlds, "now")
    assert [scope.closed for scope in now] == [True, True, False] * 2
    assert all(scope.n_visible == scope.segment.record_count for scope in now)   # March: all visible
    ranked = retriever.rank(query, now)
    assert ranked, "the fixture query must match something"
    # Deterministic: the same query and Scopes give the same list.
    assert listing(retriever.rank(query, now)) == listing(ranked)
    # Future-invariant: Records after the As-of time, in the As-of month and in later months,
    # change nothing, although March is now a different segment, cut at the As-of time.
    future = scopes(worlds, "future")
    assert any(scope.n_visible < scope.segment.record_count for scope in future)
    assert listing(retriever.rank(query, future)) == listing(ranked)
    # Eligible-only: a filter that removes odd ordinals removes them from the ranking.
    even = retriever.rank(query, scopes(worlds, "future", keep=lambda o: o % 2 == 0))
    assert even and all(c.ordinal % 2 == 0 for c in even)
    if name in DENSE:
        # The closed months went through their vector index; every eligible Record had vectors.
        statement = retriever.coverage(future)["dense-qwen3-8b-1024"]["sources"]
        assert {source: (entry["by_index"], entry["eligible"] == entry["with_vectors"])
                for source, entry in statement.items()} == {source: (2, True) for source in SOURCES}


def test_exact_bm25_returns_the_head_of_its_full_order(worlds) -> None:
    """A cut list is exactly the first ``top_k`` of the uncut order."""
    now = scopes(worlds, "now")
    full = ExactBM25(top_k=10**9).rank("storm price revision", now)
    assert len(full) > 5 and len(ExactBM25().rank("storm price revision", now)) == len(full)   # below 1,000
    for depth in (1, 5, len(full) - 1, len(full), len(full) + 1):
        assert listing(ExactBM25(top_k=depth).rank("storm price revision", now)) == listing(full[:depth])


def test_one_retriever_for_every_source_ranks_them_together(worlds) -> None:
    """With every Source on exact BM25 (news through the override), the seam returns BM25's own
    joint ranking."""
    now = scopes(worlds, "now")
    assert len(now) == 6                                   # two Sources, three months each
    bm25 = Retrieval(None, RetrievalSettings(retrievers={"forecast-news": "exact-bm25"}))
    ranked, name = bm25.rank("storm wheat", now)
    assert name == "exact-bm25"
    assert listing(ranked) == listing(ExactBM25().rank("storm wheat", now))
    assert bm25.coverage(now) == {}                        # BM25 ranks every eligible Record


def test_a_source_with_nothing_visible_still_names_its_retriever() -> None:
    """No visible segment means no Scope; the Receipt must not change when one appears."""
    assert Retrieval(None, NOTHING).rank("storm", [], sources=["forecast-news"]) == ([], "news-hybrid")
    assert Retrieval(None, NOTHING).rank("storm", [], sources=[WIKI]) == ([], "exact-bm25")


def test_sources_on_different_retrievers_merge_by_rank(worlds) -> None:
    registry = {"exact-bm25": lambda store, settings: ExactBM25(store),
                "news-hybrid": lambda store, settings: Hybrid("news-hybrid", [ExactBM25(), ToyVectors(texts=texts())])}
    retrieval = Retrieval(None, RetrievalSettings(retrievers={"forecast-news": "news-hybrid"}), registry)
    ranked, name = retrieval.rank("storm wheat", scopes(worlds, "now"))
    assert name == "rrf(exact-bm25,news-hybrid)"
    ids = [c.record_id for c in ranked]
    assert len(ids) == len(set(ids))                                  # each Record counted once
    assert {i.split(":")[0] for i in ids} == {"forecast-news", WIKI}
    future, _ = retrieval.rank("storm wheat", scopes(worlds, "future"))
    assert listing(future) == listing(ranked)


def test_coverage_of_a_retriever_serving_two_groups_merges(worlds) -> None:
    """News on the hybrid and wiki revisions on dense alone: both use dense-qwen3-8b-1024, and
    the Receipt's statement must cover both Sources."""
    retrieval = Retrieval(worlds[0], RetrievalSettings(
        retrievers={"forecast-news": "news-hybrid", WIKI: "dense-qwen3-8b-1024"}, embedder="fake"))
    now = scopes(worlds, "now")
    ranked, name = retrieval.rank("storm price", now)
    assert name == "rrf(dense-qwen3-8b-1024,news-hybrid)" and ranked
    statement = retrieval.coverage(now)["dense-qwen3-8b-1024"]["sources"]
    assert sorted(statement) == sorted(["forecast-news", WIKI])
    assert all(entry["eligible"] == entry["with_vectors"] > 0 for entry in statement.values())


def test_overrides_must_name_a_known_source_and_retriever() -> None:
    hybrid = RetrievalSettings(retrievers={"forecast-news": "news-hybrid"})
    assert Retrieval(None, hybrid).retriever_of("forecast-news") == "news-hybrid"
    assert Retrieval(None, hybrid).retriever_of(TABLE) == "exact-bm25"
    with pytest.raises(ValueError, match="unknown Retriever"):
        Retrieval(None, RetrievalSettings(retrievers={"forecast-news": "nope"}))
    with pytest.raises(ValueError, match="unknown Source"):
        Retrieval(None, RetrievalSettings(retrievers={"forecast-newz": "news-hybrid"}))
    # A name is known when the registry in use holds it, registered globally or not.
    variant = {**RETRIEVERS, "bm25-top3": lambda store, settings: ExactBM25(store, top_k=3)}
    assert Retrieval(None, RetrievalSettings(retrievers={TABLE: "bm25-top3"}), variant).retriever_of(TABLE) == "bm25-top3"


def test_every_factory_receives_the_settings_it_was_given(worlds, monkeypatch) -> None:
    """One value reaches every Retriever a Retrieval builds, lazily at its first search:
    nothing is read from the environment on the way, even when the environment says otherwise."""
    monkeypatch.setenv("WORLDRESET_EMBEDDER", "http://127.0.0.1:9/v1")      # news on BM25 (conftest)
    received = []

    def spy(store, settings):
        received.append((store, settings))
        return ExactBM25(store)

    settings = RetrievalSettings(retrievers={"forecast-news": "spy"}, embedder="fake")
    retrieval = Retrieval(worlds[0], settings, {"exact-bm25": spy, "spy": spy})
    assert received == []                                   # built at the first search, not before
    retrieval.rank("storm", scopes(worlds, "now"))
    assert received == [(worlds[0], settings), (worlds[0], settings)]
    dense = RETRIEVERS["dense-qwen3-8b-1024"](worlds[0], CONTRACT)
    assert (dense.small, dense.embedder.name) == (0, FakeEmbedder.name)


def test_the_seam_rejects_a_candidate_outside_the_eligible_set(worlds) -> None:
    class Leaky:
        name = "leaky"

        def prepare(self, manifest):
            return {}

        def rank(self, query, scopes):
            # The first Record after the As-of time in the segment that holds it.
            scope = next(scope for scope in scopes if scope.n_visible < len(scope.index.record_ids))
            return [Candidate(scope.index, scope.n_visible, 1.0)]

    with pytest.raises(RuntimeError, match="not eligible"):
        Retrieval(None, NOTHING, {"exact-bm25": lambda store, settings: Leaky()}).rank("storm", scopes(worlds, "future"))


def test_reciprocal_rank_fusion_uses_ranks_and_keeps_the_first_anchor(worlds) -> None:
    index = scopes(worlds, "now")[0].index
    a, b, c = (Candidate(index, ordinal, 0.0) for ordinal in range(3))
    fused = reciprocal_rank_fusion([[a, b], [Candidate(index, 1, 9.0, anchor=7), c]])
    assert [x.ordinal for x in fused] == [1, 0, 2]
    assert fused[0].score == pytest.approx(1 / 62 + 1 / 61) and fused[0].anchor == 7
    assert fused[1].score == pytest.approx(1 / 61) and fused[2].score == pytest.approx(1 / 62)


class Capped:
    """A Retriever's best ``depth`` and nothing else, as a dense Retriever returns its best 1,000."""

    def __init__(self, inner, depth: int) -> None:
        self.inner, self.depth, self.name = inner, depth, f"{inner.name}-top{depth}"

    def prepare(self, manifest):
        return {}

    def rank(self, query, scopes):
        return self.inner.rank(query, scopes)[:self.depth]


@pytest.mark.parametrize("extra", [0, 1, 2])
@pytest.mark.parametrize("depth", [1, 3, 8, 40])
def test_a_cut_fusion_is_the_head_of_the_uncut_one(worlds, depth, extra) -> None:
    """BM25 cut at ``depth`` fused with a list ``extra`` deeper gives, Record for Record and score
    for score, every entry of the uncut fusion that scores above what a Record below BM25's depth
    could reach, and nothing else: a Record below the depth is scored by its place in BM25's full
    order. With ``extra`` 1 or 2 some Records score exactly at or just above that bound. Across
    Sources on different Retrievers the same holds with each group's list."""
    now = scopes(worlds, "now")
    news = [scope for scope in now if scope.source_id == "forecast-news"]
    wiki = [scope for scope in now if scope.source_id == WIKI]
    query = "storm price revision wheat"
    vectors = Capped(ToyVectors(texts=texts()), depth + extra)

    def matches(scopes_):
        return ExactBM25(top_k=10**9).rank(query, scopes_)

    def head(full, bound):
        return full if bound is None else [candidate for candidate in full if candidate.score > bound]

    # One Hybrid: only BM25 can be cut, so a Record in neither list scores at most 1/(60 + depth + 1).
    full = reciprocal_rank_fusion([matches(now), vectors.rank(query, now)])
    cut = Hybrid("cut", [ExactBM25(top_k=depth), vectors]).rank(query, now)
    assert len(matches(now)) > depth
    assert listing(cut) == listing(head(full, 1 / (60 + depth + 1)))
    if extra == 0:      # lists of one depth: both lists' Records are kept, as in news-hybrid
        assert {c.record_id for c in cut} == {c.record_id for c in matches(now)[:depth] + vectors.rank(query, now)}

    # Across Sources: news on a Hybrid, wiki revisions on BM25; each group's list is cut where its
    # Retrievers stop, and a Record outside both lists scores at most the larger of their bounds.
    def registry(top_k):
        return {"exact-bm25": lambda store, settings: ExactBM25(top_k=top_k),
                "news-hybrid": lambda store, settings: Hybrid("news-hybrid", [ExactBM25(top_k=top_k), vectors])}

    settings = RetrievalSettings(retrievers={"forecast-news": "news-hybrid"})
    uncut, _ = Retrieval(None, settings, registry(10**9)).rank(query, now)
    fused, name = Retrieval(None, settings, registry(depth)).rank(query, now)
    news_list = Hybrid("news-hybrid", [ExactBM25(top_k=depth), vectors]).rank(query, news)
    news_matched = {c.record_id for c in matches(news) + vectors.rank(query, news)}
    bounds = [1 / (60 + len(found) + 1) for found, cut_ in (
        (ExactBM25(top_k=depth).rank(query, wiki), len(matches(wiki)) > depth),
        (news_list, len(news_matched) > len(news_list))) if cut_]
    assert name == "rrf(exact-bm25,news-hybrid)" and fused and bounds
    assert listing(fused) == listing(head(uncut, max(bounds)))


def test_full_order_places_every_match_as_a_full_sort_does(worlds) -> None:
    """``FullOrder.places`` gives each Record its 1-based place in the uncut BM25 order, ties
    broken by Record id, and 0 to a Record that does not match."""
    now = scopes(worlds, "now")
    for query in ("storm", "storm price", "rate filing news court"):
        terms = sorted(set(lx.tokens(query)))
        hits = [lx.collect(scope.index, scope.eligible, scope.n_visible, terms) for scope in now]
        full = lx.rank(hits, terms)
        assert len({score for _, score, _, _ in full}) < len(full)          # the order has ties
        expected = {(hits.index(item), ordinal): place for place, (_, _, item, ordinal) in enumerate(full, 1)}
        keys = [(position, int(ordinal)) for position, scope in enumerate(now) for ordinal in scope.eligible]
        assert any(key not in expected for key in keys)                    # and Records that do not match
        assert lx.search(hits, terms, 2)[2].places(keys) == [expected.get(key, 0) for key in keys]


def test_an_anchor_opens_a_match_that_shares_no_query_word(tmp_path, bm25_settings) -> None:
    """A dense match has no query word to locate; the card opens where the Retriever says."""
    body = "\n".join(f"line {i} about wheat" for i in range(40)) + "\nthe storm surge reached the coast"
    record = Record("forecast-news:a", "forecast-news", "fixture", "a", "a", None, AS_OF,
                    AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text",
                    {"title": "Coastal report", "text": body}, {}, "fixture")
    store = RecordStore(tmp_path)
    store.publish({"forecast-news": store.stage(AdapterRun("run", "forecast-news", {}, (record,)))})
    anchor = body.index("the storm surge")

    class Semantic:
        name = "semantic"

        def prepare(self, manifest):
            return {}

        def rank(self, query, scopes):
            return [Candidate(scope.index, int(o), 0.9, anchor=anchor) for scope in scopes for o in scope.eligible]

    service = ResearchService(store, settings=bm25_settings,
                              registry={"exact-bm25": lambda store, settings: Semantic()})
    from worldreset.research.models import SearchRequest
    result = service.search(SearchRequest(context={"as_of": AS_OF.isoformat()},
                                          query="hurricane flooding", source="forecast-news"))
    card = result["results"][0]
    assert card["ref"] == "forecast-news:a#L41" and "storm surge" in card["snippet"]
    assert result["receipt"]["retriever"] == "exact-bm25"
