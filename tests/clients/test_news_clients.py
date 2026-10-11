"""The HTTP client and MCP transport consume the same time-gated service."""

from __future__ import annotations

import asyncio
from datetime import datetime

import httpx
from mcp import Client

from worldreset.api.app import create_app
from worldreset.clients.http import WorldResetClient, WorldResetHTTPError
from worldreset.clients.mcp import RECEIPT_KEY, create_mcp_server
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.storage.record_store import RecordStore

AS_OF = "2026-09-29T14:00:00+00:00"


def test_http_client_and_real_mcp_calls(tmp_path) -> None:
    async def scenario() -> None:
        store = RecordStore(tmp_path)
        news = Record(
            record_id="forecast-news:a", source_id="forecast-news",
            archetype="dated_document_stream", logical_key="a", vintage_key="fixture",
            native_order=None, available_at=datetime.fromisoformat("2026-09-29T13:00:00+00:00"),
            availability=AvailabilityEvidence("exact", "exact_payload_capture", "fixture:bytes"),
            payload_kind="news_article", payload={"title": "Synthetic fixture"},
            provenance={"capture": "fixture"}, license_tag="fixture",
        )
        future = Record(
            record_id="forecast-news:future", source_id="forecast-news",
            archetype="dated_document_stream", logical_key="future", vintage_key="fixture",
            native_order=None, available_at=datetime.fromisoformat("2030-01-01T00:00:00+00:00"),
            availability=AvailabilityEvidence("exact", "exact_payload_capture", "fixture:future-bytes"),
            payload_kind="news_article", payload={"title": "Future fixture"},
            provenance={"capture": "fixture"}, license_tag="fixture",
        )
        ref = store.stage(AdapterRun("client-run", "forecast-news", {}, (news, future)))
        store.publish({"forecast-news": ref})
        app = create_app(store, api_key="fixture-key")
        client = WorldResetClient("http://test", "fixture-key",
                                  transport=httpx.ASGITransport(app=app))
        async with client:
            page = await client.list_records(source_id="forecast-news", as_of=AS_OF)
            assert page["data"]["total_count"] == 1
            assert client.model_view(page)["receipt"] == page["model_receipt"]
            assert "environment_manifest_id" not in client.model_view(page)["receipt"]
            try:
                await client.list_records(source_id="forecast-news", as_of="2026-09-29T14:00:00")
            except WorldResetHTTPError as error:
                assert error.status_code == 422 and error.code == "invalid_request"
            else:
                raise AssertionError("naive time unexpectedly accepted")

            server = create_mcp_server(client, trusted_as_of=AS_OF)
            async with Client(server) as mcp_client:
                tools = (await mcp_client.list_tools()).tools
                assert {tool.name for tool in tools} == {"search", "read", "sources"}
                for tool in tools:
                    assert "as_of" not in tool.input_schema.get("properties", {})
                    assert "episode_id" not in tool.input_schema.get("properties", {})
                listing = await mcp_client.call_tool("search", {"source": "forecast-news"})
                assert not listing.is_error
                text = listing.content[0].text
                assert "ref forecast-news:a" in text and "forecast-news:future" not in text
                assert listing.meta[RECEIPT_KEY]["effective_as_of"] == AS_OF
                # A model-supplied time is not a parameter and cannot widen the view.
                override = await mcp_client.call_tool("search", {
                    "source": "forecast-news", "as_of": "2030-01-02T00:00:00+00:00",
                })
                if not override.is_error:
                    assert "forecast-news:future" not in override.content[0].text
                opened = await mcp_client.call_tool("read", {"ref": "forecast-news:a"})
                assert not opened.is_error and opened.content[0].text.startswith("Synthetic fixture")
                # Knowing a future Record ID does not bypass the launcher's bound time.
                hidden = await mcp_client.call_tool("read", {"ref": "forecast-news:future"})
                assert hidden.is_error

    asyncio.run(scenario())
