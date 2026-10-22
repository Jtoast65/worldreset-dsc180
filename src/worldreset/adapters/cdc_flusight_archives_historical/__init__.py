"""FluSight forecasts as a time-gated numeric table."""

from worldreset.adapters.spec import PayloadShape, SourceSpec, field


def title(record):
    p = record.payload
    return " ".join(str(p.get(k, "")) for k in ("model", "target", "location", "issue_date"))


SPEC = SourceSpec(
    source_id="cdc-flusight-archives-historical",
    adapter="CdcFlusightArchivesHistoricalAdapter",
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
    catalog={
        "name": "FluSight historical forecasts",
        "topics": ["health", "influenza", "forecasts"],
        "purpose": "Model forecasts with original values and evidence-backed Vintages.",
        "fields": {
            key: field("string", key)
            for key in [
                "model",
                "product",
                "issue_date",
                "location",
                "target",
                "target_end_date",
                "output_type",
                "output_type_id",
                "commit",
                "license_status",
            ]
        },
        "time_semantics": "First-parent GitHub-signed commit time when verified; exact capture otherwise.",
        "versions": "replace",
        "version_fields": ["commit"],
        "form": "table",
        "table": {
            "columns": [
                ("issue", "issue_date"),
                ("model", "model"),
                ("location", "location"),
                ("target", "target"),
                ("type", "output_type"),
                ("output", "output_type_id"),
                ("value", "value"),
            ],
            "constants": ["product"],
            "order": ["issue_date", "model", "location"],
        },
    },
)
