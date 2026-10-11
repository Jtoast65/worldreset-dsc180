"""Stateless, time-gated HTTP access to the nine bounded Source slices.

Agent research routes (`/v0/sources`, `/v0/search`, `/v0/read`) return structured
fields, the rendered `view` a model reads, and a trusted `receipt`. The legacy
raw-payload routes (`/v0/records/list|get|image`) are kept for trusted callers.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from secrets import token_urlsafe
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, field_validator

from worldreset.adapters.registry import source_ids
from worldreset.core.models import model_record_view
from worldreset.research import render
from worldreset.research.models import ReadRequest, SearchRequest, SourcesRequest
from worldreset.research.retrieval import RetrievalSettings
from worldreset.research.service import ResearchError, ResearchService
from worldreset.storage.record_store import RecordStore

POLICY_VERSION = "available-at-v0"
IMPLEMENTATION_ID = "records-read-v0"
MAX_PAGE_SIZE = 100


class DateContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: datetime

    @field_validator("as_of")
    @classmethod
    def utc_instant(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("as_of must include a timezone")
        return value.astimezone(UTC)


class BrowseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context: DateContext
    source_id: str
    limit: int = 20
    cursor: str | None = None

    @field_validator("limit")
    @classmethod
    def bounded_page(cls, value: int) -> int:
        if not 1 <= value <= MAX_PAGE_SIZE:
            raise ValueError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
        return value


class GetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context: DateContext
    record_id: str


@dataclass(frozen=True)
class CursorState:
    source_id: str
    as_of: datetime
    limit: int
    offset: int
    environment_version: str


def _record_view(record: Any) -> dict[str, Any]:
    """Return only a visible Record's identity, time, and typed payload."""
    return jsonable_encoder(model_record_view(record))


def _receipt(as_of: datetime, environment_version: str) -> dict[str, Any]:
    return {
        "effective_as_of": as_of.isoformat(),
        "environment_manifest_id": environment_version,
        "policy_version": POLICY_VERSION,
        "implementation_id": IMPLEMENTATION_ID,
    }


def _model_receipt(as_of: datetime, visible_view_id: str | None = None) -> dict[str, Any]:
    result = {
        "effective_as_of": as_of.isoformat(),
        "policy_version": POLICY_VERSION,
        "implementation_id": IMPLEMENTATION_ID,
    }
    if visible_view_id is not None:
        result["visible_view_id"] = visible_view_id
    return result


def _record_view_id(record: Any) -> str:
    """A get view identity depends on the visible Record, never the future head."""
    body = json.dumps(_record_view(record), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def _visible(record: Any, as_of: datetime, source_id: str | None = None) -> bool:
    return (record.source_id in source_ids() and record.available_at <= as_of
            and (source_id is None or record.source_id == source_id))


def create_app(store: RecordStore, *, api_key: str, settings: RetrievalSettings | None = None) -> FastAPI:
    """Build read-only service; a fresh request resolves the head once. ``settings`` is the
    trusted retrieval configuration; when None, the environment is read once, now."""
    app = FastAPI(title="WorldReset records read")
    cursors: dict[str, CursorState] = {}
    research = ResearchService(store, settings=settings)

    @app.exception_handler(ResearchError)
    async def research_error(_: Request, error: ResearchError) -> JSONResponse:
        return JSONResponse(status_code=error.status, content=error.body())

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
        # loc starts with "body"; the rest names the argument ("limit", "context.as_of").
        message = render.argument_problems([{**item, "loc": item["loc"][1:]} for item in error.errors()])
        return JSONResponse(status_code=422, content={
            "error": {"code": "invalid_request", "message": message},
            "view": render.error_view("invalid_request", message)})

    def authenticate(key: str | None) -> None:
        if key != api_key:
            raise HTTPException(status_code=401, detail={"code": "unauthorized", "message": "Unauthorized."})

    @app.post("/v0/sources")
    def research_sources(request: SourcesRequest, x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        authenticate(x_api_key)
        return research.sources(request)

    @app.post("/v0/search")
    def research_search(request: SearchRequest, x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        authenticate(x_api_key)
        return research.search(request)

    @app.post("/v0/read")
    def research_read(request: ReadRequest, x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        authenticate(x_api_key)
        return research.read(request)

    @app.post("/v0/records/list")
    def browse_records(request: BrowseRequest, x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        authenticate(x_api_key)
        if request.source_id not in source_ids():
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Source not found."})
        as_of = request.context.as_of
        if request.cursor is None:
            # The default head is read once. Every subsequent store call is pinned to it.
            environment_version = store.resolve().environment_version
            offset = 0
        else:
            state = cursors.get(request.cursor)
            if state is None:
                raise HTTPException(status_code=410, detail={"code": "cursor_expired", "message": "Start a new query."})
            if (state.source_id, state.as_of, state.limit) != (request.source_id, as_of, request.limit):
                raise HTTPException(status_code=400, detail={"code": "invalid_request", "message": "Cursor and query differ."})
            environment_version, offset = state.environment_version, state.offset
            try:
                store.resolve(environment_version)
            except (FileNotFoundError, KeyError, ValueError) as error:
                raise HTTPException(status_code=409, detail={"code": "invalid_view", "message": "Start a new query."}) from error

        page = store.browse(
            source_id=request.source_id,
            as_of=as_of,
            limit=request.limit,
            offset=offset,
            environment_version=environment_version,
        )
        if any(not _visible(record, as_of, request.source_id) for record in page.records):
            raise RuntimeError("RecordStore returned an out-of-scope or future Record")
        next_cursor = None
        if page.next_offset is not None:
            next_cursor = token_urlsafe(24)
            cursors[next_cursor] = CursorState(
                request.source_id, as_of, request.limit, page.next_offset, environment_version
            )
        return {
            "data": {
                "records": [_record_view(record) for record in page.records],
                "total_count": page.total,
                "next_cursor": next_cursor,
            },
            "receipt": _receipt(as_of, environment_version),
            "model_receipt": _model_receipt(as_of, page.visible_view_id),
        }

    @app.post("/v0/records/get")
    def get_record(request: GetRequest, x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        authenticate(x_api_key)
        as_of = request.context.as_of
        environment_version = store.resolve().environment_version
        record = store.get(
            record_id=request.record_id, as_of=as_of, environment_version=environment_version
        )
        if record is None or not _visible(record, as_of):
            # The same status, wording, and shape covers hidden and unknown IDs.
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Record not found."})
        return {
            "data": {"record": _record_view(record)},
            "receipt": _receipt(as_of, environment_version),
            "model_receipt": _model_receipt(as_of, _record_view_id(record)),
        }

    @app.post("/v0/records/image")
    def get_image(request: GetRequest, x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        """Read PNG bytes only after the corresponding image Record passes the time gate."""
        authenticate(x_api_key)
        as_of = request.context.as_of
        environment_version = store.resolve().environment_version
        record = store.get(record_id=request.record_id, as_of=as_of,
                           environment_version=environment_version)
        if record is None or not _visible(record, as_of) or record.payload_kind != "image":
            raise HTTPException(status_code=404,
                                detail={"code": "not_found", "message": "Record not found."})
        attachment = record.payload.get("attachment", {})
        digest = attachment.get("sha256")
        if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or attachment.get("media_type") != "image/png"):
            raise RuntimeError("visible image has invalid attachment metadata")
        image_path = store.root / "attachments" / f"{digest}.png"
        image_bytes = image_path.read_bytes()
        if (len(image_bytes) != attachment.get("bytes")
                or hashlib.sha256(image_bytes).hexdigest() != digest):
            raise RuntimeError("visible image attachment differs from its Record")
        return {
            "data": {"record_id": record.record_id, "media_type": "image/png",
                     "base64": base64.b64encode(image_bytes).decode("ascii")},
            "receipt": _receipt(as_of, environment_version),
            "model_receipt": _model_receipt(as_of, _record_view_id(record)),
        }

    return app
