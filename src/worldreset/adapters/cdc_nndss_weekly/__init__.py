"""CDC weekly provisional notifiable disease tables, across schema eras."""

from worldreset.adapters.spec import PayloadShape, SourceSpec, field


def title(record):
    p = record.payload
    return f"NNDSS {p.get('disease', '')} — {p.get('area', '')} {p.get('year', '')}-W{p.get('mmwr_week', '')}"


SPEC = SourceSpec(
    source_id="cdc-nndss-weekly",
    adapter="CdcNndssWeeklyAdapter",
    title=title,
    catalog={
        "name": "CDC NNDSS weekly tables",
        "topics": ["health", "notifiable diseases"],
        "purpose": "Frozen provisional disease-area-week counts, with each release dated from its own evidence.",
        "fields": {
            "disease": field("string", "Normalized disease label; subtypes remain distinct."),
            "area": field(
                "string",
                "Normalized reporting area; national, regional and jurisdiction rows are not additive.",
            ),
            "year": field("integer", "MMWR reporting year."),
            "mmwr_week": field(
                "integer", "MMWR week number, using Sunday-start CDC weeks rather than ISO weeks."
            ),
            "week_ending": field(
                "string", "Observed Saturday, never the visibility gate.", fmt="date"
            ),
            "publication_day": field(
                "string", "Evidence-backed publication date in New York.", fmt="date"
            ),
            "original_schema": field("string", "Original layout, reporting year and dataset ID."),
            "current_week": field(
                "integer", "Current-week count; null when flagged or absent.", unit="cases"
            ),
            "cumulative_ytd": field(
                "integer", "Cumulative count in the current MMWR year.", unit="cases"
            ),
            "prior_year_ytd": field(
                "integer",
                "Comparable prior-year cumulative count, not the prior annual total.",
                unit="cases",
            ),
            "maximum_52_weeks": field(
                "integer", "Maximum case count in the preceding 52 weeks.", unit="cases"
            ),
            "provisional": field(
                "boolean", "True: these are provisional weekly counts, not annual finalized totals."
            ),
        },
        "time_semantics": "New York day-end: 2017 MMWR article publication; 2018–2024 Stacks citation date; 2025+ PDF local CreationDate day plus one. Missing evidence becomes Gaps.",
        "versions": "replace",
        "version_fields": ["publication_day"],
        "form": "table",
        "table": {
            "columns": [
                ("Disease", "disease"),
                ("Area", "area"),
                ("Year", "year"),
                ("MMWR week", "mmwr_week"),
                ("Current week", "current_week"),
                ("YTD", "cumulative_ytd"),
                ("Prior YTD", "prior_year_ytd"),
                ("52-week max", "maximum_52_weeks"),
                ("Flags", "flags"),
                ("Publication", "publication_day"),
            ],
            "order": ["year", "mmwr_week", "disease", "area", "publication_day"],
            "constants": {"provisional": True},
        },
    },
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
