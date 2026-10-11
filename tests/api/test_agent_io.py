"""Agent IO contracts from the 2026-10-06 fresh-agent review, through the real app and MCP.

1. numbers open under their table headers; 2. tables list every native value and give
trusted callers row IDs; 3. a date alone on a time field is the whole day; 4. titles and
filters carry entity names; 5. long filings open at their first section; 6. amendments
say what they change; 7. Tool descriptions carry the session date, errors are one
sentence. Names, notes and hints come only from Records visible at the As-of time.

The Sources are fixture Sources (tests/fixture_sources), each making the declarations a contract
reads: filings with amendments and a cover page, advisories, vintaged values, candles, survey
distributions and wiki revisions.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from mcp import Client

from worldreset.api.app import create_app
from worldreset.clients.http import WorldResetClient, WorldResetHTTPError
from worldreset.clients.mcp import create_mcp_server, source_guide
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.research import lexical_index as lx
from worldreset.research.base_index import persist_environment
from worldreset.storage.record_store import RecordStore

FILINGS, ADVISORIES, WIKI = "fixture-amended-filing", "fixture-image-advisory", "fixture-wiki-revisions"
VINTAGES, CANDLES, SURVEYS = "fixture-vintaged-table", "fixture-candles", "fixture-survey-distribution"
T1 = datetime(2026, 3, 1, tzinfo=UTC)      # the 10-K is visible, its amendment is not yet
T2 = datetime(2026, 5, 1, tzinfo=UTC)      # both are visible
ORIGINAL, AMENDMENT = f"{FILINGS}:7:0000000007-26-000001", f"{FILINGS}:7:0000000007-26-000002"

COVER = ("<p>UNITED STATES SECURITIES AND EXCHANGE COMMISSION</p>"
         + "<p>Cover page statement about the registrant, its securities and its filer status.</p>" * 60
         + "<table><tr><td>Item 1.</td><td>Business</td><td>4</td></tr>"
           "<tr><td>Item 7.</td><td>Management's Discussion</td><td>30</td></tr></table>")
ORIGINAL_HTML = (COVER + "<div>PART I</div><div>ITEM 1. BUSINESS</div>"
                 + "<p>Example Robotics designs warehouse automation systems for many customers.</p>" * 250
                 + "<div>PART II</div><div>ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS</div>"
                 + "<p>Results of operations.</p>" * 8
                 + "<p>Consolidated Statements of Operations</p><p>(in millions)</p><table>"
                   "<tr><td></td><td>Year Ended December 31,</td></tr>"
                   "<tr><td></td><td>2025</td><td></td><td>2024</td></tr>"
                   "<tr><td>Automotive sales</td><td>$</td><td>65,821</td><td>$</td><td>72,480</td></tr>"
                   "<tr><td>Total revenues</td><td>$</td><td>94,827</td><td>$</td><td>84,667</td></tr>"
                   "</table><p>Gross margin was 41.2%.</p>")
AMENDMENT_HTML = ("<p>FORM 10-K/A</p><div>EXPLANATORY NOTE</div>"
                  "<p>On January 29, 2026, Example Robotics Corp. filed its annual report (the “Original "
                  "Form 10-K”). This Amendment No. 1 (this “Amendment”) is being filed solely to amend "
                  "Part III, Items 10 through 14.</p><div>PART III</div><p>Directors of the company.</p>")
NOTE = "This Amendment No. 1 is being filed solely to amend Part III, Items 10 through 14."


def rec(source: str, key: str, payload: dict, *, when: datetime, order=1, logical: str | None = None,
        kind: str = "document", observed: datetime | None = None,
        evidence: AvailabilityEvidence | None = None) -> Record:
    return Record(f"{source}:{key}", source, "fixture", logical or key, key, order, when,
                  evidence or AvailabilityEvidence("exact", "source_declared_time", "fixture"), kind, payload,
                  {"url": "https://source.example/evidence"}, "fixture", observed_at=observed)


def sec(accession: str, form: str, html: str, *, when: datetime, company="Example Robotics Corp.",
        amends: str | None = None, period="2025-12-31") -> Record:
    return rec(FILINGS, f"7:{accession}", {
        "cik": 7, "company": company, "accession": accession, "form": form,
        "report_period_end": period, "amendment_of": amends, "primary_html": html,
        "primary_url": f"https://filings.example/data/7/{accession}.htm"},
        when=when, order=f"{when.isoformat()}:{accession}", logical=f"7:10-K:{period}",
        kind="primary_filing_html")


def advisory(number: str, name: str, *, when: datetime) -> Record:
    text = f"ZCZC MIATCPAT1 ALL\nBULLETIN\n{name} Advisory Number {number}\nHeavy rain is expected."
    return rec(ADVISORIES, f"AL012024:public:{number}", {
        "storm_id": "AL012024", "storm_name": name, "advisory_number": number,
        "advisory_type": "public", "corrected": False, "declared_issued_at": when.isoformat(), "text": text},
        when=when, order=int(number) * 100, logical=f"AL012024:public:{number}")


def publish(store: RecordStore, records: list[Record], bases: dict | None = None, name="run") -> dict:
    refs = dict(bases or {})
    for source in sorted({item.source_id for item in records}):
        refs[source] = store.stage(AdapterRun(name, source, {}, tuple(
            item for item in records if item.source_id == source)), base_source_version=refs.get(source))
    store.publish(refs)
    return refs


def client_for(store: RecordStore) -> WorldResetClient:
    return WorldResetClient("http://test", "key", transport=httpx.ASGITransport(
        app=create_app(store, api_key="key")))


def view(response: dict) -> str:
    cursor = response.get("cursor")
    return response["view"].replace(cursor, "<cursor>") if cursor else response["view"]


def story(store: RecordStore) -> dict:
    return publish(store, [
        sec("0000000007-26-000001", "10-K", ORIGINAL_HTML, when=datetime(2026, 1, 29, 11, tzinfo=UTC)),
        sec("0000000007-26-000002", "10-K/A", AMENDMENT_HTML, when=datetime(2026, 4, 30, 21, tzinfo=UTC),
            amends="0000000007-26-000001"),
        advisory("1", "Potential Tropical Cyclone One", when=datetime(2024, 6, 17, 21, tzinfo=UTC)),
    ])


def test_numbers_open_under_their_table_headers(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        story(store)
        async with client_for(store) as client:
            found = await client.search(as_of=T2.isoformat(), query="total revenues 2025", source=FILINGS)
            original = next(item for item in found["results"] if item["id"] == ORIGINAL)
            assert "| 2025 | 2024 / … / | Total revenues | 94,827 | 84,667" in original["snippet"]
            opened = await client.read(as_of=T2.isoformat(), ref=original["ref"])
            shown = dict(opened["content"])
            line = int(original["ref"].split("#L")[1])
            assert opened["match"] == line and shown[line] == "| Total revenues | 94,827 | 84,667"
            # The first screen holds the table's title, unit and year header with the number.
            texts = list(shown.values())
            assert texts[texts.index("Consolidated Statements of Operations"):][:4] == [
                "Consolidated Statements of Operations", "(in millions)", "| Year Ended December 31,",
                "| 2025 | 2024"]
            # Prose opens a few lines up, never above its section's heading.
            prose = await client.read(as_of=T2.isoformat(), ref=f"{ORIGINAL}#L{line - 11}")
            assert prose["content"][0][1] == "ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS"
            # A range is exact; "more" continues from the next line, never re-showing one.
            exact = await client.read(as_of=T2.isoformat(), ref=f"{ORIGINAL}#L{line - 1}-L{line}")
            assert [number for number, _ in exact["content"]] == [line - 1, line] and exact["match"] is None
            assert exact["next"] == f"{ORIGINAL}#L{line + 1}-L{exact['lines']['total']}"

    asyncio.run(scenario())


def test_tables_list_every_native_value_and_give_trusted_callers_row_ids(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        day = datetime(2025, 1, 1, tzinfo=UTC)
        candles = [rec(CANDLES, f"c{hour}", {
            "symbol": "BTCUSDT", "interval": "1h", "venue": "Example exchange spot",
            "open_time": (day + timedelta(hours=hour)).isoformat(), "open": "1", "high": "2", "low": "1",
            "close": "2", "volume_base": "10", "volume_quote": "20", "trade_count": 5,
            "taker_buy_base_volume": "4", "taker_buy_quote_volume": "8"},
            when=day + timedelta(hours=hour + 1), observed=day + timedelta(hours=hour + 1),
            kind="series_point") for hour in (0, 1, 2)] + [rec(CANDLES, "next-day", {
                "symbol": "BTCUSDT", "interval": "1h", "open_time": (day + timedelta(days=1)).isoformat()},
                when=day + timedelta(days=1, hours=1), observed=day + timedelta(days=1, hours=1),
                kind="series_point")]
        survey = rec(SURVEYS, "2024Q4", {"target_year": 2025, "survey_release": "2024:Q4", "unit": "percent",
                                       "buckets": [{"source_range": "<3.1", "probability_percent": 100.0}],
                                       "reported_total_percent": 100.0},
                     when=day, kind="probability_distribution")
        publish(store, [*candles, survey])
        async with client_for(store) as client:
            # 3. A date alone on a time field is that whole UTC day.
            whole = await client.search(as_of=T1.isoformat(), source=CANDLES,
                                        filters={"open_time": "2025-01-01"})
            assert whole["total"] == 3 and "open_time=2025-01-01 (whole day)" in whole["view"]
            both = await client.search(as_of=T1.isoformat(), source=CANDLES,
                                       filters={"open_time": ["2025-01-01", "2025-01-02"]})
            assert both["total"] == 4
            exact = await client.search(as_of=T1.isoformat(), source=CANDLES,
                                        filters={"open_time": "2025-01-01T01:00:00Z"})
            assert exact["total"] == 1
            # 2. Every native value column; row IDs only in the trusted JSON.
            assert whole["columns"][-2:] == ["taker_buy_btc", "taker_buy_usdt"] and whole["rows"][0][-2:] == ["4", "8"]
            assert whole["record_ids"] == [item.record_id for item in candles[:3]]
            assert not any(item.record_id in whole["view"] for item in candles)
            surveys = await client.search(as_of=T1.isoformat(), source=SURVEYS)
            assert surveys["columns"][-1] == "total" and "| 100.0" in surveys["view"]

    asyncio.run(scenario())


def test_entity_names_and_hints_come_only_from_visible_records(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        refs = story(store)
        async with client_for(store) as client:
            async def probes(as_of):
                return {
                    "company": await client.search(as_of=as_of, source=FILINGS, filters={"company": "TESLA"}),
                    "storm": await client.search(as_of=as_of, source=ADVISORIES,
                                                 filters={"storm_name": "alberto"}),
                    "list": await client.search(as_of=as_of, source=ADVISORIES),
                    "read": await client.read(as_of=as_of, ref=f"{ORIGINAL}#L5"),
                }
            before = await probes(T1.isoformat())
            listed = await client.search(as_of=T1.isoformat(), source=FILINGS, filters={"company": "robotics"})
            assert listed["total"] == 1 and "filters company contains \"robotics\"" in listed["view"]
            assert listed["results"][0]["title"] == "Example Robotics Corp. (CIK 7) 10-K for period 2025-12-31"
            assert before["company"]["hints"] == {"company": ["Example Robotics Corp."]}
            assert before["storm"]["hints"] == {"storm_name": ["Potential Tropical Cyclone One"]}
            assert "Potential Tropical Cyclone One (AL012024) public advisory 1" in before["list"]["view"]
            assert "amended by" not in before["read"]["view"] and NOTE not in before["read"]["view"]

            # Later Records: a renamed filer, the storm's later name, more amendments.
            later = datetime(2026, 9, 1, tzinfo=UTC)
            publish(store, [
                sec("0000000007-26-000009", "10-Q", "<p>Quarter.</p>", when=later, company="Tesla Robotics Inc.",
                    period="2026-06-30"),
                advisory("2", "Tropical Storm Alberto", when=later),
            ], bases=refs, name="future")
            after = await probes(T1.isoformat())
            for name, earlier in before.items():
                assert view(after[name]) == view(earlier), name
                assert after[name]["receipt"]["visible_view_id"] == earlier["receipt"]["visible_view_id"], name
            renamed = await client.search(as_of=later.isoformat(), source=ADVISORIES,
                                          filters={"storm_name": "alberto"})
            assert renamed["total"] == 1

    asyncio.run(scenario())


def test_long_filings_open_at_their_first_section_and_amendments_say_what_they_change(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        refs = story(store)
        persist_environment(store, store.resolve())
        notes = {}
        for segment in store.source_version(refs[FILINGS]).segments:     # each note in its own month
            directory = lx.segment_dir(store.root, segment.identity)
            assert lx.INDEX_VERSION == "lexical-v3" and directory.parts[-5] == "lexical-v3"
            notes |= json.loads((directory / "data.json").read_text())["notes"]
        assert notes == {AMENDMENT: NOTE}
        async with client_for(store) as client:
            # 5. An unanchored long filing skips its cover page and contents list.
            opened = await client.read(as_of=T2.isoformat(), ref=ORIGINAL)
            first = opened["content"][0]
            assert first[1] == "PART I" and f"cover page L1–L{first[0] - 1} skipped" in opened["view"]
            assert [title for title, _ in opened["sections"]] == [
                "Introduction", "PART I", "ITEM 1. BUSINESS", "PART II",
                "ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS"]
            # 6. The note travels with both labels, and only once the amendment is visible.
            early = await client.search(as_of=T1.isoformat(), query="revenues", source=FILINGS)
            assert early["results"][0]["relation"] is None and NOTE not in early["view"]
            late = await client.search(as_of=T2.isoformat(), source=FILINGS)
            relations = {item["id"]: item["relation"] for item in late["results"]}
            assert relations[ORIGINAL] == f"amended by {AMENDMENT} — “{NOTE}”"
            assert relations[AMENDMENT] == f"amends {ORIGINAL} — “{NOTE}”"
            # Listing snippets of filings also start at the first section.
            amendment = next(item for item in late["results"] if item["id"] == AMENDMENT)
            assert amendment["snippet"].startswith("…EXPLANATORY NOTE / On January 29, 2026")

    asyncio.run(scenario())


def test_tool_descriptions_state_the_date_and_argument_errors_are_one_sentence(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        story(store)
        async with client_for(store) as http, Client(create_mcp_server(http, trusted_as_of=T1.isoformat())) as mcp:
            tools = {tool.name: tool.description for tool in (await mcp.list_tools()).tools}
            assert all("This session's date: 2026-03-01 00:00 UTC" in text for text in tools.values())
            assert '"newest" / "oldest" by when records became visible' in tools["search"]
            # A table row is cited by its Source (an id or <source>) and key columns, as placeholders.
            assert re.search(r'cite it by source and key columns, e\.g\. "(?:[a-z0-9-]+|<source>) <[^<>"]+>( [a-z_]+ <[^<>"]+>)*"',
                             tools["search"])
            assert "complete numeric values" not in tools["read"]
            for name, arguments, expected in [
                ("search", {"sort": "random"}, "sort must be one of: relevance, newest, oldest."),
                ("search", {"limit": 500}, "limit must be at most 200."),
                ("search", {"limit": 2.5}, "limit must be a whole number."),
                ("search", {"filters": "cik=7"}, 'filters must be an object, e.g. {"subreddit": "worldnews"}.'),
                ("read", {}, "ref is required."),
                ("search", {"query": "x", "as_of": "2030-01-01"},
                 ("as_of is not an argument of search; it takes: cursor, filters, limit, query, since, "
                  "sort, source, until, versions.")),
            ]:
                result = await mcp.call_tool(name, arguments)
                assert result.is_error and result.content[0].text == f"Error (invalid_request): {expected}", arguments
            missing = await mcp.call_tool("browse", {})
            assert missing.is_error and missing.content[0].text.startswith("Error (unknown_tool)")

    asyncio.run(scenario())


NEW_YORK_DAY = AvailabilityEvidence("day", "source_declared_time", "fixture:release-day", "America/New_York")


def vintage(month: str, value: float, released: datetime) -> Record:
    return rec(VINTAGES, f"2024:Q3:{month}", {
        "series": "NOUTPUT", "observed_period": "2024:Q3", "vintage_month": month, "value": value,
        "unit": "billions of dollars"}, when=released, order=int(month.replace("-", "")),
        logical="NOUTPUT:2024:Q3", kind="series_point", evidence=NEW_YORK_DAY)


def test_versions_named_or_hidden_and_how_far_a_source_reaches(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        # Each vintage opens at the end of the 15th in New York (04:59:59.999999Z next day).
        publish(store, [vintage("2024-11", 1.0, datetime(2024, 11, 16, 4, 59, 59, 999999, tzinfo=UTC)),
                        vintage("2024-12", 2.0, datetime(2024, 12, 16, 4, 59, 59, 999999, tzinfo=UTC)),
                        vintage("2025-01", 3.0, datetime(2025, 1, 16, 4, 59, 59, 999999, tzinfo=UTC))])
        async with client_for(store) as client:
            latest = await client.search(as_of=T1.isoformat(), source=VINTAGES)
            assert latest["rows"] == [["2024:Q3", "2025-01", 3.0]] and latest["older_versions"] == 2
            first_line = latest["view"].splitlines()[0]
            assert f"source {VINTAGES} (3 visible, 2024-11-16 → 2025-01-16 UTC)" in first_line
            assert 'latest versions (2 older hidden; versions="all" shows them)' in first_line
            assert "visible 2025-01-16 04:59:59.999999Z (end of 2025-01-15 New York)" in latest["view"]
            # Naming a vintage shows it, not an empty "latest" table.
            named = await client.search(as_of=T1.isoformat(), source=VINTAGES,
                                        filters={"vintage_month": "2024-12"})
            assert named["rows"] == [["2024:Q3", "2024-12", 2.0]] and "all versions" in named["view"]
            history = await client.search(as_of=T1.isoformat(), source=VINTAGES, versions="all")
            assert history["view"].splitlines()[-1].endswith(
                "2025-01-16 04:59:59.999999Z (end of 2025-01-15 New York)")
            # Before any vintage is out, the Source says so.
            early = await client.search(as_of="2024-11-01T00:00:00Z", source=VINTAGES)
            assert f"source {VINTAGES} (none visible yet)" in early["view"]

    asyncio.run(scenario())


def test_a_whole_day_of_candles_also_reads_as_one_candle(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        day = datetime(2025, 1, 1, tzinfo=UTC)
        prices = [("100", "105", "99", "104"), ("104", "110", "103", "108"), ("108", "109", "95", "97")]
        publish(store, [rec(CANDLES, f"c{hour}", {
            "symbol": "BTCUSDT", "interval": "1h", "open_time": (day + timedelta(hours=hour)).isoformat(),
            "open": o, "high": h, "low": low, "close": c, "volume_base": "1.25", "volume_quote": "0.1",
            "trade_count": 10 + hour, "taker_buy_base_volume": "0.5", "taker_buy_quote_volume": "0.05"},
            when=day + timedelta(hours=hour + 1), observed=day + timedelta(hours=hour + 1), kind="series_point")
            for hour, (o, h, low, c) in enumerate(prices)])
        async with client_for(store) as client:
            whole = await client.search(as_of=T1.isoformat(), source=CANDLES,
                                        filters={"open_time": "20250101"}, sort="newest")
            assert whole["combined"] == ["all 3 rows above", "100", "110", "95", "97", "3.75", "0.3", 33, "1.5", "0.15"]
            assert whole["view"].splitlines()[-1].endswith(
                "← first open, highest high, lowest low, last close, summed volume_btc, volume_usdt, trades, "
                "taker_buy_btc, taker_buy_usdt")
            # A page that does not hold every row is not combined.
            page = await client.search(as_of=T1.isoformat(), source=CANDLES, limit=2)
            assert "combined" not in page

    asyncio.run(scenario())


def test_reads_keep_headers_ranges_and_matches_in_view(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        rows = "".join(f"<tr><td>Line item {i}</td><td>{i},000</td><td>{i},111</td></tr>" for i in range(60))
        html = ("<div>ITEM 8. FINANCIAL STATEMENTS</div><p>Selected data</p><p>(in millions)</p><table>"
                "<tr><td></td><td>2025</td><td>2024</td></tr>" + rows + "</table><p>After the table.</p>")
        publish(store, [sec("0000000007-26-000011", "10-K", html, when=datetime(2026, 1, 29, 11, tzinfo=UTC))])
        ref = f"{FILINGS}:7:0000000007-26-000011"
        async with client_for(store) as client:
            deep = await client.read(as_of=T1.isoformat(), ref=f"{ref}#L60")
            assert deep["match"] == 60 and deep["lines"]["from"] > 4
            # The table's first two rows (its header) are pinned above a window that starts deeper.
            assert deep["pinned"] == [[4, "| 2025 | 2024"], [5, "| Line item 0 | 0,000 | 0,111"]]
            assert "L4: | 2025 | 2024\nL5: | Line item 0 | 0,000 | 0,111\n…\n" in deep["view"]
            backwards = await client.read(as_of=T1.isoformat(), ref=f"{ref}#L12-L10")
            assert [number for number, _ in backwards["content"]] == [10, 11, 12]
            past = await client.read(as_of=T1.isoformat(), ref=f"{ref}#L500")
            assert past["content"][-1][0] == past["lines"]["total"] and len(past["content"]) > 1
            assert "is past the end" in past["note"]
            found = await client.read(as_of=T1.isoformat(), ref=ref, find="line item 1")
            assert found["match"] == 6 and 'find "line item 1" also matches L15 (table), L16 (table)' in found["view"]

    asyncio.run(scenario())


def test_relation_labels_are_part_of_the_view_identity(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        refs = publish(store, [sec("0000000007-26-000001", "10-K", ORIGINAL_HTML,
                                   when=datetime(2026, 1, 29, 11, tzinfo=UTC))])
        async with client_for(store) as client:
            before = await client.read(as_of=T2.isoformat(), ref=ORIGINAL)
            listed = await client.search(as_of=T2.isoformat(), source=FILINGS)
            # A backfilled amendment that was already public changes the label, so the identity.
            publish(store, [sec("0000000007-26-000002", "10-K/A", AMENDMENT_HTML,
                                when=datetime(2026, 4, 30, 21, tzinfo=UTC), amends="0000000007-26-000001")],
                    bases=refs, name="backfill")
            after = await client.read(as_of=T2.isoformat(), ref=ORIGINAL)
            relisted = await client.search(as_of=T2.isoformat(), source=FILINGS, filters={"form": "10-K"})
            assert after["relation"] != before["relation"]
            assert after["receipt"]["visible_view_id"] != before["receipt"]["visible_view_id"]
            assert relisted["results"][0]["relation"] and relisted["receipt"]["visible_view_id"] != \
                listed["receipt"]["visible_view_id"]

    asyncio.run(scenario())


def test_descriptions_carry_no_record_identifiers_and_exact_session_time(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        story(store)
        async with client_for(store) as http, Client(create_mcp_server(
                http, trusted_as_of="2026-03-01T12:30:45+00:00")) as mcp:
            tools = {tool.name: tool.description for tool in (await mcp.list_tools()).tools}
            assert "This session's date: 2026-03-01 12:30:45 UTC" in tools["read"]
            # A ref is shown in its form, a Source id and placeholders, never as a real Record's id.
            assert re.search(r"\b[a-z0-9-]+(:<[a-z_ ]+>)+#L12-L14\b", tools["read"])
            assert "0001628280" not in tools["read"]
            assert "at or after the ref's line" in tools["read"]
            empty = await mcp.call_tool("search", {"source": FILINGS, "filters": {"company": " "}})
            assert empty.is_error and "company needs some text" in empty.content[0].text
            advisories = await mcp.call_tool("search", {"source": ADVISORIES})
            assert "public advisory 1, issued 2024-06-17 21:00Z" in advisories.content[0].text
        async with client_for(store) as client:
            with pytest.raises(WorldResetHTTPError) as legacy:
                await client.list_records(source_id=FILINGS, as_of=T1.isoformat(), limit=500)
            assert legacy.value.view == "Error (invalid_request): limit must be between 1 and 100."

    asyncio.run(scenario())


def test_round_three_inputs_paging_combining_and_identity(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        day = datetime(2025, 1, 1, tzinfo=UTC)
        refs = publish(store, [
            vintage("2024-11", 1.0, datetime(2024, 11, 16, 4, 59, 59, 999999, tzinfo=UTC)),
            vintage("2024-12", 2.0, datetime(2024, 12, 16, 4, 59, 59, 999999, tzinfo=UTC)),
            *[rec(CANDLES, f"{interval}-{hour}", {
                "symbol": "BTCUSDT", "interval": interval, "open_time": (day + timedelta(hours=hour)).isoformat(),
                "open": "1", "high": "2" if hour else "n/a", "low": "1", "close": "2", "volume_base": "1",
                "volume_quote": "1", "trade_count": 1, "taker_buy_base_volume": "1", "taker_buy_quote_volume": "1"},
                when=day + timedelta(hours=hour + 1), observed=day + timedelta(hours=hour + 1), kind="series_point")
              for interval, hour in (("1h", 0), ("1h", 1), ("1d", 2))],
            sec("0000000007-26-000001", "10-K", ORIGINAL_HTML, when=datetime(2026, 1, 29, 11, tzinfo=UTC)),
        ])
        async with client_for(store) as client:
            # A month is not a day: it stays an error wherever a time is needed.
            for arguments in ({"since": "2025-11"}, {"until": "2025-12"},
                              {"filters": {"open_time": "2025-11"}, "source": CANDLES}):
                with pytest.raises(WorldResetHTTPError) as month:
                    await client.search(as_of=T1.isoformat(), **{"source": FILINGS, **arguments})
                assert month.value.code == "invalid_filter", arguments
            with pytest.raises(WorldResetHTTPError) as window:
                await client.search(as_of=T1.isoformat(), source=FILINGS, since="2025-03-01", until="2025-02-01")
            assert "is after until" in window.value.view
            # An explicit versions="latest" still holds when a filter names a version.
            pinned = await client.search(as_of=T1.isoformat(), source=VINTAGES, versions="latest",
                                         filters={"vintage_month": "2024-11"})
            assert pinned["total"] == 0
            # Candles of different intervals are not one series: no combined line; a value that is
            # not a number leaves its combined cell empty instead of failing the request.
            mixed = await client.search(as_of=T1.isoformat(), source=CANDLES)
            assert "combined" not in mixed
            hourly = await client.search(as_of=T1.isoformat(), source=CANDLES, filters={"interval": "1h"})
            assert hourly["combined"][:3] == ["all 2 rows above", "1", None]
            # "more" is exactly the next page; a range continues to its own end.
            read = await client.read(as_of=T1.isoformat(), ref=ORIGINAL)
            nxt = read["next"]
            first, last = (int(part.lstrip("L")) for part in nxt.split("#")[1].split("-"))
            page = await client.read(as_of=T1.isoformat(), ref=nxt)
            assert page["lines"]["from"] == first and page["lines"]["to"] == last and page["sections"] == []
            capped = await client.read(as_of=T1.isoformat(), ref=f"{ORIGINAL}#L1-L200")
            assert capped["lines"]["to"] < 200 and int(capped["next"].rsplit("-L", 1)[1]) <= 200
            exact = await client.read(as_of=T1.isoformat(), ref=f"{ORIGINAL}#L1-L10")
            assert exact["lines"]["to"] == 10 and exact["next"].startswith(f"{ORIGINAL}#L11-L")
            listed = await client.search(as_of=T1.isoformat(), source=FILINGS)
            assert "newest visible first" in listed["view"]
            # A backfill that only changes the Source's reach changes the table view's identity.
            before = await client.search(as_of=T1.isoformat(), source=VINTAGES, filters={"observed_period": "2024Q3"})
            publish(store, [vintage("2024-10", 0.5, datetime(2024, 10, 16, 4, 59, 59, 999999, tzinfo=UTC))],
                    bases=refs, name="backfill")
            after = await client.search(as_of=T1.isoformat(), source=VINTAGES, filters={"observed_period": "2024Q3"})
            assert after["rows"] == before["rows"] and after["view"] != before["view"]
            assert after["receipt"]["visible_view_id"] != before["receipt"]["visible_view_id"]
        async with client_for(store) as http, Client(create_mcp_server(http, trusted_as_of=T1.isoformat(),
                                                                       source_guide=source_guide(
                                                                           await http.sources(as_of=T1.isoformat())))) as mcp:
            tools = {tool.name: tool.description for tool in (await mcp.list_tools()).tools}
            assert "vintage_month (YYYY-MM)" in tools["search"] and "2024-12-16 UTC." in tools["search"]
            assert 'naming a version in filters (a vintage, a survey) shows that one' in tools["search"]
            raw = await http._http.post("/v0/search", content=b"{not json", headers={"Content-Type": "application/json"})
            assert raw.status_code == 422 and raw.json()["view"] == (
                "Error (invalid_request): the request body is not valid JSON.")

    asyncio.run(scenario())


def test_context_before_a_match_is_bounded_and_find_clears_a_stale_note(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        wide = "".join(f"<tr><td>Row {i}</td>" + "".join(f"<td>{1000 + j},123</td>" for j in range(36))
                       + "</tr>" for i in range(60))
        html = "<div>ITEM 8. STATEMENTS</div><table><tr><td>Year</td><td>2025</td></tr>" + wide + "</table>"
        publish(store, [sec("0000000007-26-000012", "10-K", html, when=datetime(2026, 1, 29, 11, tzinfo=UTC))])
        ref = f"{FILINGS}:7:0000000007-26-000012"
        async with client_for(store) as client:
            deep = await client.read(as_of=T1.isoformat(), ref=f"{ref}#L45")
            before_match = sum(len(text) + 1 for number, text in deep["content"] if number < deep["match"])
            assert before_match <= 3000 and deep["pinned"]          # half the budget; header pinned
            found = await client.read(as_of=T1.isoformat(), ref=f"{ref}#L999", find="Row 3 ")
            assert found["note"] is None and found["match"] is not None

    asyncio.run(scenario())


def revision(number: int, order: int | None, when: datetime) -> Record:
    return rec(WIKI, f"p1:r{number}", {
        "page_id": 1, "revision_id": number, "parent_id": number - 1 or None, "title": "Date parsing",
        "wikitext": f"Revision {number} of the article about parsing dates.",
        "attribution_url": f"https://wiki.example/w/index.php?oldid={number}"},
        when=when, order=order, logical="p1")


def test_round_four_identity_order_filters_and_version_order(tmp_path):
    async def scenario():
        store = RecordStore(tmp_path)
        may, june = datetime(2024, 5, 1, tzinfo=UTC), datetime(2024, 6, 1, tzinfo=UTC)
        point = rec(VINTAGES, "2024:Q3:2024-11", {
            "series": "NOUTPUT", "observed_period": "2024:Q3", "vintage_month": "2024-11", "value": 1.0,
            "unit": "billions of dollars"}, when=datetime(2024, 11, 16, 4, 59, 59, 999999, tzinfo=UTC),
            order=202411, logical="NOUTPUT:2024:Q3", kind="series_point")
        refs = publish(store, [revision(1, 1, may), revision(2, 2, june), point])
        as_of = "2025-03-01T00:00:00Z"
        async with client_for(store) as client:
            # A later version without a native order supersedes nothing and is superseded by
            # nothing, so appending one after the As-of time cannot bring back revision 1.
            latest = await client.search(as_of=as_of, source=WIKI)
            publish(store, [revision(3, None, datetime(2026, 1, 1, tzinfo=UTC))], bases=refs, name="future")
            again = await client.search(as_of=as_of, source=WIKI)
            assert again["total"] == latest["total"] == 1 and view(again) == view(latest)
            assert again["receipt"]["visible_view_id"] == latest["receipt"]["visible_view_id"]
            # Corrected metadata of visible Records (native order, availability evidence) changes
            # what views say, so it changes their identity too.
            listed = await client.search(as_of=as_of, source=WIKI, versions="all")
            table = await client.search(as_of=as_of, source=VINTAGES)
            publish(store, [revision(1, 3, may), revision(2, 2, june),
                            replace(point, availability=NEW_YORK_DAY)], name="corrected")
            relisted = await client.search(as_of=as_of, source=WIKI, versions="all")
            retable = await client.search(as_of=as_of, source=VINTAGES)
            assert f"superseded by {WIKI}:p1:r1" in view(relisted) and view(relisted) != view(listed)
            assert relisted["receipt"]["visible_view_id"] != listed["receipt"]["visible_view_id"]
            assert "(end of 2024-11-15 New York)" in view(retable) and "end of" not in view(table)
            assert retable["receipt"]["visible_view_id"] != table["receipt"]["visible_view_id"]
            # Without a query, "relevance" is the default order, not the oldest first.
            relevance = await client.search(as_of=as_of, source=WIKI, versions="all", sort="relevance")
            assert "newest visible first" in relevance["view"] and relevance["results"][0]["id"].endswith(":r2")
            # Filter types come from the catalog: an unpublished Source shows a time as a time.
            unpublished = await client.search(as_of=as_of, source=CANDLES,
                                              filters={"open_time": "2025-01-01T05:00:00Z"})
            assert "open_time=2025-01-01T05:00:00+00:00" in unpublished["view"]
            with pytest.raises(WorldResetHTTPError) as backwards:
                await client.search(as_of=as_of, source=CANDLES,
                                    filters={"open_time": {"from": "2025-01-02", "to": "2025-01-01"}})
            assert "runs backwards" in backwards.value.view
            # A list on a common field without a Source means any of its values.
            either = await client.search(as_of=as_of, filters={"logical_key": ["p1", "p9"]}, versions="all")
            assert either["total"] == 2 and "logical_key=p1 or p9" in either["view"]
            sources = await client.sources(as_of=as_of, topic="jobless")      # the survey fixture alone
            assert sources["view"].splitlines()[0].endswith("· 1 source")
            everything = await client.sources(as_of=as_of)
            assert "2024-05-01 → 2024-06-01 UTC." in everything["view"]

    asyncio.run(scenario())
