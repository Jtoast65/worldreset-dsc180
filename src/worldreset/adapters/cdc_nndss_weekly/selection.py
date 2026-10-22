"""Deterministic request discovery shared by live acquisition and offline replay."""

from __future__ import annotations

import json
import re
from datetime import date
from urllib.parse import urlencode

from .parser import ParseError, periods, week_end

LONG = "x9gk-5huc"
PAGE_SIZE = 10000


def validate(selection):
    start, end = date.fromisoformat(selection["start"]), date.fromisoformat(selection["end"])
    if start > end or start.year < 2017:
        raise ValueError("invalid_selection_window")
    for table in selection.get("tables", []):
        if not re.fullmatch(r"[a-z0-9]{4}-[a-z0-9]{4}", table["id"]):
            raise ValueError("invalid_dataset_id")
        for week in table.get("weeks", []):
            week_end(table["year"], week)
    for url in selection.get("releases", []):
        if not re.fullmatch(r"https://stacks\.cdc\.gov/view/cdc/\d+", url):
            raise ValueError("invalid_release_url")
    return start, end


def metadata_url(dataset):
    return f"https://data.cdc.gov/api/views/{dataset}.json"


def catalog_url(offset):
    return "https://api.us.socrata.com/api/catalog/v1?" + urlencode(
        {
            "domains": "data.cdc.gov",
            "search_context": "data.cdc.gov",
            "q": "NNDSS",
            "limit": 1000,
            "offset": offset,
        }
    )


def tables(selection, read):
    start, end = validate(selection)
    if "tables" in selection:
        yield from selection["tables"]
        return
    for year in range(max(2022, start.year), end.year + 1):
        yield {"id": LONG, "year": year}
    if start.year > 2021:
        return
    offset = 0
    while True:
        artifact = read(catalog_url(offset), projection="catalog")
        data = json.loads(artifact.path.read_bytes())["data"]
        for entry in data["results"]:
            if not re.match(r"NNDSS\s*-\s*Table\b", entry["name"], re.IGNORECASE):
                continue
            if re.search(r"Table\s+III\.\s*Tuberculosis", entry["name"], re.IGNORECASE):
                continue  # Quarterly tables are a different product.
            years = [int(t) for t in entry["tags"] if re.fullmatch(r"20\d{2}", t)]
            if len(years) != 1:
                continue
            year = years[0]
            if max(2017, start.year) <= year <= min(2021, end.year):
                yield {"id": entry["id"], "year": year}
        offset += len(data["results"])
        if offset >= data["resultSetSize"]:
            break
        if not data["results"]:
            raise ParseError("incomplete_catalog_pagination")


def selected_weeks(selection, table):
    start, end = validate(selection)
    return [
        w
        for y, w in periods(start, end)
        if y == table["year"] and ("weeks" not in table or w in table["weeks"])
    ]


def data_url(table, mapping, weeks, offset):
    def literal(value):
        return "'" + str(value).replace("'", "''") + "'"

    fields = {mapping["year"], mapping["week"]}
    fields.update(v for v in (mapping["area"], mapping["disease"]) if v)
    for group in mapping["groups"].values():
        for metric in group.values():
            fields.update(metric.values())
    if not all(re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", f) for f in fields):
        raise ParseError("unsafe_schema_field")
    where = f"{mapping['year']}={literal(table['year'])} AND {mapping['week']} in ({','.join(literal(w) for w in weeks)})"
    for key, column in [("areas", mapping["area"]), ("diseases", mapping["disease"])]:
        if table.get(key):
            if not column:
                raise ParseError("unsupported_native_filter")
            where += f" AND {column} in ({','.join(literal(v) for v in table[key])})"
    return f"https://data.cdc.gov/resource/{table['id']}.json?" + urlencode(
        {
            "$select": ",".join(sorted(fields)),
            "$where": where,
            "$order": f"{mapping['year']},{mapping['week']},:id",
            "$limit": PAGE_SIZE,
            "$offset": offset,
        }
    )


def listing_url(year, week):
    return "https://stacks.cdc.gov/cbrowse?" + urlencode(
        {
            "parentId": "cdc:49375",
            "pid": "cdc:49375",
            "volume[]": year,
            "issue[]": week,
            "genre[]": "Weekly Tables",
            "maxResults": 100,
        }
    )


def mmwr_url(week):
    return f"https://www.cdc.gov/mmwr/volumes/66/wr/mm66{week:02d}md.htm"


def wanted_periods(selection):
    start, end = validate(selection)
    if "tables" in selection:
        return sorted(
            {(t["year"], w) for t in selection["tables"] for w in selected_weeks(selection, t)}
        )
    return list(periods(start, end))
