"""Render research responses as the compact text the model reads.

The structured response (HTTP JSON) stays the source of truth; these functions only
lay it out: one human date per item, a ``ref`` to pass back, the snippet or values,
and a single continuation line. Static rules live in the Tool descriptions instead.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

MAX_SECTIONS = 30
MAX_FOUND = 12          # matching lines listed for read(find=...)


def when(iso: str | None) -> str:
    """``2026-04-30T21:13:17+00:00`` -> ``2026-04-30 21:13:17Z``.

    Seconds appear only when non-zero, microseconds only when non-zero, so an end-of-day
    gate reads exactly (``2024-11-16 04:59:59.999999Z``) instead of a second early.
    """
    if not iso:
        return "?"
    instant = datetime.fromisoformat(iso)
    text = instant.strftime("%Y-%m-%d %H:%M")
    if instant.microsecond:
        text += instant.strftime(":%S.%f")
    elif instant.second:
        text += instant.strftime(":%S")
    return text + "Z"


def _day(iso: str) -> str:
    return when(iso)[:10]


def _split(visible: dict[str, Any]) -> str:
    """": 2 documents, 2 table rows" for a Source of documents with table rows, else nothing."""
    if "table_rows" not in visible:
        return ""
    return (f": {visible['documents']} document{'s' if visible['documents'] != 1 else ''}, "
            f"{visible['table_rows']} table row{'s' if visible['table_rows'] != 1 else ''}")


def _table_link(linked: dict[str, Any]) -> str:
    """Where a document's numbers are: how many rows, and the exact search that lists them."""
    count, call = linked["rows"], linked["search"]
    return (f"table: {count} row{'s' if count != 1 else ''} · search(source={json.dumps(call['source'])}, "
            f"filters={json.dumps(call['filters'], ensure_ascii=False)})")


def _scope_line(response: dict[str, Any]) -> str:
    scope = response["scope"]
    parts = [f"as of {when(response['as_of'])}"]
    if scope.get("source"):
        # How far the named Source reaches now: a "latest" value can be years old.
        visible = scope.get("visible")
        reach = (f"{visible['records']} visible{_split(visible)}, {_day(visible['first'])} → "
                 f"{_day(visible['last'])} UTC" if visible else "none visible yet")
        parts.append(f"source {scope['source']} ({reach})" if "visible" in scope else f"source {scope['source']}")
    else:
        parts.append("all document sources")
    if scope.get("query"):
        parts.append(f'query "{scope["query"]}"')
    if scope.get("filters"):
        # A containment filter reads 'company contains "tesla"'; every other one key=value.
        parts.append("filters " + ", ".join(
            f"{key} {value}" if str(value).startswith('contains "') else f"{key}={value}"
            for key, value in scope["filters"].items()))
    if scope.get("since") or scope.get("until"):
        parts.append(f"visible between {when(scope.get('since')) if scope.get('since') else '…'}"
                     f" and {when(scope.get('until')) if scope.get('until') else '…'}")
    if scope.get("versions") == "all":
        parts.append("all versions")
    elif scope.get("versions") == "latest":
        older = response.get("older_versions")
        parts.append(f'latest versions ({older} older hidden; versions="all" shows them)' if older
                     else "latest versions")
    if scope.get("order"):
        parts.append(scope["order"])
    return " · ".join(parts)


def _empty_lines(response: dict[str, Any]) -> list[str]:
    lines = ["No visible records match."]
    for key, values in (response.get("hints") or {}).items():
        shown = ", ".join(str(value) for value in values) if values else "none"
        lines.append(f"Values visible for {key}: {shown}.")
    lines.append("(No match here is not evidence that such data does not exist.)")
    return lines


def _more(response: dict[str, Any], tool: str) -> list[str]:
    if response.get("cursor"):
        return [f'next page: {tool}(cursor="{response["cursor"]}")']
    if response.get("ranked"):
        # The last page of a relevance order cut at the Retrievers' depth.
        return [(f"(the {response['ranked']} best of {response['total']} matches end here; narrow the query, "
                 'or sort "newest" or "oldest" to list every match)')]
    return []


def search_view(response: dict[str, Any]) -> str:
    if response["form"] == "table":
        return table_view(response)
    total = response["total"]
    head = _scope_line(response) + f" · {total} {'match' if total == 1 else 'matches'}"
    lines = [head]
    if not total:
        return "\n".join(lines + _empty_lines(response))
    offset = response.get("offset", 0)
    for number, item in enumerate(response["results"], offset + 1):
        lines.append(f"{number}. {item['title']}")
        meta = [f"ref {item['ref']}", f"visible {when(item['date'])}"
                + (f" ({item['date_note']})" if item.get("date_note") else "")]
        if item.get("relation"):
            meta.append(item["relation"])
        lines.append("   " + " · ".join(meta))
        if item.get("values"):
            lines.append(f"   values: {item['values']}")
        if item.get("table"):
            lines.append("   " + _table_link(item["table"]))
        if item.get("snippet"):
            lines.append(f"   {item['snippet']}")
        if item.get("image"):
            lines.append("   [image: read this ref to view it]")
    return "\n".join(lines + _more(response, "search"))


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        return "; ".join(_bucket(item) for item in value)
    if isinstance(value, str) and "T" in value and value[:4].isdigit() and len(value) >= 19:
        try:
            return when(value)
        except ValueError:
            return value
    return str(value)


def _bucket(item: Any) -> str:
    if isinstance(item, dict) and "source_range" in item:
        return f"{item['source_range']}: {item.get('probability_percent')}"
    return json.dumps(item, ensure_ascii=False, separators=(",", ":"))


def table_view(response: dict[str, Any]) -> str:
    total = response["total"]
    lines = [_scope_line(response) + f" · {total} {'row' if total == 1 else 'rows'}"]
    if not total:
        return "\n".join(lines + _empty_lines(response))
    if response.get("constants"):
        lines.append(" · ".join(f"{key} {value}" for key, value in response["constants"].items()))
    lines.append(" | ".join(response["columns"]))
    notes = response.get("visible_notes") or [None] * len(response["rows"])
    for row, note in zip(response["rows"], notes, strict=True):
        cells = [_cell(value) for value in row]
        if note:                      # the visible column is last: say which local day it closes
            cells[-1] += f" ({note})"
        lines.append(" | ".join(cells))
    if response.get("combined"):
        lines.append(" | ".join(_cell(value) for value in response["combined"])
                     + f"   ← {response['combined_note']}")
    return "\n".join(lines + _more(response, "search"))


def _values_lines(values: dict[str, Any]) -> list[str]:
    lines = ["values (complete):"]
    for key, value in values.items():
        if isinstance(value, dict) and isinstance(value.get("cells"), list):
            header = {k: v for k, v in value.items() if k != "cells"}
            lines.append(f"  {key}: " + json.dumps(header, ensure_ascii=False, separators=(",", ":")))
            for cell in value["cells"]:
                lines.append("    " + ", ".join(f"{k}={v}" for k, v in cell.items()))
        elif isinstance(value, list):
            lines.append(f"  {key}: " + " · ".join(_bucket(item) for item in value))
        elif isinstance(value, dict):
            lines.append(f"  {key}: " + json.dumps(value, ensure_ascii=False, separators=(",", ":")))
        else:
            lines.append(f"  {key}: {value}")
    return lines


def read_view(response: dict[str, Any]) -> str:
    lines = [response["title"]]
    meta = [f"ref {response['id']}", f"visible {when(response['date'])}"
            + (f" ({response['date_note']})" if response.get("date_note") else "")]
    if response.get("relation"):
        meta.append(response["relation"])
    lines.append(" · ".join(meta))
    if response.get("url"):
        lines.append(f"url {response['url']}")
    if response.get("table"):
        lines.append(_table_link(response["table"]))
    sections = response.get("sections") or []
    if sections:
        shown = sections[:MAX_SECTIONS]
        text = " · ".join(f"L{line} {title}" for title, line in shown)
        if len(sections) > len(shown):
            text += f" · (+{len(sections) - len(shown)} more; use find)"
        lines.append(f"sections: {text}")
    if response.get("note"):
        lines.append(response["note"])
    found = response.get("found")
    if found and len(found["lines"]) > 1:
        others = [number for number in found["lines"] if number != response.get("match")]
        tables = set(found.get("in_tables", ()))
        listed = ", ".join(f"L{number}" + (" (table)" if number in tables else "") for number in others[:MAX_FOUND])
        more = f" (+{len(others) - MAX_FOUND} more)" if len(others) > MAX_FOUND else ""
        lines.append(f'find "{found["text"]}" also matches {listed}{more}')
    span = response.get("lines")
    if span and span["total"]:
        lines.append(f"lines {span['from']}–{span['to']} of {span['total']}"
                     + (f" · match at L{response['match']}" if response.get("match") else ""))
        if response.get("pinned"):        # the table's header rows, far above the window
            lines.extend(f"L{number}: {text}" for number, text in response["pinned"])
            lines.append("…")
        lines.extend(f"L{number}: {text}" for number, text in response["content"])
    if response.get("values"):
        lines.extend(_values_lines(response["values"]))
    if response.get("image"):
        lines.append("[image attached]")
    if response.get("next"):
        lines.append(f'more: read(ref="{response["next"]}")')
    return "\n".join(lines)


def sources_view(response: dict[str, Any]) -> str:
    count = len(response["sources"])
    lines = [f"as of {when(response['as_of'])} · {count} source{'s' if count != 1 else ''}"]
    for item in response["sources"]:
        filters = ", ".join(f"{name} ({spec})" for name, spec in item["filters"].items())
        visible = item.get("visible")
        count = visible["records"] if visible else 0
        seen = (f"visible: {count} record{'s' if count != 1 else ''}{_split(visible)}, "
                f"{when(visible['first'])[:10]} → {when(visible['last'])[:10]} UTC"
                if visible and visible["records"] else "visible: none yet")
        extra = []
        if item["versions"] == "replace":
            extra.append("latest version by default")
        elif item["versions"] == "amend":
            extra.append("amendments shown next to originals")
        if item["form"] == "table":
            extra.append("returns a table")
        elif item.get("table_kinds"):
            extra.append("its numbers are a table: filter payload_kind " + " or ".join(item["table_kinds"]))
        lines.append(f"- {item['source']}: {item['name']}. {item['purpose']} Filters: {filters}. "
                     f"{seen}." + (f" ({'; '.join(extra)})" if extra else ""))
    return "\n".join(lines)


def argument_problems(errors: list[dict[str, Any]]) -> str:
    """Pydantic validation errors as one plain sentence without schema internals, e.g.
    "sort must be one of: relevance, newest, oldest." (``loc`` holds argument names only)."""
    problems = []
    for item in errors:
        name = ".".join(str(part) for part in item.get("loc", ())) or "the request"
        kind, context = item.get("type", ""), item.get("ctx") or {}
        if kind == "missing" and name == "the request":
            problems.append("the request needs a JSON body")
        elif kind == "json_invalid":
            problems.append("the request body is not valid JSON")
        elif kind == "value_error":               # a validator's own sentence, without pydantic's prefix
            problems.append(str(item.get("msg", "invalid value")).removeprefix("Value error, "))
        elif kind == "literal_error":
            choices = re.findall(r"'([^']*)'", str(context.get("expected", "")))
            problems.append(f"{name} must be one of: {', '.join(choices)}")
        elif kind == "missing":
            problems.append(f"{name} is required")
        elif kind in ("int_parsing", "int_type", "int_from_float"):
            problems.append(f"{name} must be a whole number")
        elif kind in ("less_than_equal", "less_than"):
            problems.append(f"{name} must be at most {context.get('le', context.get('lt'))}")
        elif kind in ("greater_than_equal", "greater_than"):
            problems.append(f"{name} must be at least {context.get('ge', context.get('gt'))}")
        elif kind == "dict_type":
            problems.append(f"{name} must be an object"
                            + (', e.g. {"subreddit": "worldnews"}' if name == "filters" else ""))
        elif kind == "string_type":
            problems.append(f"{name} must be text")
        elif kind == "string_too_short":
            problems.append(f"{name} must not be empty")
        elif kind == "extra_forbidden":
            problems.append(f"{name} is not an argument")
        else:
            problems.append(f"{name}: {item.get('msg', 'invalid value')}")
    return "; ".join(problems) + "."


def error_view(code: str, message: str, retry: dict[str, Any] | None = None) -> str:
    text = f"Error ({code}): {message}"
    if retry:
        arguments = ", ".join(f"{key}={json.dumps(value, ensure_ascii=False)}"
                              for key, value in retry.get("arguments", {}).items())
        text += f" Try: {retry['tool']}({arguments})"
    return text
