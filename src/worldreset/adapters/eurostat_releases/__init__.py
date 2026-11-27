"""Eurostat euro-indicator releases and HICP first prints (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """A release's own title; for an HICP row "HICP Energy (NRG), Euro area (EA) 2025-12, FIN".
    The registry calls every title on an empty payload too, hence the ``get``."""
    p = record.payload
    if record.payload_kind == "hicp":
        return (f"HICP {p.get('coicop_label')} ({p.get('coicop')}), {p.get('geo_label')} "
                f"({p.get('geo')}) {p.get('month')}, {p.get('release')}")
    return p.get("title")


SPEC = SourceSpec(
    source_id="eurostat-releases",
    adapter="EurostatReleasesAdapter",
    catalog={
        "name": "Eurostat euro-indicator releases and HICP inflation first prints",
        "topics": ["inflation", "euro area inflation", "HICP", "consumer prices", "core inflation",
                   "flash estimate", "GDP", "GDP growth", "unemployment", "euro area", "EU",
                   "Eurostat", "euro indicators", "economic releases", "energy prices",
                   "food prices", "services inflation"],
        "purpose": "Every Eurostat euro-indicator news release (inflation, GDP, unemployment, "
                   "industrial production, retail trade, trade ...) as a document, published at "
                   "11:00 Luxembourg, with later corrections as later versions; and, as a table, "
                   "the HICP inflation rows each flash and final release prints: annual rate (y/y "
                   "inflation), monthly rate (m/m) and index for the ten flash aggregates, every "
                   "geo, as first printed, with dated corrections as later versions. List the "
                   "rows with payload_kind=hicp.",
        "fields": {
            "release_code": field("string", "Eurostat release code, e.g. 2-19012026-ap; a release "
                                  "and the HICP rows it printed share it", fmt="lower"),
            "release": field("string", "Release type: FLS (flash HICP estimate), FIN (final HICP), "
                             "t+30 / t+45 / t+65 (GDP preliminary flash, flash, regular estimate); "
                             "null for other releases", match="contains"),
            "release_day": field("string", "Publication day YYYY-MM-DD", fmt="date"),
            "month": field("string", "HICP reference month YYYY-MM", fmt="month"),
            "coicop": field("string", "HICP aggregate: CP00 All-items HICP (headline inflation), "
                            "TOT_X_NRG_FOOD All-items excl. energy, food, alcohol and tobacco (core), "
                            "TOT_X_NRG excl. energy, TOT_X_NRG_FOOD_NP excl. energy and unprocessed "
                            "food, FOOD Food, alcohol and tobacco, FOOD_P processed food, FOOD_NP "
                            "unprocessed food, NRG Energy, IGD_NNRG Non-energy industrial goods, "
                            "SERV Services", fmt="upper"),
            "geo": field("string", "Geography: EA euro area (changing composition), EA20/EA21 "
                         "fixed, EU27_2020 EU, or a country code (DE Germany, FR France ...)",
                         fmt="upper"),
        },
        "time_semantics": "A release and its HICP rows are visible at its feed publication time, "
                          "11:00 Luxembourg; a re-uploaded PDF at its upload time; a corrigendum at "
                          "the time its box states; a dataset correction at the end of the day "
                          "Eurostat states, in Luxembourg.",
        "versions": "replace", "version_fields": ["release", "release_code"],
        "form": "documents",
        # A release is a document; the HICP rows it prints are measured values.
        "vertical": "documents", "vertical_of": {"hicp": "statistics"},
        "table_kinds": ["hicp"], "table_link": "release_code",
        # One card per area and aggregate, a flash and a final print alike, in Eurostat's words.
        "naming": {"key": ["payload_kind", "geo", "coicop"],
                   "label": "Eurostat HICP inflation, {coicop_label}: {geo_label}"},
        "table": {"columns": [("month", "month"), ("release", "release"), ("coicop", "coicop"),
                              ("aggregate", "coicop_label"), ("geo", "geo"), ("area", "geo_label"),
                              ("y/y %", "annual_rate"), ("m/m %", "monthly_rate"),
                              ("index", "index"), ("index base", "index_base"),
                              ("release code", "release_code"),
                              ("proof", "proof")],
                  "constants": [], "order": ["month", "release", "geo", "coicop"]},
    },
    title=title,
    shape=PayloadShape("text", body_field="text", url_fields=("url", "provenance.url"),
                       title_field="title"),
)
