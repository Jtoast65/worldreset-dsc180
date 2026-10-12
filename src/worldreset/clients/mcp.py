"""Three model-facing research Tools (search, read, sources) through the actual MCP SDK.

The trusted launcher binds the As-of time; no Tool schema exposes it. Each result is
the server-rendered text the model reads; the trusted Receipt (with the Environment
identity) travels in ``CallToolResult._meta`` for the harness and never in content.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.types import CallToolResult, ImageContent, TextContent
from pydantic import ValidationError

from worldreset.clients.http import WorldResetClient, WorldResetHTTPError
from worldreset.research.render import argument_problems, when

RECEIPT_KEY = "org.worldreset/receipt"

SEARCH_DESCRIPTION = """Search or list historical records visible at this session's date (fixed; you cannot change it).
- query: words to rank by relevance. Without a query, records are listed newest first; a numeric source returns one table in its natural order.
- source: limit to one source. Without it, all document sources are searched; a numeric source, which returns a table, must be named.
- filters: values for the named source's fields; natural spellings work, e.g. {"subreddit": "WorldNews"} or {"capture_day": "2026/8/1"}. A list means any of; {"from": a, "to": b} is an inclusive range; a date alone on a time field means that whole UTC day, e.g. {"edited_at": "2026-08-01"}. A filter shown as "any part of the name" matches any part of it, ignoring case.
- since / until: only records that became visible in that window (date or ISO time, UTC).
- sort: "relevance" (the default with a query), or "newest" / "oldest" by when records became visible ("newest" is the default without a query; tables keep their natural order unless sort is given).
- versions: revised sources show the latest visible version; versions="all" shows every version, and naming a version in filters (a vintage, a survey) shows that one. Filing amendments are shown next to the filing they amend, with the sentence that says what they change.
- limit: 10 results per page by default (up to 50; tables 100, up to 200). Continue with search(cursor=...) alone.
Each result has a ref; pass it to read. A table row has no ref and is complete as shown: cite it by source and key columns, e.g. "<source> <period> vintage <YYYY-MM>". "visible" is when the record became visible here, which can be later than the publisher's own date; "(end of 2024-11-15 New York)" after it means the source dates the record to that local day, and it is shown from that day's end. No results means nothing visible matches, not that it does not exist."""

READ_DESCRIPTION = """Open a record by the ref that search returned. "<id>#L<n>" opens around line n, from its table's header or a few lines before it, and marks the match; "<id>#L<a>-L<b>" shows exactly lines a to b, a page at most, and its more: pages on from there; find="text" jumps to the first line containing that text at or after the ref's line (else from the top) and lists the other lines that contain it.
Returns numbered lines (about 6,000 characters) with the record's sections and a "more:" ref to continue, or the image. Numeric sources are complete in search's tables.
Cite evidence as the ref with line numbers, e.g. reddit-submissions:<fullname>:<version>#L12-L14."""

SOURCES_DESCRIPTION = """List sources with their purpose, filters and the date range visible at this session's date.
Optional: search works without it. topic narrows the list, e.g. "news"."""


def session_line(as_of: datetime) -> str:
    """The session's fixed date, stated in every Tool description so plans can use it
    (seconds only when non-zero, so it agrees with the first line of every result)."""
    return f"This session's date: {when(as_of.astimezone(UTC).isoformat())[:-1]} UTC; nothing after it is visible."


def _text(view: str, receipt: dict[str, Any] | None = None, *, error: bool = False,
          image: dict[str, Any] | None = None) -> CallToolResult:
    content: list[TextContent | ImageContent] = [TextContent(type="text", text=view)]
    if image:
        content.append(ImageContent(type="image", data=image["base64"], mime_type=image["media_type"]))
    return CallToolResult(content=content, is_error=error,
                          meta={RECEIPT_KEY: receipt} if receipt else None)


class ResearchMCPServer(MCPServer):
    async def call_tool(self, name: str, arguments: dict[str, Any], context: Any = None) -> Any:
        """SDK-level argument failures also come back as one readable error line."""
        tool = next((item for item in await self.list_tools() if item.name == name), None)
        if tool is not None:
            # The SDK would silently drop an argument the schema does not name.
            known = set(tool.input_schema.get("properties", {}))
            unknown = sorted(set(arguments) - known)
            if unknown:
                return _text(f"Error (invalid_request): {', '.join(unknown)} "
                             f"{'is not an argument' if len(unknown) == 1 else 'are not arguments'} "
                             f"of {name}; it takes: {', '.join(sorted(known))}.", error=True)
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as error:
            if isinstance(error, UnexpectedToolError):
                return _text("Error (service_error): the tool could not complete the request; "
                             "retry once, then report the limitation.", error=True)
            if isinstance(error.__cause__, ValidationError):
                return _text("Error (invalid_request): "
                             + argument_problems(error.__cause__.errors()), error=True)
            if tool is None:
                return _text(f"Error (unknown_tool): there is no tool {name!r}; "
                             "the tools are search, read and sources.", error=True)
            reason = " ".join(str(error).split())[:300]
            return _text(f"Error (invalid_request): {reason}", error=True)


async def _call(response: Awaitable[dict[str, Any]]) -> CallToolResult:
    try:
        result = await response
    except WorldResetHTTPError as error:
        return _text(error.view, error=True)
    except httpx.RequestError:
        return _text("Error (service_unavailable): the research service could not be reached; "
                     "retry once, then report the limitation.", error=True)
    return _text(result["view"], result.get("receipt"), image=result.get("image"))


def create_mcp_server(http_client: WorldResetClient, *, trusted_as_of: str,
                      source_guide: str | None = None) -> MCPServer:
    """Bind time outside every model-controlled schema.

    The fixed date is stated in each Tool description (it is not an argument).
    ``source_guide`` (one line per Source, fetched by the launcher at the same As-of
    time) is appended to the search description so no discovery call is needed.
    """
    instant = datetime.fromisoformat(trusted_as_of)
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("WORLDRESET_AS_OF must include a timezone")
    as_of = instant.astimezone(UTC).isoformat()
    server = ResearchMCPServer("worldreset-research")
    session = "\n" + session_line(instant)
    guide = f"\nSources:\n{source_guide}" if source_guide else "\nCall sources() to list the sources."

    @server.tool(name="search", description=SEARCH_DESCRIPTION + session + guide, structured_output=False)
    async def search(query: str | None = None, source: str | None = None,
                     filters: dict[str, Any] | None = None, since: str | None = None,
                     until: str | None = None,
                     sort: Literal["relevance", "newest", "oldest"] | None = None,
                     versions: Literal["latest", "all"] | None = None,
                     limit: int | None = None, cursor: str | None = None) -> CallToolResult:
        return await _call(http_client.search(as_of=as_of, query=query, source=source, filters=filters,
                                              since=since, until=until, sort=sort, versions=versions,
                                              limit=limit, cursor=cursor))

    @server.tool(name="read", description=READ_DESCRIPTION + session, structured_output=False)
    async def read(ref: str, find: str | None = None) -> CallToolResult:
        return await _call(http_client.read(as_of=as_of, ref=ref, find=find))

    @server.tool(name="sources", description=SOURCES_DESCRIPTION + session, structured_output=False)
    async def sources(topic: str | None = None) -> CallToolResult:
        return await _call(http_client.sources(as_of=as_of, topic=topic))

    return server


def source_guide(sources_response: dict[str, Any]) -> str:
    """Compact Source lines for the search description, from one ``/v0/sources`` response."""
    lines = []
    for item in sources_response["sources"]:
        kind = " Numeric: returns a table." if item["form"] == "table" else ""
        if item.get("table_kinds"):
            # A Source of documents and their numbers: the rows only when asked for by kind.
            kind = (" Its numbers are a table: filter payload_kind "
                    + " or ".join(item["table_kinds"]) + ".")
        visible = item.get("visible")
        # How far each Source reaches at the session's date: a "latest" value can be years old.
        count = visible["records"] if visible else 0
        reach = (f" Visible: {count} record{'s' if count != 1 else ''}, {when(visible['first'])[:10]} → "
                 f"{when(visible['last'])[:10]} UTC." if visible else " Visible: none yet.")
        # Say how a value is written when that is not plain text or a number ("2024:Q3").
        filters = ", ".join(name if label in ("text", "number") else f"{name} ({label})"
                            for name, label in item["filters"].items())
        lines.append(f"- {item['source']}: {item['purpose']} Filters: {filters}.{kind}{reach}")
    return "\n".join(lines)


def main() -> None:
    """Run stdio MCP; the trusted launcher supplies the URL, API key and As-of time."""
    api_key = os.environ.get("WORLDRESET_API_KEY")
    as_of = os.environ.get("WORLDRESET_AS_OF")
    if not api_key or not as_of:
        raise SystemExit("Set WORLDRESET_API_KEY and WORLDRESET_AS_OF before starting MCP.")
    url = os.environ.get("WORLDRESET_URL", "http://127.0.0.1:18780")
    guide = None
    try:
        with httpx.Client(base_url=url, headers={"X-API-Key": api_key}, timeout=180) as sync:
            response = sync.post("/v0/sources", json={"context": {"as_of": as_of}})
            response.raise_for_status()
            guide = source_guide(response.json())
    except httpx.HTTPError:
        guide = None     # the description then points to sources()
    client = WorldResetClient(url, api_key)
    create_mcp_server(client, trusted_as_of=as_of, source_guide=guide).run(transport="stdio")


if __name__ == "__main__":
    main()
