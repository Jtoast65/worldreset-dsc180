"""One Source, documents and table rows: the statements are searched, the decisions are a table.

The fixture statement-rates Adapter runs over its sample (``tests/fixture_sources/
fixture_statement_rates``): two meetings, 18 December 2024 and 29 January 2025, each a statement
and a rate decision, released at 19:00 UTC.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fixture_sources import write_sample

from worldreset import publication
from worldreset.adapters.spec import catalog_problems
from worldreset.core.models import AdapterRun
from worldreset.research.models import DateContext, ReadRequest, SearchRequest, SourcesRequest
from worldreset.research.service import ResearchError, ResearchService
from worldreset.storage.record_store import RecordStore

SOURCE = "fixture-statement-rates"
DECISIONS = {"payload_kind": "rate_decision"}
AFTER_BOTH = DateContext(as_of=datetime(2025, 2, 1, tzinfo=UTC))
BETWEEN = DateContext(as_of=datetime(2025, 1, 2, tzinfo=UTC))


def sample_run(tmp_path: Path) -> AdapterRun:
    from worldreset.adapters.fixture_statement_rates.adapter import FixtureStatementRatesAdapter

    raw = tmp_path / "raw"
    return FixtureStatementRatesAdapter(raw, write_sample(SOURCE, raw)).run(run_id="sample")


def published(tmp_path: Path, run: AdapterRun, settings) -> ResearchService:
    store = RecordStore(tmp_path / "store")
    publication.publish(store, [publication.Change(run, "fresh")], settings=settings)
    return ResearchService(store, settings=settings)


def test_default_and_document_searches_show_statements_only(tmp_path: Path, bm25_settings) -> None:
    service = published(tmp_path, sample_run(tmp_path), bm25_settings)
    anywhere = service.search(SearchRequest(context=AFTER_BOTH, query="federal funds rate target range"))
    refs = [result["ref"].split("#")[0] for result in anywhere["results"]]       # a ref may carry its line
    assert refs and all(ref.endswith(":statement") for ref in refs)
    named = service.search(SearchRequest(context=AFTER_BOTH, source=SOURCE))
    assert named["form"] == "documents" and named["total"] == 2
    assert all(result["ref"].split("#")[0].endswith(":statement") for result in named["results"])


def test_naming_the_table_kind_lists_the_decisions(tmp_path: Path, bm25_settings) -> None:
    service = published(tmp_path, sample_run(tmp_path), bm25_settings)
    table = service.search(SearchRequest(context=AFTER_BOTH, source=SOURCE, filters=DECISIONS))
    assert table["form"] == "table"
    assert [row[:3] for row in table["rows"]] == [["2024-12-18", 4.25, 4.5], ["2025-01-29", 4.25, 4.5]]
    assert "meeting | lower % | upper %" in table["view"]
    # A keyword search over the rows, as for any table, when the Source is named.
    found = service.search(SearchRequest(context=AFTER_BOTH, source=SOURCE, filters=DECISIONS, query="2025-01-29"))
    assert found["form"] == "table" and [row[0] for row in found["rows"]] == ["2025-01-29"]
    row = service.read(ReadRequest(context=AFTER_BOTH, ref=f"{SOURCE}:2025-01-29:decision"))
    assert row["values"] == {"meeting": "2025-01-29", "lower": 4.25, "upper": 4.5}
    with pytest.raises(ResearchError) as mixed:
        service.search(SearchRequest(context=AFTER_BOTH, source=SOURCE,
                                     filters={"payload_kind": ["rate_decision", "statement"]}))
    assert mixed.value.code == "invalid_filter"


def test_the_sources_tool_says_how_to_get_the_table(tmp_path: Path, bm25_settings) -> None:
    service = published(tmp_path, sample_run(tmp_path), bm25_settings)
    sources = service.sources(SourcesRequest(context=AFTER_BOTH))
    item = next(item for item in sources["sources"] if item["source"] == SOURCE)
    assert item["form"] == "documents" and item["table_kinds"] == ["rate_decision"]
    assert "its numbers are a table: filter payload_kind rate_decision" in sources["view"]


def test_a_later_meeting_changes_nothing_an_earlier_table_shows(tmp_path: Path, bm25_settings) -> None:
    run = sample_run(tmp_path)
    early = replace(run, records=tuple(r for r in run.records if r.available_at <= BETWEEN.as_of))
    full = published(tmp_path / "full", run, bm25_settings)
    part = published(tmp_path / "part", early, bm25_settings)
    for arguments in ({"filters": DECISIONS}, {}, {"query": "federal funds"}):
        a = full.search(SearchRequest(context=BETWEEN, source=SOURCE, **arguments))
        b = part.search(SearchRequest(context=BETWEEN, source=SOURCE, **arguments))
        assert a.get("rows") == b.get("rows") and a["view"] == b["view"] and a["total"] == b["total"]


@pytest.mark.parametrize("change, problem", [
    ({"form": "table"}, "table_kinds"),
    ({"table_kinds": []}, "table_kinds"),
    ({"table_kinds": None, "table_link": None, "table": {"columns": [], "constants": [], "order": []}},
     "only a table-form Source"),
    ({"table_link": None}, "table_link must name"),
    ({"table_link": "no_such_field"}, "table_link must name"),
    ({"table_kinds": None}, "only a Source with table_kinds declares table_link"),
])
def test_table_kinds_belong_to_documents_sources_with_a_table(change: dict, problem: str) -> None:
    from worldreset.adapters.registry import spec

    catalog = {**spec(SOURCE).catalog, **change}
    for key in ("table_kinds", "table_link"):
        if catalog.get(key) is None:
            catalog.pop(key, None)
    assert any(problem in item for item in catalog_problems(catalog))


def test_counts_and_links_tell_documents_from_rows(tmp_path: Path, bm25_settings) -> None:
    """The named scope counts documents and table rows apart, and each statement says where its
    numbers are: how many rows, and the exact search that lists them."""
    service = published(tmp_path, sample_run(tmp_path), bm25_settings)
    named = service.search(SearchRequest(context=AFTER_BOTH, source=SOURCE))
    visible = named["scope"]["visible"]
    assert (visible["records"], visible["documents"], visible["table_rows"]) == (4, 2, 2)
    assert "(4 visible: 2 documents, 2 table rows," in named["view"]
    link = named["results"][0]["table"]
    assert link == {"rows": 1, "search": {"source": SOURCE,
                                          "filters": {"payload_kind": "rate_decision", "meeting": "2025-01-29"}}}
    assert ('table: 1 row · search(source="fixture-statement-rates", filters={"payload_kind": "rate_decision", '
            '"meeting": "2025-01-29"})') in named["view"]
    followed = service.search(SearchRequest(context=AFTER_BOTH, **link["search"]))
    assert [row[0] for row in followed["rows"]] == ["2025-01-29"]
    read = service.read(ReadRequest(context=AFTER_BOTH, ref=f"{SOURCE}:2025-01-29:statement"))
    assert read["table"] == link and "table: 1 row" in read["view"]
    assert "visible: 4 records: 2 documents, 2 table rows" in service.sources(SourcesRequest(context=AFTER_BOTH))["view"]
