"""Behavioral contracts for the agent research Tools: sources, search and read.

Each scenario runs the real FastAPI app in-process (httpx.ASGITransport) and, where
the model-facing behaviour matters, the real MCP SDK client. Besides news, the Sources are
fixture Sources (tests/fixture_sources) that make the declarations each scenario reads.
"""

from __future__ import annotations

import asyncio
import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from mcp import Client

from worldreset.adapters.registry import specs
from worldreset.api.app import create_app
from worldreset.clients.http import WorldResetClient, WorldResetHTTPError
from worldreset.clients.mcp import RECEIPT_KEY, create_mcp_server
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Gap, Record
from worldreset.research.lexical_index import tokens
from worldreset.research.projection import project, search_text
from worldreset.storage.record_store import RecordStore

GATE = datetime(2025, 1, 15, tzinfo=UTC)
AS_OF = GATE.isoformat()
VINTAGES, SURVEYS, REPORTS = "fixture-vintaged-table", "fixture-survey-distribution", "fixture-narrative-table"
FILINGS, ADVISORIES, CANDLES = "fixture-amended-filing", "fixture-image-advisory", "fixture-candles"


def record(source: str, key: str, payload: dict, *, when=GATE, order=1,
           logical: str | None = None, kind="document") -> Record:
    """A Record with its public URL where its Source's payload shape declares one (unless the
    payload already names it), beside the capture URL in its provenance."""
    provenance = {"url": "https://source.example/evidence"}
    declared, url = specs()[source].shape.url_fields[0], f"https://source.example/{key}"
    if declared.startswith("provenance."):
        provenance[declared.removeprefix("provenance.")] = url
    else:
        payload = {declared: url, **payload}
    return Record(f"{source}:{key}", source, "fixture", logical or key, key, order, when,
                  AvailabilityEvidence("exact", "source_declared_time", "trusted:later-audit"),
                  kind, payload, provenance, "fixture")


def publish(store, records, *, bases=None, name="run"):
    refs = dict(bases or {})
    for source in sorted({item.source_id for item in records}):
        refs[source] = store.stage(AdapterRun(name, source, {}, tuple(
            item for item in records if item.source_id == source),
            (Gap(source, "trusted-future-gap", "future-only-gap"),)),
            base_source_version=refs.get(source))
    return refs, store.publish(refs)


def client_for(store) -> WorldResetClient:
    return WorldResetClient("http://test", "key", transport=httpx.ASGITransport(
        app=create_app(store, api_key="key")))


def model_view(response: dict) -> str:
    """What the model reads, with the opaque cursor token masked."""
    cursor = response.get("cursor")
    return response["view"].replace(cursor, "<cursor>") if cursor else response["view"]


def test_future_only_append_leaves_every_model_view_unchanged(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        old = [record("forecast-news", "a", {"title": "Alpha economy", "text": "alpha alpha beta"}),
               record("forecast-news", "b", {"title": "Beta", "text": "alpha beta gamma"}),
               record("forecast-news", "c", {"title": "Other", "text": "gamma delta"})]
        refs, head = publish(store, old)
        async with client_for(store) as client:
            before = {
                "sources": await client.sources(as_of=AS_OF),
                "search": await client.search(as_of=AS_OF, query="alpha", source="forecast-news", limit=1),
                "read": await client.read(as_of=AS_OF, ref=old[0].record_id),
                "empty": await client.search(as_of=AS_OF, source=SURVEYS),
            }
            repeated = await client.search(as_of=AS_OF, query="alpha", source="forecast-news", limit=1)
            assert model_view(repeated) == model_view(before["search"])
            assert before["empty"]["total"] == 0
            assert "not evidence that such data does not exist" in before["empty"]["view"]

            hidden = record(SURVEYS, "hidden", {"target_year": 2031}, when=GATE + timedelta(days=1))
            future = [record("forecast-news", f"future-{i}", {"text": "alpha " * 300},
                             when=GATE + timedelta(days=1)) for i in range(100)] + [hidden]
            refs, _ = publish(store, future, bases=refs, name="append")
            after = {
                "sources": await client.sources(as_of=AS_OF),
                "search": await client.search(as_of=AS_OF, query="alpha", source="forecast-news", limit=1),
                "read": await client.read(as_of=AS_OF, ref=old[0].record_id),
                "empty": await client.search(as_of=AS_OF, source=SURVEYS),
            }
            for name, earlier in before.items():
                assert model_view(after[name]) == model_view(earlier), name
                assert after[name]["receipt"]["visible_view_id"] == earlier["receipt"]["visible_view_id"]

            # A valid historical backfill changes new searches; an old cursor stays pinned.
            publish(store, [record("forecast-news", "backfill", {"text": "alpha"})], bases=refs, name="backfill")
            assert (await client.search(as_of=AS_OF, source="forecast-news"))["total"] == 4
            page2 = await client.search(as_of=AS_OF, cursor=before["search"]["cursor"])
            assert page2["receipt"]["environment_manifest_id"] == head.environment_version
            assert page2["total"] == 2 and page2["cursor"] is None
            with pytest.raises(WorldResetHTTPError) as mismatch:
                await client.search(as_of=AS_OF, cursor=before["search"]["cursor"], limit=20)
            assert mismatch.value.code == "cursor_query_mismatch"
            assert mismatch.value.retry == {"tool": "search", "arguments": {"cursor": before["search"]["cursor"]}}

            # A future ID and an unknown ID give the same error, apart from echoing the input.
            views = []
            for identifier in (hidden.record_id, f"{SURVEYS}:unknown"):
                with pytest.raises(WorldResetHTTPError) as failure:
                    await client.read(as_of=AS_OF, ref=identifier)
                assert failure.value.status_code == 404 and failure.value.code == "not_found"
                views.append(failure.value.view.replace(identifier, "<id>"))
            assert views[0] == views[1]

    asyncio.run(scenario())


def test_bm25_matches_reference_and_filters_before_statistics(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        selected = [record("forecast-news", "a", {"text": "apple apple pear", "publisher": "A"}),
                    record("forecast-news", "b", {"text": "apple orange", "publisher": "A"}),
                    record("forecast-news", "c", {"text": "pear orange", "publisher": "A"})]
        ignored = record("forecast-news", "d", {"text": "apple " * 1000, "publisher": "B"})
        publish(store, selected + [ignored])
        async with client_for(store) as client:
            result = await client.search(as_of=AS_OF, query="apple", source="forecast-news",
                                         filters={"publisher": "a"})     # case-normalised
            docs = [tokens(search_text(item, project(item))) for item in selected]
            average = sum(map(len, docs)) / len(docs)
            expected = {}
            for item, doc in zip(selected, docs, strict=True):
                tf = doc.count("apple")
                if tf:
                    expected[item.record_id] = math.log(1 + (3 - 2 + .5) / (2 + .5)) * tf * 2.2 / (
                        tf + 1.2 * (.25 + .75 * len(doc) / average))
            assert result["total"] == 2
            assert {item["id"]: item["score"] for item in result["results"]} == expected
            assert result["receipt"]["retriever"] == "exact-bm25"
            assert "score" not in result["view"]          # the model reads order, not scores
            # A visible non-match changes corpus statistics, hence scores and the view identity.
            head = store.resolve()
            publish(store, [record("forecast-news", "nonmatch", {"text": "pear", "publisher": "A"})],
                    bases=head.sources, name="nonmatch-backfill")
            changed = await client.search(as_of=AS_OF, query="apple", source="forecast-news",
                                          filters={"publisher": "A"})
            assert changed["receipt"]["visible_view_id"] != result["receipt"]["visible_view_id"]
            assert changed["results"][0]["score"] != result["results"][0]["score"]

    asyncio.run(scenario())


def test_versions_tables_values_and_natural_filters(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        # Arrival order is the reverse of native order; v3 is one microsecond in the future.
        original = record(VINTAGES, "v1", {"series": "NOUTPUT", "observed_period": "2024:Q3",
                          "vintage_month": "2024-11", "value": 1.5, "unit": "USD"}, logical="NOUTPUT:2024:Q3")
        revised = record(VINTAGES, "v2", {"series": "NOUTPUT", "observed_period": "2024:Q3",
                         "vintage_month": "2024-12", "value": 2.5, "unit": "USD"},
                         when=GATE - timedelta(days=1), logical="NOUTPUT:2024:Q3", order=2)
        future = replace(revised, record_id=f"{VINTAGES}:v3", vintage_key="v3", native_order=3,
                         payload={**revised.payload, "vintage_month": "2025-01", "value": 9.9},
                         available_at=GATE + timedelta(microseconds=1))
        buckets = [{"source_range": f"bin{i}", "probability_percent": 10.0} for i in range(10)]
        vector = record(SURVEYS, "2024Q1", {"target_year": 2025, "survey_release": "2024:Q1",
                        "unit": "percent", "buckets": buckets}, kind="probability_distribution")
        cells = [{"measure": f"measure-{i}", "value": i, "unit": "million tonnes"} for i in range(3)]
        report = record(REPORTS, "2024-05", {"edition": "2024-05", "version": "original",
                        "narrative_section": {"heading": "WHEAT", "text": "Source statement.",
                                              "linked_table_id": "sr08"},
                        "table": {"id": "sr08", "unit": "million tonnes", "cells": cells}})
        publish(store, [original, revised, future, vector, report])
        async with client_for(store) as client:
            latest = await client.search(as_of=AS_OF, source=VINTAGES,
                                         filters={"observed_period": "2024Q3"})      # natural spelling
            assert latest["form"] == "table" and latest["rows"] == [["2024:Q3", "2024-12", 2.5]]
            assert latest["constants"]["visible"] == "2025-01-14 00:00Z"           # one shared time, stated once
            assert "period | vintage | value\n" in latest["view"]
            history = await client.search(as_of=AS_OF, source=VINTAGES, versions="all")
            assert [row[1] for row in history["rows"]] == ["2024-11", "2024-12"]   # v3 is not visible
            assert history["columns"][-1] == "visible"                                 # times differ per row
            superseded = await client.read(as_of=AS_OF, ref=original.record_id)
            assert superseded["relation"] == f"superseded by {revised.record_id}"
            assert superseded["values"]["value"] == 1.5
            distribution = await client.search(as_of=AS_OF, source=SURVEYS, filters={"target_year": "2025"})
            assert distribution["rows"][0][2] == buckets
            assert "bin0: 10.0" in distribution["view"]
            values = await client.read(as_of=AS_OF, ref=vector.record_id)
            assert values["values"]["buckets"] == buckets and "values (complete):" in values["view"]
            reports = await client.search(as_of=AS_OF, source=REPORTS)
            assert reports["results"][0]["values"].startswith("measure-0 0 million tonnes")
            narrative = await client.read(as_of=AS_OF, ref=report.record_id)
            assert narrative["content"][1][1] == "Source statement." and narrative["values"]["table"]["cells"] == cells
            for bad, code in [({"target_year": "next year"}, "invalid_filter"),
                              ({"publisher": "x"}, "invalid_filter")]:
                with pytest.raises(WorldResetHTTPError) as failure:
                    await client.search(as_of=AS_OF, source=SURVEYS, filters=bad)
                assert failure.value.code == code
            with pytest.raises(WorldResetHTTPError) as unknown:
                await client.search(as_of=AS_OF, source="no-such-source")
            assert unknown.value.code == "unknown_source" and SURVEYS in str(unknown.value)
            empty = await client.search(as_of=AS_OF, source=VINTAGES, filters={"observed_period": "2023Q1"})
            assert empty["hints"] == {"observed_period": ["2024:Q3"]}

    asyncio.run(scenario())


def test_filing_snippets_anchor_reads_and_hidden_html(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        body = "Exact business narrative 12.34 million. " * 300
        html = ("<html><head><style>hidden-style</style></head><body>"
                "<ix:hidden>hidden-facts</ix:hidden><div style='display:none'>private</div>"
                "<p>EXPLANATORY NOTE</p><p>" + body + "</p>"
                "<div>Item 9A. Controls and Procedures</div><p>Material weakness.</p>"
                "<p>" + "Filler sentence about operations. " * 40 + "Total revenues 2025: 94,827 million.</p>"
                "<table><tr><th>Measure</th><th>2024</th></tr><tr><td>Revenue</td><td>1,234</td></tr></table></body></html>")
        filing = record(FILINGS, "accession", {"cik": 1, "form": "10-K/A", "accession": "accession",
                        "report_period_end": "2024-12-31", "primary_html": html,
                        "primary_url": "https://filings.example/example"})
        metadata_only = record(FILINGS, "other", {"cik": 2, "form": "10-K", "accession": "other",
                               "report_period_end": "2025-12-31", "primary_html": "<p>Unrelated body.</p>"})
        publish(store, [filing, metadata_only])
        async with client_for(store) as client:
            hit = await client.search(as_of=AS_OF, query="weakness", source=FILINGS)
            ref = hit["results"][0]["ref"]
            assert ref.startswith(filing.record_id + "#L")
            opened = await client.read(as_of=AS_OF, ref=ref)
            # The match opens in context, never above its own section's heading.
            line = int(ref.split("#L")[1])
            assert opened["match"] == line and f"match at L{line}" in opened["view"]
            assert opened["content"][0][1] == "Item 9A. Controls and Procedures"
            assert dict(opened["content"])[line] == "Material weakness."
            numbers = await client.search(as_of=AS_OF, query="total revenues 2025", source=FILINGS)
            first = next(item for item in numbers["results"] if item["id"] == filing.record_id)
            assert "94,827 million" in first["snippet"]            # line-aligned: never cut
            other = next(item for item in numbers["results"] if item["id"] == metadata_only.record_id)
            assert other["snippet"] == "matched fields: report_period_end" and "#L" not in other["ref"]
            # Following "more" refs reads every line exactly once.
            page, seen = await client.read(as_of=AS_OF, ref=filing.record_id), []
            titles = [title for title, _ in page["sections"]]
            assert "EXPLANATORY NOTE" in titles and "Item 9A. Controls and Procedures" in titles
            while True:
                seen.extend(number for number, _ in page["content"])
                assert "hidden-facts" not in page["view"] and "private" not in page["view"]
                if not page["next"]:
                    break
                page = await client.read(as_of=AS_OF, ref=page["next"])
            assert seen == list(range(1, page["lines"]["total"] + 1))
            jumped = await client.read(as_of=AS_OF, ref=filing.record_id, find="1,234")
            shown = dict(jumped["content"])
            assert shown[jumped["match"]] == "| Revenue | 1,234" and "| Measure | 2024" in shown.values()
            missing = await client.read(as_of=AS_OF, ref=filing.record_id, find="no such phrase")
            assert "does not occur" in missing["view"]
            raw = await client.list_records(as_of=AS_OF, source_id=FILINGS)
            assert raw["data"]["records"][0]["payload"]["primary_html"] == html   # legacy raw path

    asyncio.run(scenario())


def test_sources_topics_since_until_and_ordering(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        news = [record("forecast-news", f"n{i}", {"title": f"Story {i}", "text": "storm update"},
                       when=GATE - timedelta(days=3 - i)) for i in range(3)]
        candles = [record(CANDLES, f"c{i}", {"symbol": "BTCUSDT", "interval": "1h",
                          "open_time": (datetime(2025, 1, 1, tzinfo=UTC) + timedelta(hours=i)).isoformat(),
                          "close": str(100 + i)}, kind="series_point") for i in (2, 0, 1)]
        publish(store, news + candles)
        async with client_for(store) as client:
            assert [item["source"] for item in (await client.sources(as_of=AS_OF, topic="REGISTRANT"))["sources"]] == [FILINGS]
            assert [item["source"] for item in (await client.sources(as_of=AS_OF, topic="cyclones"))["sources"]] == [ADVISORIES]
            newest = await client.search(as_of=AS_OF, source="forecast-news")
            assert [item["id"] for item in newest["results"]] == ["forecast-news:n2", "forecast-news:n1", "forecast-news:n0"]
            oldest = await client.search(as_of=AS_OF, query="storm", source="forecast-news", sort="oldest")
            assert oldest["results"][0]["id"] == "forecast-news:n0"
            window = await client.search(as_of=AS_OF, source="forecast-news",
                                         since=(GATE - timedelta(days=2)).date().isoformat(),
                                         until=(GATE - timedelta(days=2)).date().isoformat())
            assert [item["id"] for item in window["results"]] == ["forecast-news:n1"]
            table = await client.search(as_of=AS_OF, source=CANDLES,
                                        filters={"open_time": {"from": "2025-01-01", "to": "2025-01-01"}})
            assert [row[0] for row in table["rows"]] == [
                f"2025-01-01T0{i}:00:00+00:00" for i in range(3)]       # native key order
            default_scope = await client.search(as_of=AS_OF, query="storm")
            assert {item["id"].split(":")[0] for item in default_scope["results"]} == {"forecast-news"}

    asyncio.run(scenario())


def test_real_mcp_three_tools_text_results_and_errors(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        publish(store, [record("forecast-news", str(i), {"title": "Known", "text": "alpha"}) for i in range(3)]
                + [record("forecast-news", "hidden", {"title": "Future"}, when=GATE + timedelta(days=1))])
        async with (
            client_for(store) as http,
            Client(create_mcp_server(http, trusted_as_of=AS_OF)) as mcp,
        ):
            tools = (await mcp.list_tools()).tools
            assert {tool.name for tool in tools} == {"search", "read", "sources"}
            assert all("as_of" not in tool.input_schema.get("properties", {}) for tool in tools)
            page = await mcp.call_tool("search", {"source": "forecast-news", "limit": 1})
            assert not page.is_error and page.structured_content is None
            text = page.content[0].text
            assert text.startswith(f"as of {GATE:%Y-%m-%d} 00:00Z") and "ref forecast-news:" in text
            assert page.meta[RECEIPT_KEY]["environment_manifest_id"] == store.resolve().environment_version
            assert "environment_manifest_id" not in text
            cursor = text.split('cursor="')[1].split('"')[0]
            bad = await mcp.call_tool("search", {"cursor": cursor, "limit": 50})
            assert bad.is_error and bad.content[0].text.startswith("Error (cursor_query_mismatch)")
            resumed = await mcp.call_tool("search", {"cursor": cursor})
            assert not resumed.is_error and resumed.content[0].text.splitlines()[1].startswith("2. ")
            for name, args, expected in [
                ("search", {"cursor": "absent"}, "cursor_expired"),
                ("search", {"limit": 500}, "invalid_request"),
                ("search", {"sort": "random"}, "invalid_request"),
                ("read", {}, "invalid_request"),
                ("search", {"source": "forecast-news", "filters": {"nope": 1}}, "invalid_filter"),
            ]:
                error = await mcp.call_tool(name, args)
                assert error.is_error and error.content[0].text.startswith(f"Error ({expected})"), (name, args)
            hidden = await mcp.call_tool("read", {"ref": "forecast-news:hidden"})
            unknown = await mcp.call_tool("read", {"ref": "forecast-news:unknown"})
            assert hidden.is_error and unknown.is_error
            assert (hidden.content[0].text.replace("forecast-news:hidden", "<id>")
                    == unknown.content[0].text.replace("forecast-news:unknown", "<id>"))

    asyncio.run(scenario())
