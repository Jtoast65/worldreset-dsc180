"""The lexical index must equal a brute-force scan, and future-only appends change nothing.

The oracle below is deliberately naive: it re-tokenizes every visible Record and
computes BM25 with plain Python floats, picking "latest" versions by comparing native
orders among visible Records only. The service (one index per month segment + numpy) must
return the same IDs, order, bit-identical scores, totals and version labels, whatever
months the Records and the As-of time fall in. The corpora are Records of fixture Sources
(tests/fixture_sources): wiki revisions, and filings whose titles carry company names.
"""

from __future__ import annotations

import asyncio
import json
import math
import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx

from worldreset.adapters.registry import specs
from worldreset.api.app import create_app
from worldreset.clients.http import WorldResetClient
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.research import base_index
from worldreset.research import lexical_index as lx
from worldreset.research import version_groups as vg
from worldreset.research.lexical_index import tokens
from worldreset.research.models import DateContext, SearchRequest
from worldreset.research.projection import project, search_text
from worldreset.research.retrieval import bm25
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore, month_of

START = datetime(2025, 1, 1, tzinfo=UTC)
WIKI, FILINGS = "fixture-wiki-revisions", "fixture-amended-filing"
TICK = timedelta(microseconds=1)
WORDS = [f"w{i}" for i in range(400)] + ["election", "tesla", "helene", "Díaz-Canel", "2025", "q3"]
QUERIES = ["election", "Tesla 2025 q3", "helene w1", "díaz-canel", "w5 w17 w399", "absent"]


def corpus(seed: int, count: int, start: datetime, days: int, prefix: str) -> list[Record]:
    rng = random.Random(seed)
    weights = [1 / (i + 1) for i in range(len(WORDS))]
    records = []
    for i in range(count):
        when = start + timedelta(seconds=rng.randrange(days * 86_400))
        if rng.random() < 0.3:                       # many ties at day boundaries
            when = when.replace(hour=0, minute=0, second=0)
        group = f"g{rng.randrange(count // 3)}"      # several versions per business object
        records.append(Record(
            f"{WIKI}:{prefix}{i}", WIKI, "fixture", group, f"{prefix}{i}",
            rng.randrange(1, 6), when,
            AvailabilityEvidence("exact", "source_declared_time", "fixture"), "wikitext_revision",
            {"page_id": rng.randrange(1, 4), "revision_id": i,
             "wikitext": " ".join(rng.choices(WORDS, weights, k=rng.randint(5, 60)))},
            {"fixture": True}, "fixture"))
    return records


def oracle(records: list[Record], query: str, as_of: datetime, page_id: int | None, latest: bool):
    visible = [r for r in records if r.available_at <= as_of]
    if latest:
        best: dict[str, Record] = {}
        for r in visible:
            group = [o for o in visible if o.logical_key == r.logical_key]
            top = max(o.native_order for o in group)
            if r.native_order == top:                  # ties keep every top version
                best[r.record_id] = r
        visible = list(best.values())
    if page_id is not None:
        visible = [r for r in visible if r.payload["page_id"] == page_id]
    terms = sorted(set(tokens(query)))
    docs = {r.record_id: tokens(search_text(r, project(r))) for r in visible}
    n = len(visible)
    average = sum(len(words) for words in docs.values()) / n if n else 0
    df = {t: sum(t in words for words in docs.values()) for t in terms}
    scored = []
    for r in visible:
        words, score = docs[r.record_id], 0.0
        for t in terms:
            tf = words.count(t)
            if tf:
                score += math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) * tf * 2.2 / (
                    tf + 1.2 * (0.25 + 0.75 * len(words) / average))
        if score > 0:
            scored.append((r.record_id, score))
    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored


def relation_oracle(records: list[Record], record: Record, as_of: datetime) -> str | None:
    """The version label of a visible Record, from the visible versions of its business object."""
    versions = sorted((r for r in records if r.logical_key == record.logical_key and r.available_at <= as_of),
                      key=lambda r: (r.available_at, r.record_id))
    if len(versions) <= 1:
        return None
    top = max(r.native_order for r in versions)
    current = [r for r in versions if r.native_order == top]
    if len(current) > 1:
        return f"one of {len(versions)} visible versions, no single latest"
    if record in current:
        return f"latest of {len(versions)} visible versions"
    return f"superseded by {current[0].record_id}"


def client_for(store: RecordStore) -> WorldResetClient:
    return WorldResetClient("http://test", "key", transport=httpx.ASGITransport(app=create_app(store, api_key="key")))


async def checked(client, records: list[Record], query: str, as_of: datetime, page: int | None, versions: str,
                  depth: int | None = None):
    """One search, checked against the oracles; returns what a later run must reproduce. With
    ``depth``, exact BM25 ranks only the head of the oracle's order; ``total`` still counts
    every match, and ``ranked`` says how many a relevance cursor pages through."""
    response = await client.search(as_of=as_of.isoformat(), query=query, source=WIKI,
                                   versions=versions, filters={"page_id": page} if page else None, limit=50)
    matches = oracle(records, query, as_of, page, versions == "latest")
    expected = matches[:depth]
    rows = [(item["id"], item["score"]) for item in response["results"]]
    assert rows == expected[:50] and response["total"] == len(matches), (query, as_of, page, versions)
    assert response.get("ranked") == (len(expected) if len(expected) < len(matches) else None)
    by_id = {r.record_id: r for r in records}
    assert [item["relation"] for item in response["results"]] == [
        relation_oracle(records, by_id[item["id"]], as_of) for item in response["results"]]
    view = response["view"]
    if response["cursor"]:                             # opaque tokens differ on every call
        view = view.replace(response["cursor"], "<cursor>")
    return rows, response["total"], view, response["receipt"]["visible_view_id"]


def test_index_equals_scan_oracle_and_ignores_future_appends(tmp_path):
    async def scenario():
        base = corpus(7, 300, START, 300, "a")         # ten month segments
        future = corpus(8, 80, START + timedelta(days=400), 100, "z")
        for item in future:                            # pile future text onto query terms
            item.payload["wikitext"] += " election tesla helene w1 w2 w3"
        store = RecordStore(tmp_path)
        ref = store.stage(AdapterRun("base", WIKI, {}, tuple(base)))
        store.publish({WIKI: ref})
        ordered = sorted(base, key=lambda r: r.available_at)
        instants = [START + timedelta(days=30), ordered[150].available_at - TICK,
                    ordered[150].available_at, START + timedelta(days=301)]
        cases = [(q, t, p, v) for q in QUERIES for t in instants for p in (None, 2) for v in ("latest", "all")]
        async with client_for(store) as client:
            first = {case: await checked(client, base, *case) for case in cases}
            store.publish({WIKI: store.stage(AdapterRun("future", WIKI, {}, tuple(future)),
                                                       base_source_version=ref)})
            for case, before in first.items():
                assert await checked(client, base, *case) == before, case

    asyncio.run(scenario())


def test_a_ranking_cut_at_its_depth_is_the_head_of_the_oracle_order(tmp_path, monkeypatch):
    """Exact BM25 ranks the first TOP_K Records of the full order and nothing else:
    relevance pages end with them and say so, totals still count every match, and of the Records
    tied at the cut those with the smallest ids are kept. Later Records, even ones that would tie
    at the cut with smaller ids, change nothing; every visible Record still counts in the
    statistics, so a backfill the search does not match changes the view identity although the
    results stay the same."""
    monkeypatch.setattr(bm25, "TOP_K", 7)

    def zeppelin(key: str, text: str, when: datetime) -> Record:
        return Record(f"{WIKI}:{key}", WIKI, "fixture", key, key, 1, when,
                      AvailabilityEvidence("exact", "source_declared_time", "fixture"), "wikitext_revision",
                      {"page_id": 2, "revision_id": 0, "wikitext": text}, {"fixture": True}, "fixture")

    async def scenario():
        base = corpus(7, 300, START, 300, "a")
        # Three Records score above twelve that tie: a cut at 7 keeps four of the twelve, the
        # smallest ids ("tie10" sorts before "tie2"), whatever order they became visible in.
        base += [zeppelin(f"high{i}", "zeppelin zeppelin w1", START + timedelta(days=3 + i)) for i in range(3)]
        base += [zeppelin(f"tie{i}", "zeppelin w1 w2", START + timedelta(days=40 - i)) for i in range(12)]
        as_of = START + timedelta(days=301)
        future = [zeppelin(f"tie0{i}", "zeppelin w1 w2", as_of + timedelta(days=1 + i)) for i in range(5)]
        future += corpus(8, 40, as_of + TICK, 60, "z")
        store = RecordStore(tmp_path)
        ref = store.stage(AdapterRun("base", WIKI, {}, tuple(base)))
        store.publish({WIKI: ref})
        cases = [(q, t, p, "all") for q in ("zeppelin", *QUERIES) for t in (START + timedelta(days=45), as_of)
                 for p in (None, 2)]
        async with client_for(store) as client:
            first = {case: await checked(client, base, *case, depth=7) for case in cases}
            cut = oracle(base, "zeppelin", as_of, None, False)
            assert len(cut) == 15 and [record_id for record_id, _ in cut[:7]] == [
                *(f"{WIKI}:high{i}" for i in range(3)), *(f"{WIKI}:tie{i}" for i in (0, 1, 10, 11))]
            # Cursor pages follow the cut list and end with it, saying so.
            paged, response = [], await client.search(as_of=as_of.isoformat(), query="zeppelin",
                                                      source=WIKI, versions="all", limit=3)
            while True:
                paged += [item["id"] for item in response["results"]]
                assert (response["total"], response["ranked"]) == (15, 7)
                if not response["cursor"]:
                    break
                response = await client.search(as_of=as_of.isoformat(), cursor=response["cursor"])
            assert paged == [record_id for record_id, _ in cut[:7]]
            assert response["view"].endswith('(the 7 best of 15 matches end here; narrow the query, or sort "newest" '
                                             'or "oldest" to list every match)')
            future_ref = store.stage(AdapterRun("future", WIKI, {}, tuple(future)), base_source_version=ref)
            store.publish({WIKI: future_ref})
            for case, before in first.items():
                assert await checked(client, base, *case, depth=7) == before, case
            # A visible page_id 3 Record matches no search filtered to page 2: the same results
            # (the view's count of visible Records changes), another identity.
            unmatched = replace(zeppelin("unmatched", "zeppelin w1 w2", START + timedelta(days=50)),
                                payload={"page_id": 3, "revision_id": 0, "wikitext": "zeppelin w1 w2"})
            store.publish({WIKI: store.stage(AdapterRun("backfill", WIKI, {}, (unmatched,)),
                                                       base_source_version=future_ref)})
            case = ("zeppelin", as_of, 2, "all")
            again = await checked(client, [*base, unmatched], *case, depth=7)
            assert again[:2] == first[case][:2] and again[3] != first[case][3]

    asyncio.run(scenario())


def test_oracle_holds_at_month_boundaries_and_ignores_appends_inside_the_as_of_month(tmp_path):
    """The As-of month's segment is cut at the As-of time. A later Record in that same month
    makes a new version of the segment, which the search then loads; nothing may change."""
    months = [datetime(2025, month, 1, tzinfo=UTC) for month in (2, 3, 4, 5)]
    base = corpus(21, 240, START, 150, "m")            # January to May; versions cross months
    for i, edge in enumerate(months):                  # Records on both sides of each boundary
        for j, when in enumerate((edge - TICK, edge, edge + TICK)):
            base.append(replace(base[3 * i + j], record_id=f"{WIKI}:edge{i}{j}", vintage_key=f"e{i}{j}",
                                available_at=when, native_order=1 + (i + j) % 5))
    instants = [months[0] - TICK, months[1], months[1] + timedelta(days=12, hours=5), months[3] + TICK]
    backfilled = False
    for number, as_of in enumerate(instants):
        async def scenario(number=number, as_of=as_of):
            nonlocal backfilled
            store = RecordStore(tmp_path / str(number))
            ref = store.stage(AdapterRun("base", WIKI, {}, tuple(base)))
            store.publish({WIKI: ref})
            cases = [(q, as_of, p, v) for q in QUERIES for p in (None, 2) for v in ("latest", "all")]
            # Later Records right after the As-of time: newer versions of visible business objects
            # (native order 9) whose text piles onto every query term.
            later = [replace(base[k], record_id=f"{WIKI}:later{k}", vintage_key=f"l{k}", native_order=9,
                             available_at=as_of + step, payload={**base[k].payload, "wikitext": " ".join(WORDS)})
                     for k, step in enumerate((TICK, timedelta(hours=1), timedelta(days=20)))]
            async with client_for(store) as client:
                before = {case: await checked(client, base, *case) for case in cases}
                after_ref = store.stage(AdapterRun("later", WIKI, {}, tuple(later)), base_source_version=ref)
                store.publish({WIKI: after_ref})
                old, new = (store.source_version(item).segments for item in (ref, after_ref))
                if month_of(as_of + TICK) == month_of(as_of):
                    # The As-of month really holds a new segment version now.
                    assert {s.month: s.digest for s in old}[month_of(as_of)] != \
                        {s.month: s.digest for s in new}[month_of(as_of)]
                for case, earlier in before.items():
                    assert await checked(client, base, *case) == earlier, case
                if number == 2:
                    # A backfill into an earlier, fully visible month changes results and identity.
                    added = replace(base[0], record_id=f"{WIKI}:backfill", vintage_key="b",
                                    available_at=months[0] + timedelta(days=3), native_order=7,
                                    payload={**base[0].payload, "wikitext": "election election tesla"})
                    store.publish({WIKI: store.stage(
                        AdapterRun("backfill", WIKI, {}, (added,)), base_source_version=after_ref)})
                    case = ("election", as_of, None, "latest")
                    changed = await checked(client, [*base, *later, added], *case)
                    assert changed[3] != before[case][3]
                    backfilled = True

        asyncio.run(scenario())
    assert backfilled


def test_persisted_indexes_are_used_and_reused_only_with_a_matching_fingerprint(tmp_path, monkeypatch):
    store = RecordStore(tmp_path)
    records = corpus(3, 20, START, 45, "p")            # two month segments
    store.publish({WIKI: store.stage(AdapterRun("p", WIKI, {}, tuple(records)))})
    manifest = store.resolve()
    segments = store.source_version(manifest.sources[WIKI]).segments
    assert [segment.month for segment in segments] == ["2025-01", "2025-02"]

    def summary(report):
        return report["built"], report["reused"], report["groups"]["status"]

    assert summary(base_index.persist_environment(store, manifest)[WIKI]) == (2, 0, "built")
    assert summary(base_index.persist_environment(store, manifest)[WIKI]) == (0, 2, "reused")
    request = SearchRequest(context=DateContext(as_of=START + timedelta(days=46)), query="w1",
                            source=WIKI)
    expected = ResearchService(store).search(request)
    assert expected["receipt"]["indexes"] == {WIKI: [f"{s.month}:{s.digest}" for s in segments]}
    assert expected["receipt"]["index_version"] == lx.INDEX_VERSION

    # With everything persisted, a service loads indexes and builds none itself.
    def never(*args, **kwargs):
        raise AssertionError("built an index that publication had persisted")

    with monkeypatch.context() as patched:
        patched.setattr(lx, "build", never)
        patched.setattr(vg, "build", never)
        assert ResearchService(store).search(request)["results"] == expected["results"]

    # An index built under another projection, tokenizer or catalog is stale: never reused.
    meta_path = lx.segment_dir(store.root, segments[0].identity) / "meta.json"
    meta = json.loads(meta_path.read_text())
    meta["fingerprint"] = "stale"
    meta_path.write_text(json.dumps(meta))
    assert lx.load(store.root, segments[0].identity) is None
    rebuilt = ResearchService(store).search(request)            # built in memory, same answer
    assert rebuilt["results"] == expected["results"] and rebuilt["receipt"] == expected["receipt"]
    report = base_index.persist_environment(store, manifest)[WIKI]
    assert [entry["status"] for entry in report["segments"]] == ["built", "reused"]
    assert lx.load(store.root, segments[0].identity) is not None


def test_index_equals_scan_oracle_on_filings_with_company_names_and_tables(tmp_path):
    """Titles now carry company names and bodies render table rows: still bit-exact."""
    async def scenario():
        rng = random.Random(11)
        names = ["Tesla, Inc.", "Example Robotics Corp.", "Ford Motor Co"]
        records = []
        for i in range(60):
            company = names[i % 3]
            rows = "".join(f"<tr><td>{rng.choice(WORDS)} revenues</td><td>$</td><td>{rng.randrange(1, 99)},"
                           f"{rng.randrange(100, 999)}</td><td>(4</td><td>)</td><td>%</td></tr>"
                           for _ in range(rng.randint(1, 6)))
            html = (f"<p>{' '.join(rng.choices(WORDS, k=20))}</p><table><tr><td></td><td>2025</td>"
                    f"<td>2024</td></tr>{rows}</table><div>ITEM 7. MD&amp;A</div><p>total revenues</p>")
            records.append(Record(
                f"{FILINGS}:{i}:{i:06d}", FILINGS, "fixture", f"{i % 20}:10-K:2025-12-31", f"{i:06d}",
                f"2026-01-{1 + i % 28:02d}:{i:06d}", START + timedelta(days=i * 7),
                AvailabilityEvidence("exact", "source_declared_time", "fixture"), "primary_filing_html",
                {"cik": i % 20, "company": company, "accession": f"{i:06d}", "form": "10-K/A" if i % 4 else "10-K",
                 "report_period_end": "2025-12-31", "amendment_of": None, "primary_html": html},
                {"fixture": True}, "fixture"))
        store = RecordStore(tmp_path)
        store.publish({FILINGS: store.stage(AdapterRun("filings", FILINGS, {}, tuple(records)))})
        async with client_for(store) as client:
            for query in ("tesla revenues", "robotics 2025 total", "ford w3 w7", "inc"):
                for as_of in (START + timedelta(days=100), START + timedelta(days=500)):
                    response = await client.search(as_of=as_of.isoformat(), query=query, source=FILINGS,
                                                   limit=50)
                    expected = oracle([r for r in records], query, as_of, None, False)
                    assert [(item["id"], item["score"]) for item in response["results"]] == expected[:50]
                    assert response["total"] == len(expected), (query, as_of)

    asyncio.run(scenario())


def test_a_new_title_or_shape_of_one_source_rebuilds_only_its_indexes(tmp_path, monkeypatch):
    """An index's fingerprint holds its Source's projection identity: a new title
    function or payload shape makes that Source's stored indexes stale (ranking on the old title
    words while cards show the new title) and leaves every other Source's in use."""
    store = RecordStore(tmp_path)
    articles = [Record(f"forecast-news:a{i}", "forecast-news", "fixture", f"a{i}", "source-row", None,
                       START + timedelta(days=i), AvailabilityEvidence("exact", "source_declared_time", "fixture"),
                       "text", {"title": f"Article {i}", "text": "Storm over the harbor.",
                                "url": f"https://example.test/{i}"}, {"fixture": True}, "fixture")
                for i in range(3)]
    runs = {WIKI: corpus(4, 12, START, 20, "t"), "forecast-news": articles}
    manifest = store.publish({source: store.stage(AdapterRun("t", source, {}, tuple(records)))
                              for source, records in runs.items()})

    def built() -> dict[str, int]:
        return {source: report["built"] for source, report in
                base_index.persist_environment(store, manifest).items()}

    assert built() == {"forecast-news": 1, WIKI: 1}
    assert built() == {"forecast-news": 0, WIKI: 0}
    wiki, news = specs()[WIKI], specs()["forecast-news"]
    monkeypatch.setitem(specs(), WIKI, replace(wiki, title=lambda record: "Encyclopedia page"))
    assert built() == {"forecast-news": 0, WIKI: 1}
    [segment] = store.source_version(manifest.sources[WIKI]).segments
    title_words = {lx.tokens(search_text(record, project(record)))[0] for record in runs[WIKI]}
    assert title_words == {"encyclopedia"} and "encyclopedia" in lx.load(store.root, segment.identity).vocab
    monkeypatch.setitem(specs(), "forecast-news",
                        replace(news, shape=replace(news.shape, url_fields=("provenance.url",))))
    assert built() == {"forecast-news": 1, WIKI: 0}
