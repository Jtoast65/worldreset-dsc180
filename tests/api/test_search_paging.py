"""Paging a search without sorting everything.

A listing (no query) is merged in time order only as far as its page; its pages must equal
a brute-force sort of every eligible Record, across Sources, month segments and Records
visible at the same instant. A cursor page reuses its search's ranking and ranks again, with
the same result, once that ranking was dropped. A query sorted by time lists every match, while
its relevance order ends at the Retrievers' depth. The view identity still ignores Records after
the As-of time and still changes on a backfill, also when the backfilled Record is on no page
shown.
"""

from __future__ import annotations

import asyncio
import random
from datetime import UTC, datetime, timedelta

import httpx

from worldreset.api.app import create_app
from worldreset.clients.http import WorldResetClient
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.research import service as service_module
from worldreset.research.lexical_index import micros, tokens
from worldreset.research.models import SearchRequest
from worldreset.research.retrieval import Candidate, ExactBM25, Hybrid, RetrievalSettings, bm25
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore

EXACT = AvailabilityEvidence("exact", "source_declared_time", "fixture")
FEB, MAR = datetime(2025, 2, 1, tzinfo=UTC), datetime(2025, 3, 1, tzinfo=UTC)
TICK = timedelta(microseconds=1)
WIKI = "fixture-wiki-revisions"          # the second Source, of tests/fixture_sources
# Few instants, so many Records become visible at the same one, within a Source and across
# Sources, including both sides of month boundaries.
INSTANTS = [datetime(2025, 1, 10, 12, tzinfo=UTC), FEB - TICK, FEB, FEB + TICK, datetime(2025, 2, 14, tzinfo=UTC),
            MAR - TICK, MAR, datetime(2025, 3, 9, 6, tzinfo=UTC), datetime(2025, 3, 20, tzinfo=UTC)]
WORDS = ["storm", "harbor", "wheat", "price", "court", "vote", "rate", "union"]


def news(key: str, when: datetime, rng: random.Random) -> Record:
    return Record(f"forecast-news:{key}", "forecast-news", "fixture", key, "source-row", None, when, EXACT, "text",
                  {"title": " ".join(rng.choices(WORDS, k=3)), "text": " ".join(rng.choices(WORDS, k=12)),
                   "publisher": rng.choice(["a.test", "b.test"]), "url": f"https://news.test/{key}"}, {}, "fixture")


def page(key: str, when: datetime, rng: random.Random) -> Record:
    """A wiki revision that is its page's only version, so the latest-version rule keeps it."""
    return Record(f"{WIKI}:{key}", WIKI, "fixture", f"page-{key}", key, 1, when, EXACT,
                  "wikitext_revision", {"page_id": 1, "revision_id": 1, "wikitext": " ".join(rng.choices(WORDS, k=12))},
                  {}, "fixture")


def world(seed: int, count: int, instants: list[datetime], prefix: str = "k") -> list[Record]:
    """Records at a few instants, with ids whose order is unrelated to their times."""
    rng = random.Random(seed)
    keys = rng.sample(range(10**6), count)
    return [(news if i % 3 else page)(f"{prefix}{keys[i]}", rng.choice(instants), rng) for i in range(count)]


def publish(store: RecordStore, records: list[Record], bases: dict | None = None, name: str = "run") -> dict:
    refs = dict(bases or {})
    for source in sorted({record.source_id for record in records}):
        refs[source] = store.stage(AdapterRun(name, source, {}, tuple(r for r in records if r.source_id == source)),
                                   base_source_version=refs.get(source))
    store.publish(refs)
    return refs


def listing_oracle(records: list[Record], as_of: datetime, source: str | None, oldest: bool,
                   since: datetime | None = None, publisher: str | None = None) -> list[str]:
    """What sorting every eligible Record gives: by visible time, then Record id."""
    eligible = [r for r in records if r.available_at <= as_of and (source is None or r.source_id == source)
                and (since is None or r.available_at >= since)
                and (publisher is None or r.payload.get("publisher") == publisher)]
    ordered = sorted(eligible, key=lambda r: ((1 if oldest else -1) * micros(r.available_at), r.record_id))
    return [r.record_id for r in ordered]


async def every_page(client: WorldResetClient, **arguments) -> tuple[list[str], list[dict]]:
    """Follow the cursor to the end; every page must report the same total."""
    responses = [await client.search(**arguments)]
    while responses[-1]["cursor"]:
        responses.append(await client.search(as_of=arguments["as_of"], cursor=responses[-1]["cursor"]))
    assert len({response["total"] for response in responses}) == 1
    return [item["id"] for response in responses for item in response["results"]], responses


def masked(response: dict) -> dict:
    """A response without its random cursor token."""
    cursor = response.get("cursor")
    return {**response, "cursor": None, "view": response["view"].replace(cursor, "<cursor>") if cursor else
            response["view"]}


def comparable(response: dict) -> dict:
    """What must not change when only later Records are published: everything but the cursor
    token, the Environment version and the list of segments read."""
    receipt = {key: value for key, value in response["receipt"].items()
               if key not in ("environment_manifest_id", "indexes")}
    return {**masked(response), "receipt": receipt}


def client_for(store: RecordStore) -> WorldResetClient:
    return WorldResetClient("http://test", "key", transport=httpx.ASGITransport(app=create_app(store, api_key="key")))


def test_listing_pages_equal_a_full_sort_and_ignore_future_appends(tmp_path):
    base = world(1, 90, INSTANTS)
    later = datetime(2025, 3, 20, tzinfo=UTC)
    store = RecordStore(tmp_path)
    refs = publish(store, base)
    as_ofs = [FEB - TICK, FEB, datetime(2025, 2, 20, tzinfo=UTC), later]
    cases = [{"source": source, "sort": sort, "limit": limit, **extra}
             for source in (None, "forecast-news") for sort in (None, "oldest") for limit in (4, 50)
             for extra in ({}, {"since": "2025-02-01"}, {"filters": {"publisher": "a.test"}})
             if source or "filters" not in extra]

    async def scenario():
        async with client_for(store) as client:
            seen = {}
            for as_of in as_ofs:
                for case in cases:
                    arguments = {key: value for key, value in case.items() if value is not None}
                    ids, responses = await every_page(client, as_of=as_of.isoformat(), **arguments)
                    since = FEB if "since" in case else None
                    publisher = case.get("filters", {}).get("publisher")
                    expected = listing_oracle(base, as_of, case["source"], case["sort"] == "oldest", since, publisher)
                    assert ids == expected and responses[0]["total"] == len(expected), (as_of, case)
                    assert len({response["receipt"]["visible_view_id"] for response in responses}) == 1
                    seen[(as_of, repr(case))] = [comparable(response) for response in responses]
            # Records after every As-of time, in the last As-of month (a new version of its
            # segment) and the next one, at instants already taken by visible Records' times + 1.
            future = world(2, 40, [later + TICK, later + timedelta(days=3), datetime(2025, 4, 2, tzinfo=UTC)], "z")
            refs_after = publish(store, future, refs, "future")
            for as_of in as_ofs:
                for case in cases:
                    arguments = {key: value for key, value in case.items() if value is not None}
                    _, responses = await every_page(client, as_of=as_of.isoformat(), **arguments)
                    assert [comparable(response) for response in responses] == seen[(as_of, repr(case))], \
                        (as_of, case)
            # A backfill on the last page: the first page is the same, the total and identity are not.
            backfill = news("backfilled", INSTANTS[0], random.Random(3))      # older than every page shown
            publish(store, [backfill], refs_after, "backfill")
            first = seen[(later, repr({"source": None, "sort": None, "limit": 4}))][0]
            again = await client.search(as_of=later.isoformat(), limit=4)
            assert [item["id"] for item in again["results"]] == [item["id"] for item in first["results"]]
            assert again["total"] == first["total"] + 1
            assert again["receipt"]["visible_view_id"] != first["receipt"]["visible_view_id"]

    asyncio.run(scenario())


def test_a_cursor_page_reuses_its_ranking_and_ranks_again_when_it_was_dropped(tmp_path, monkeypatch):
    store = RecordStore(tmp_path)
    publish(store, world(4, 60, INSTANTS))
    service = ResearchService(store)
    calls = []
    search = service.retrieval.search
    monkeypatch.setattr(service.retrieval, "search",
                        lambda *args, **kwargs: calls.append(args[0]) or search(*args, **kwargs))
    context = {"as_of": "2025-03-31T00:00:00Z"}
    first = service.search(SearchRequest(context=context, query="storm harbor", source="forecast-news", limit=3))
    second = service.search(SearchRequest(context=context, cursor=first["cursor"]))
    assert len(calls) == 1 and second["offset"] == 3                 # the page reused the ranking
    assert second["receipt"]["visible_view_id"] == first["receipt"]["visible_view_id"]
    service._rankings.clear()                                        # dropped: the page ranks again
    assert masked(service.search(SearchRequest(context=context, cursor=first["cursor"]))) == masked(second)
    assert len(calls) == 2
    service.search(SearchRequest(context=context, query="storm harbor", source="forecast-news", limit=3))
    assert len(calls) == 3                                           # a new search always ranks
    # Only the most recent searches are kept.
    monkeypatch.setattr(service_module, "RANKINGS_KEPT", 2)
    for word in ("wheat", "price", "court"):
        service.search(SearchRequest(context=context, query=word, source="forecast-news"))
    assert len(service._rankings) == 2


def test_a_query_sorted_by_time_lists_every_match_and_relevance_ends_at_the_depth(tmp_path, monkeypatch):
    """With a depth of 5: "newest" lists every Record holding a query word, newest first, as an
    uncut ranking did; relevance shows the 5 best, its last page says where they end, and both
    count every match."""
    monkeypatch.setattr(bm25, "TOP_K", 5)
    records = world(5, 60, INSTANTS)
    store = RecordStore(tmp_path)
    publish(store, records)
    as_of = "2025-03-31T00:00:00Z"
    matching = [r for r in records if r.source_id == "forecast-news"
                and "storm" in tokens(r.payload["title"] + " " + r.payload["text"])]
    expected = [r.record_id for r in sorted(matching, key=lambda r: (-micros(r.available_at), r.record_id))]
    assert len(expected) > 10

    async def scenario():
        async with client_for(store) as client:
            ids, responses = await every_page(client, as_of=as_of, query="storm", source="forecast-news",
                                              sort="newest", limit=4)
            assert ids == expected and responses[0]["total"] == len(expected)
            assert "ranked" not in responses[0] and responses[0]["results"][0]["id"] == expected[0]
            ids, responses = await every_page(client, as_of=as_of, query="storm", source="forecast-news", limit=3)
            assert len(ids) == 5 and [response["ranked"] for response in responses] == [5, 5]
            assert responses[0]["total"] == len(expected)
            assert responses[-1]["view"].endswith(f"(the 5 best of {len(expected)} matches end here; narrow the "
                                                  'query, or sort "newest" or "oldest" to list every match)')
            assert "matches end here" not in responses[0]["view"]

    asyncio.run(scenario())


class Pinned:
    """A stand-in dense part: the eligible Records in id order, nine of them, the ninth swapped
    for the tenth in the second variant, as another embedding of the query might do."""

    name = "pinned"

    def __init__(self, swap: bool) -> None:
        self.swap = swap

    def prepare(self, manifest):
        return {}

    def rank(self, query, scopes):
        ordered = sorted((scope.index.record_ids[o], scope, int(o)) for scope in scopes for o in scope.eligible)
        chosen = ordered[:8] + [ordered[9 if self.swap else 8]]
        return [Candidate(scope.index, o, 1.0 - i / 100) for i, (_, scope, o) in enumerate(chosen)]


def test_the_identity_covers_what_a_fusion_returned_but_could_not_keep(tmp_path):
    """Across Sources, the fused list stops where a Record below BM25's depth could come next;
    a dense Record ranked after that still counts among the matches. Two searches that differ only
    there have the same first page and different identities."""
    store = RecordStore(tmp_path)
    publish(store, world(6, 60, INSTANTS))
    request = SearchRequest(context={"as_of": "2025-03-31T00:00:00Z"}, query="storm harbor")
    responses = []
    for swap in (False, True):
        service = ResearchService(store, settings=RetrievalSettings(retrievers={"forecast-news": "news-hybrid"}),
                                  registry={"exact-bm25": lambda store, settings: ExactBM25(top_k=3),
                                            "news-hybrid": lambda store, settings, swap=swap: Hybrid(
                                                "news-hybrid", [ExactBM25(top_k=3), Pinned(swap)])})
        responses.append(service.search(request))
    first, second = responses
    assert first["receipt"]["retriever"] == "rrf(exact-bm25,news-hybrid)"
    assert first["results"] == second["results"] and first["ranked"] < first["total"]
    assert first["receipt"]["visible_view_id"] != second["receipt"]["visible_view_id"]


def test_a_cursor_page_never_takes_another_search_s_ranking(tmp_path):
    """The kept ranking is keyed by everything that shapes it: a search that differs only in a
    filter, since, until, versions or the As-of time must not serve another's cursor page."""
    rng = random.Random(7)
    records = world(7, 60, INSTANTS)
    # Two versions of a few wiki pages, so versions="all" ranks other Records than the default.
    records += [Record(f"{WIKI}:v{i}", WIKI, "fixture", f"page-k{i}", f"v{i}", 2,
                       INSTANTS[i % len(INSTANTS)], EXACT, "wikitext_revision",
                       {"page_id": 1, "revision_id": 2, "wikitext": "storm storm harbor " + " ".join(rng.choices(WORDS, k=5))},
                       {}, "fixture") for i in range(8)]
    records += [Record(f"{WIKI}:w{i}", WIKI, "fixture", f"page-k{i}", f"w{i}", 1,
                       INSTANTS[0], EXACT, "wikitext_revision",
                       {"page_id": 1, "revision_id": 1, "wikitext": "storm " * 9}, {}, "fixture") for i in range(8)]
    store = RecordStore(tmp_path)
    publish(store, records)
    base = {"context": {"as_of": "2025-03-31T00:00:00Z"}, "query": "storm harbor", "limit": 3}
    variants = [({"source": "forecast-news"}, {"filters": {"publisher": "a.test"}}),
                ({"source": "forecast-news"}, {"since": "2025-02-01"}),
                ({"source": "forecast-news"}, {"until": "2025-02-14"}),
                ({"source": WIKI}, {"versions": "all"}),
                ({"source": "forecast-news"}, {"context": {"as_of": "2025-02-15T00:00:00Z"}})]
    for common, change in variants:
        service = ResearchService(store)
        first = service.search(SearchRequest(**{**base, **common}))
        service.search(SearchRequest(**{**base, **common, **change}))
        page = service.search(SearchRequest(context=base["context"], cursor=first["cursor"]))
        service._rankings.clear()
        assert masked(service.search(SearchRequest(context=base["context"], cursor=first["cursor"]))) == \
            masked(page), change
