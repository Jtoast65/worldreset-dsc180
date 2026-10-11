"""News HTTP behavior against the real immutable RecordStore."""

from __future__ import annotations

import asyncio
from datetime import datetime

import httpx

from worldreset.api.app import create_app
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.storage.record_store import RecordStore

AS_OF = "2026-09-29T14:00:00+00:00"
EVIDENCE = AvailabilityEvidence("exact", "exact_payload_capture", "fixture:captured-bytes")


def record(name: str, when: str) -> Record:
    return Record(
        record_id=f"forecast-news:{name}", source_id="forecast-news",
        archetype="dated_document_stream", logical_key=name, vintage_key="fixture",
        native_order=None, available_at=datetime.fromisoformat(when), availability=EVIDENCE,
        payload_kind="news_article", payload={"title": name, "text": "Synthetic fixture",
                 "url": f"https://example.test/{name}"},
        provenance={"capture": "fixture"}, license_tag="fixture",
    )


def publish(store: RecordStore, name: str, records: tuple[Record, ...], base=None):
    run = AdapterRun(name, "forecast-news", {}, records)
    ref = store.stage(run, base_source_version=base)
    manifest = store.publish({"forecast-news": ref})
    return ref, manifest


def test_news_http_visibility_receipts_and_cursor(tmp_path) -> None:
    async def scenario() -> None:
        store = RecordStore(tmp_path)
        early = (record("a", "2026-09-29T13:00:00+00:00"),
                 record("b", "2026-09-29T13:01:00+00:00"))
        base, old_manifest = publish(store, "run-1", early)
        app = create_app(store, api_key="fixture-key")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://test") as http:
            headers = {"X-API-Key": "fixture-key"}
            body = {"context": {"as_of": AS_OF}, "source_id": "forecast-news", "limit": 1}
            first = (await http.post("/v0/records/list", json=body, headers=headers)).json()
            assert [r["record_id"] for r in first["data"]["records"]] == ["forecast-news:a"]
            assert first["receipt"]["environment_manifest_id"] == old_manifest.environment_version
            assert "environment_manifest_id" not in first["model_receipt"]
            cursor = first["data"]["next_cursor"]
            assert cursor and first["data"]["total_count"] == 2

            future = record("future", "2030-01-01T00:00:00+00:00")
            base, _ = publish(store, "run-2", (future,), base=base)
            future_only = (await http.post("/v0/records/list", json=body, headers=headers)).json()
            assert future_only["data"]["records"] == first["data"]["records"]
            assert future_only["data"]["total_count"] == first["data"]["total_count"]
            assert future_only["model_receipt"] == first["model_receipt"]
            assert future_only["receipt"] != first["receipt"]

            backfill = record("c", "2026-09-29T13:02:00+00:00")
            publish(store, "run-3", (backfill,), base=base)
            continued = (await http.post("/v0/records/list", json=body | {"cursor": cursor},
                                         headers=headers)).json()
            assert [r["record_id"] for r in continued["data"]["records"]] == ["forecast-news:b"]
            assert continued["data"]["total_count"] == 2
            fresh = (await http.post("/v0/records/list", json=body, headers=headers)).json()
            assert fresh["data"]["total_count"] == 3

            visible = (await http.post("/v0/records/get", json={"context": {"as_of": AS_OF},
                         "record_id": "forecast-news:a"}, headers=headers)).json()
            assert visible["data"]["record"]["record_id"] == "forecast-news:a"
            assert visible["model_receipt"]["visible_view_id"]
            assert "environment_manifest_id" not in visible["model_receipt"]
            missing = await http.post("/v0/records/get", json={"context": {"as_of": AS_OF},
                             "record_id": "forecast-news:absent"}, headers=headers)
            hidden = await http.post("/v0/records/get", json={"context": {"as_of": AS_OF},
                            "record_id": "forecast-news:future"}, headers=headers)
            assert hidden.status_code == missing.status_code == 404
            assert hidden.json() == missing.json()

            invalids = [
                body | {"context": {"as_of": "2026-09-29T14:00:00"}},
                body | {"limit": 101},
                body | {"extra": "model-override"},
            ]
            for invalid in invalids:
                assert (await http.post("/v0/records/list", json=invalid,
                                        headers=headers)).status_code == 422
            assert (await http.post("/v0/records/list", json=body)).status_code == 401
            assert (await http.post("/v0/records/list", json=body | {"cursor": "unknown"},
                                    headers=headers)).status_code == 410
            # The cursor names a retained view; an unavailable named view is neutral.
            app_cursor = first["data"]["next_cursor"]
            (tmp_path / "environments" / f"{old_manifest.environment_version}.json").unlink()
            invalid_view = await http.post("/v0/records/list", json=body | {"cursor": app_cursor},
                                           headers=headers)
            assert invalid_view.status_code == 409
            assert invalid_view.json()["detail"]["code"] == "invalid_view"

    asyncio.run(scenario())
