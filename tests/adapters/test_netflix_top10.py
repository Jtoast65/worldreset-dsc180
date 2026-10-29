"""Netflix Top 10: launch weeks, the views metric, a DST Tuesday, a revision and a dropped row."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from worldreset.adapters.capture import record_capture
from worldreset.adapters.netflix_top10.adapter import NetflixTop10Adapter, week_gate
from worldreset.core.models import TOMBSTONE, Record, reason_code

WHEN = {
    "launch": "2021-11-16T22:24:32Z",
    "revised": "2021-12-08T04:33:57Z",
    "views": "2023-06-21T07:40:03Z",
    "dst": "2024-03-19T20:18:20Z",
    "page": "2025-06-18T15:00:00Z",
    "later": "2025-07-01T12:00:00Z",
    "countries": "2024-03-19T20:18:19Z",
}


def _tsv(header: str, *rows: str) -> bytes:
    return (header + "\n" + "\n".join(rows) + "\n").encode()


OLD = "week\tcategory\tweekly_rank\tshow_title\tseason_title\tweekly_hours_viewed\tcumulative_weeks_in_top_10"
NEW = OLD + "\truntime\tweekly_views"
COUNTRY = ("country_name\tcountry_iso2\tweek\tcategory\tweekly_rank\tshow_title\tseason_title\t"
           "cumulative_weeks_in_top_10")


def _save(raw_root: Path, filename: str, body: bytes) -> None:
    record_capture(raw_root, filename, f"https://example.test/{filename}", body,
                   captured_at=datetime(2026, 10, 29, tzinfo=UTC), content_type="text/tab-separated-values")


def write_sample(raw_root: Path) -> dict:
    """Synthetic snapshots: a launch row, its revision, a views week, a DST week and a country row."""
    _save(raw_root, "global/launch.tsv", _tsv(
        OLD,
        "2021-10-31\tFilms (English)\t8\tBloodshot\tN/A\t5590000\t1",
        "2021-10-31\tFilms (English)\t1\tArmy of Thieves\tN/A\t49640000\t1",
    ))
    _save(raw_root, "global/revised.tsv", _tsv(
        OLD,
        "2021-10-31\tFilms (English)\t8\tBloodshot\tN/A\t5600000\t1",
        "2021-10-31\tFilms (English)\t1\tArmy of Thieves\tN/A\t49640000\t1",
    ))
    _save(raw_root, "global/views.tsv", _tsv(
        NEW,
        "2021-10-31\tFilms (English)\t8\tBloodshot\tN/A\t5600000\t1\t1.8\t999\t",
        "2021-10-31\tFilms (English)\t1\tArmy of Thieves\tN/A\t49640000\t1\t2.1\t\t",
        "2023-06-18\tFilms (English)\t1\tExtraction 2\tN/A\t88400000\t1\t2.0667\t42800000",
    ))
    _save(raw_root, "global/dst.tsv", _tsv(
        NEW,
        "2021-10-31\tFilms (English)\t8\tBloodshot\tN/A\t5600000\t1\t1.8\t999",
        "2023-06-18\tFilms (English)\t1\tExtraction 2\tN/A\t88400000\t1\t2.0667\t42800000",
        "2024-03-10\tFilms (English)\t1\tDamsel\tN/A\t64800000\t1\t1.8333\t35300000",
        "2025-06-15\tFilms (English)\t1\tExample 2025\tN/A\t1000\t1\t1\t500",
    ))
    _save(raw_root, "countries/us.tsv", _tsv(
        COUNTRY,
        "United States\tUS\t2024-03-10\tFilms\t1\tDamsel\tN/A\t1",
    ))
    _save(raw_root, "pages/late.html", b"<html>week 2025-06-15</html>")
    return {"weeks": ["2021-10-31", "2023-06-18", "2024-03-10", "2025-06-15"], "snapshots": [
        {"series": "global", "filename": "global/launch.tsv", "captured_at": WHEN["launch"]},
        {"series": "global", "filename": "global/revised.tsv", "captured_at": WHEN["revised"]},
        {"series": "global", "filename": "global/views.tsv", "captured_at": WHEN["views"]},
        {"series": "global", "filename": "global/dst.tsv", "captured_at": WHEN["dst"]},
        {"series": "global", "filename": "global/missing.tsv", "captured_at": WHEN["later"]},
        {"series": "countries", "filename": "countries/us.tsv", "captured_at": WHEN["countries"]},
    ], "pages": [{"filename": "pages/late.html", "captured_at": WHEN["page"]}]}


def _by_key(records: list[Record]) -> dict[tuple[str, str], Record]:
    return {(record.logical_key, record.vintage_key): record for record in records}


def test_weeks_open_on_the_tuesday_and_a_revision_opens_at_its_capture(tmp_path: Path) -> None:
    run = NetflixTop10Adapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    records = _by_key(list(run.records))
    blood = "2021-10-31|Films (English)|8|Global"
    first = records[blood, WHEN["launch"]]
    assert first.available_at == week_gate(date(2021, 10, 31))
    assert first.payload["hours_viewed"] == 5_590_000
    assert first.payload["views"] is None
    assert first.payload["revised_not_first_print"] is True
    revised = records[blood, WHEN["revised"]]
    assert revised.available_at == datetime(2021, 12, 8, 4, 33, 57, tzinfo=UTC)
    assert revised.payload["hours_viewed"] == 5_600_000
    # A later file backfills views onto this week; they stay null.
    assert all(record.payload["views"] is None for record in run.records if record.logical_key == blood)
    views = records["2023-06-18|Films (English)|1|Global", WHEN["views"]]
    assert views.available_at == week_gate(date(2023, 6, 18))
    assert views.payload["views"] == 42_800_000
    assert views.payload["revised_not_first_print"] is False
    damsel = records["2024-03-10|Films (English)|1|Global", WHEN["dst"]]
    assert damsel.available_at == week_gate(date(2024, 3, 10))
    assert damsel.payload["revised_not_first_print"] is True
    late = records["2025-06-15|Films (English)|1|Global", WHEN["dst"]]
    assert late.available_at == datetime(2025, 6, 18, 15, tzinfo=UTC)
    country = records["2024-03-10|Films|1|US", WHEN["countries"]]
    assert country.payload["country"] == "US"
    assert country.payload["hours_viewed"] is None
    assert not [record for record in run.records if record.payload_kind == TOMBSTONE]
    assert any(reason_code(gap.reason) == "row_left_file" for gap in run.gaps)
    assert any(gap.locator == "global/missing.tsv" for gap in run.gaps)
    assert "is_staggered_launch" not in (run.manifest.extras.get("layout_columns") or [])
    assert "weekly_views" in run.manifest.extras["layout_columns"]


def test_a_dropped_rank_is_named_for_review(tmp_path: Path) -> None:
    run = NetflixTop10Adapter(tmp_path, write_sample(tmp_path)).run(run_id="test")
    assert "2021-10-31|Films (English)|1|Global" in run.manifest.extras["deleted_rows"]


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample, one payload kind, every table column set."""
    return list(NetflixTop10Adapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
