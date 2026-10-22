"""Real raw → Adapter → published searchable Record Vintage acceptance checks."""

from datetime import timedelta

from worldreset.research.models import SearchRequest


def check_vintages(service, run):
    by_key = {}
    for record in run.records:
        by_key.setdefault(record.logical_key, []).append(record)
    for records in by_key.values():
        records.sort(key=lambda r: r.native_order)
        if len(records) >= 2 and records[0].payload["value"] != records[-1].payload["value"]:
            first, later = records[0], records[-1]
            break
    else:
        raise AssertionError("sample must contain a changed numeric value")
    filters = {
        k: first.payload[k]
        for k in [
            "model",
            "issue_date",
            "target",
            "location",
            "target_end_date",
            "output_type",
            "output_type_id",
        ]
    }

    def ids(when, versions="latest"):
        response = service.search(
            SearchRequest(
                context={"as_of": when},
                source=run.source_id,
                filters=filters,
                versions=versions,
                limit=200,
            )
        )
        return response["record_ids"]

    assert first.record_id not in ids(first.available_at - timedelta(microseconds=1))
    assert ids(first.available_at) == [first.record_id]
    assert ids(later.available_at - timedelta(microseconds=1)) == [first.record_id]
    assert ids(later.available_at) == [later.record_id]
    assert set(ids(later.available_at, "all")) == {first.record_id, later.record_id}
    return {
        "source": run.source_id,
        "filters": filters,
        "first_value": first.payload["value"],
        "later_value": later.payload["value"],
        "first_available_at": first.available_at.isoformat(),
        "later_available_at": later.available_at.isoformat(),
        "checks_passed": 5,
    }
