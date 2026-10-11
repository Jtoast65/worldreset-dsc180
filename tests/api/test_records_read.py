"""Generic Source reads preserve the same As-of and pinned-view rules.

The Sources are fixture Sources (tests/fixture_sources): a table of vintaged values and
advisories with image Records.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
from datetime import UTC, datetime, timedelta

import httpx
from mcp import Client

from worldreset.api.app import create_app
from worldreset.clients.http import WorldResetClient
from worldreset.clients.mcp import create_mcp_server
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.storage.record_store import RecordStore

GATE = datetime(2026, 9, 30, 12, tzinfo=UTC)
VINTAGES, ADVISORIES = "fixture-vintaged-table", "fixture-image-advisory"
IMAGE_BYTES = b"\x89PNG\r\n\x1a\nfixture-image-bytes"


def _record(source: str, name: str, when: datetime, *, image: bool = False) -> Record:
    attachment = {"sha256": hashlib.sha256(IMAGE_BYTES).hexdigest(),
                  "bytes": len(IMAGE_BYTES), "media_type": "image/png"}
    return Record(
        record_id=f"{source}:{name}", source_id=source,
        archetype="timestamped_advisory_plus_image" if image else "vintaged_numeric_release",
        logical_key=name, vintage_key=name, native_order=1,
        available_at=when,
        availability=AvailabilityEvidence("exact", "exact_payload_capture", "fixture:bytes"),
        payload_kind="image" if image else "numeric_vintage",
        payload={"attachment": attachment} if image else {"value": 42.0},
        provenance={"fixture": True}, license_tag="fixture",
    )


def test_generic_records_and_image_obey_time_and_pinned_cursor(tmp_path) -> None:
    async def scenario() -> None:
        store = RecordStore(tmp_path)
        before = GATE - timedelta(microseconds=1)
        numeric = (_record(VINTAGES, "a", GATE),
                   _record(VINTAGES, "b", GATE))
        image = _record(ADVISORIES, "graphic", GATE, image=True)
        numeric_ref = store.stage(AdapterRun("numeric-run", VINTAGES, {}, numeric))
        image_ref = store.stage(AdapterRun("image-run", ADVISORIES, {}, (image,)))
        first_head = store.publish({VINTAGES: numeric_ref,
                                    ADVISORIES: image_ref})
        image_path = store.root / "attachments" / f"{image.payload['attachment']['sha256']}.png"
        image_path.parent.mkdir()
        image_path.write_bytes(IMAGE_BYTES)
        app = create_app(store, api_key="fixture-key")
        transport = httpx.ASGITransport(app=app)
        async with WorldResetClient("http://test", "fixture-key", transport=transport) as client:
            early = await client.list_records(source_id=VINTAGES, as_of=before.isoformat())
            assert early["data"]["records"] == []
            assert early["data"]["total_count"] == 0
            at = await client.list_records(source_id=VINTAGES, as_of=GATE.isoformat(),
                                           limit=1)
            assert at["data"]["records"][0]["record_id"] == f"{VINTAGES}:a"
            cursor = at["data"]["next_cursor"]
            assert cursor and at["data"]["total_count"] == 2
            assert (await client.get_record(record_id=f"{VINTAGES}:a",
                                            as_of=GATE.isoformat()))["data"]["record"]["payload"] == {"value": 42.0}
            future = _record(VINTAGES, "future", GATE + timedelta(days=1))
            future_ref = store.stage(AdapterRun("future-run", VINTAGES, {}, (future,)),
                                     base_source_version=numeric_ref)
            store.publish({VINTAGES: future_ref, ADVISORIES: image_ref})
            fresh = await client.list_records(source_id=VINTAGES, as_of=GATE.isoformat(),
                                              limit=1)
            assert fresh["model_receipt"] == at["model_receipt"]
            assert fresh["receipt"] != at["receipt"]
            continued = await client.list_records(source_id=VINTAGES, as_of=GATE.isoformat(),
                                                  limit=1, cursor=cursor)
            assert continued["receipt"]["environment_manifest_id"] == first_head.environment_version
            assert continued["data"]["records"][0]["record_id"] == f"{VINTAGES}:b"

            async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                         headers={"X-API-Key": "fixture-key"}) as raw:
                missing = await raw.post("/v0/records/image", json={
                    "context": {"as_of": before.isoformat()}, "record_id": image.record_id})
                unknown = await raw.post("/v0/records/image", json={
                    "context": {"as_of": before.isoformat()}, "record_id": f"{ADVISORIES}:absent"})
                assert missing.status_code == unknown.status_code == 404
                assert missing.json() == unknown.json()
            visible_image = await client.get_image(record_id=image.record_id,
                                                   as_of=GATE.isoformat())
            assert base64.b64decode(visible_image["data"]["base64"]) == IMAGE_BYTES
            assert "environment_manifest_id" not in client.model_view(visible_image)["receipt"]

            # The model-facing read returns the actual PNG only after the image's own gate.
            server = create_mcp_server(client, trusted_as_of=GATE.isoformat())
            async with Client(server) as mcp:
                result = await mcp.call_tool("read", {"ref": image.record_id})
                assert not result.is_error
                images = [item for item in result.content if item.type == "image"]
                assert len(images) == 1
                assert images[0].mime_type == "image/png"
                assert base64.b64decode(images[0].data) == IMAGE_BYTES
                text = next(item.text for item in result.content if item.type == "text")
                assert "[image attached]" in text and "environment_manifest_id" not in text
            early_server = create_mcp_server(client, trusted_as_of=before.isoformat())
            async with Client(early_server) as mcp:
                hidden = await mcp.call_tool("read", {"ref": image.record_id})
                assert hidden.is_error and not [item for item in hidden.content if item.type == "image"]

    asyncio.run(scenario())
