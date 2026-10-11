"""HTTP request types for the agent research Tools.

The MCP server binds ``context`` from the trusted launcher; models never set it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DateContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    as_of: datetime

    @field_validator("as_of")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("as_of must include a timezone")
        return value.astimezone(UTC)


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    context: DateContext


class SourcesRequest(ResearchRequest):
    topic: str | None = None


class SearchRequest(ResearchRequest):
    query: str | None = None
    source: str | None = None
    filters: dict[str, Any] | None = None
    since: str | None = None
    until: str | None = None
    sort: Literal["relevance", "newest", "oldest"] | None = None
    versions: Literal["latest", "all"] | None = None
    limit: int | None = Field(default=None, ge=1, le=200)
    cursor: str | None = None


class ReadRequest(ResearchRequest):
    ref: str = Field(min_length=1)
    find: str | None = None
