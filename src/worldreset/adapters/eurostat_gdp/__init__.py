"""Eurostat GDP vintages (ei_na_q_vtg) (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"Real GDP EA SCA 2025:Q1, vintage 2025-10-20"; None for a payload without its keys (the
    registry calls every title on an empty payload)."""
    p = record.payload
    if not p.get("geo") or not p.get("quarter") or not p.get("revdate"):
        return None
    return f"Real GDP {p['geo']} {p.get('s_adj') or ''} {p['quarter']}, vintage {p['revdate']}"


SPEC = SourceSpec(
    source_id="eurostat-gdp",
    adapter="EurostatGdpAdapter",
    catalog={
        "name": "Eurostat GDP vintages (euro area and EU real GDP, ei_na_q_vtg)",
        "topics": ["GDP", "GDP growth", "economic growth", "real GDP", "euro area", "eurozone",
                   "EU", "output", "recession", "national accounts", "quarterly growth",
                   "Eurostat", "revisions", "vintages"],
        "purpose": "Euro area and EU quarterly real GDP (chain-linked volumes, million euro) as "
                   "each Eurostat vintage (REVDATE) printed it, with q/q and y/y growth in % "
                   "computed inside that vintage: on a GDP release day they reproduce the printed "
                   "growth (t+30 flash, t+45, t+65). A row appears only when its value changed. "
                   "The t+30 flashes of 2025-04-30 and 2026-04-30 have no vintage here.",
        "fields": {
            "geo": field("string", "Area: EA = Euro area (changing composition), EU = European "
                         "Union (changing composition)", fmt="upper"),
            "s_adj": field("string", "Adjustment: SCA = Seasonally and calendar adjusted, NSA = "
                           "Unadjusted", fmt="upper"),
            "unit": field("string", "Unit: CLV05_MEUR = Chain-linked volumes (2005), million euro",
                          fmt="upper"),
            "na_item": field("string", "National accounts item: B1GQ = Gross domestic product at "
                             "market prices", fmt="upper"),
            "quarter": field("string", "Quarter measured, e.g. 2025:Q1", fmt="quarter"),
            "revdate": field("string", "Vintage (REVDATE) YYYY-MM-DD: the day Eurostat stored "
                             "this value", fmt="date"),
            "revdate_kind": field("string", "gdp_release (a GDP news release that day), "
                                  "database_update (no release) or vintage_ahead_of_release (a "
                                  "vintage holding a quarter released later; it opens with that "
                                  "release)", fmt="lower"),
            "estimate": field("string", "The release's estimate: t+30, t+45 or t+65 (null on a "
                              "database update)", fmt="lower"),
        },
        "time_semantics": "A vintage is visible at 11:00 Luxembourg on a GDP release day, "
                          "otherwise at the end of its REVDATE in Luxembourg, and never before "
                          "the release of the newest quarter it holds.",
        "versions": "replace", "version_fields": ["revdate"], "form": "table",
        "vertical": "statistics",
        # One card per area and adjustment: the Source holds one item (B1GQ) in one unit.
        "naming": {"key": ["geo", "s_adj"],
                   "label": "Eurostat real GDP and growth, {geo_label}, {s_adj_label}"},
        "table": {"columns": [("quarter", "quarter"), ("geo", "geo"), ("adjustment", "s_adj"),
                              ("vintage", "revdate"), ("level", "value"),
                              ("q/q %", "growth_qoq_pct"), ("y/y %", "growth_yoy_pct"),
                              ("vintage kind", "revdate_kind"), ("estimate", "estimate"),
                              ("release", "release_code")],
                  "constants": ["na_item_label", "unit_label"],
                  "order": ["geo", "s_adj", "quarter", "revdate"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
