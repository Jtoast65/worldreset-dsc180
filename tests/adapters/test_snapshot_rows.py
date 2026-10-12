"""snapshot_rows: row versions and deletions from whole snapshots of a table."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from worldreset.adapters.snapshot_rows import Snapshot, changes, tombstone
from worldreset.core.models import TOMBSTONE, AvailabilityEvidence

START = datetime(2025, 1, 5, 18, tzinfo=UTC)
EVIDENCE = AvailabilityEvidence("exact", "source_declared_time", "fixture")


def snapshot(day: int, rows: dict[str, int], order: int | str | None = None) -> Snapshot:
    date = f"2025-01-{day:02d}"
    return Snapshot(date, date if order is None else order, START + timedelta(days=day - 5), EVIDENCE,
                    {"url": f"https://board.example/{date}"}, {key: {"score": score} for key, score in rows.items()})


def test_new_changed_deleted_and_returning_rows() -> None:
    found = [(change.snapshot.vintage_key, change.key, change.deleted)
             for change in changes([snapshot(5, {"a": 1, "b": 2}), snapshot(12, {"b": 3}),
                                    snapshot(19, {"a": 1, "b": 3, "c": 4}), snapshot(26, {"a": 1, "b": 3, "c": 4})])]
    assert found == [("2025-01-05", "a", False), ("2025-01-05", "b", False),
                     ("2025-01-12", "b", False), ("2025-01-12", "a", True),       # b changed, a gone
                     ("2025-01-19", "a", False), ("2025-01-19", "c", False)]      # a back, c new; b unchanged
    # an identical snapshot reports nothing


def test_a_skipped_snapshot_deletes_late_never_early() -> None:
    """The 12th is a Gap: a row gone by the 19th is deleted on the 19th."""
    found = [(change.snapshot.vintage_key, change.key, change.deleted)
             for change in changes([snapshot(5, {"a": 1, "b": 2}), snapshot(19, {"b": 2})])]
    assert found == [("2025-01-05", "a", False), ("2025-01-05", "b", False), ("2025-01-19", "a", True)]


@pytest.mark.parametrize("second", [snapshot(12, {}, order="2025-01-05"), snapshot(12, {}, order=12)])
def test_snapshots_must_come_in_order_with_one_order_type(second: Snapshot) -> None:
    with pytest.raises(ValueError, match="orders must increase"):
        list(changes([snapshot(5, {"a": 1}), second]))


def test_a_tombstone_supersedes_the_row_version_it_deletes() -> None:
    gone = snapshot(12, {})
    record = tombstone("fixture-snapshot-table", "web_page_snapshots", "arena:a", gone, "fixture",
                       payload={"snapshot": gone.vintage_key})
    assert record.payload_kind == TOMBSTONE and record.payload == {"snapshot": "2025-01-12"}
    assert record.native_order == gone.order       # above the 2025-01-05 version it deletes
    assert record.available_at == gone.available_at and record.logical_key == "arena:a"
