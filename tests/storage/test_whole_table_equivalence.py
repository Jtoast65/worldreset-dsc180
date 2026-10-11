"""Month segments must read exactly like the whole-table store they replaced.

``WholeTableStore`` below is the store before month segments, reduced to its reads: one Lance
table per Source version with rows sorted by ``record_id``, read with the old code unchanged.
It exists only as the oracle for this test. The same Records are published in several runs
into the segmented store (a later month, an earlier month, more Records in an existing month,
an unchanged repeat) and in one table into the oracle; every read must give identical
results, for the head and for every older Environment version.
"""

from __future__ import annotations

import hashlib
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

import lance
import pyarrow as pa

from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record, require_utc
from worldreset.storage.record_store import (
    _ROW_SCHEMA,
    RecordStore,
    _json,
    _record,
    _row,
    _visible_filter,
    month_of,
)

# Besides news, fixture Sources (tests/fixture_sources): revisions, and a Source never published.
NEWS, REVISIONS, UNPUBLISHED = "forecast-news", "fixture-wiki-revisions", "fixture-survey-distribution"
START = datetime(2025, 10, 1, tzinfo=UTC)
NEW_YEAR = datetime(2026, 1, 1, tzinfo=UTC)
TIE = datetime(2026, 2, 10, 12, tzinfo=UTC)
MONTH_STARTS = [datetime(2025, month, 1, tzinfo=UTC) for month in (10, 11, 12)] + [
    datetime(2026, month, 1, tzinfo=UTC) for month in (1, 2, 3, 4)]
TICK = timedelta(microseconds=1)


class WholeTableStore:
    """The pre-segment store's reads over one table per Source (oracle only)."""

    def __init__(self, root: Path, records: dict[str, list[Record]]) -> None:
        self.datasets = {}
        for source_id, items in sorted(records.items()):   # Environment Manifests list Sources sorted
            rows = [_row(record) for record in sorted(items, key=lambda record: record.record_id)]
            self.datasets[source_id] = lance.write_dataset(
                pa.Table.from_pylist(rows, schema=_ROW_SCHEMA), str(root / f"{source_id}.lance"))

    def browse(self, *, source_id, as_of, limit=50, offset=0):
        dataset = self.datasets.get(source_id)
        if dataset is None:
            eligible_metadata, page = [], []
        else:
            eligible_metadata = dataset.scanner(
                filter=_visible_filter(as_of), columns=["record_id", "available_at", "semantic_digest"],
                prefilter=True, fast_search=False,
            ).to_table().to_pylist()
            eligible_metadata.sort(key=lambda item: (item["available_at"], item["record_id"]))
            page_ids = [item["record_id"] for item in eligible_metadata[offset:offset + limit]]
            page = self.visible_by_ids(source_id=source_id, as_of=as_of, record_ids=page_ids)
        next_offset = offset + limit if offset + limit < len(eligible_metadata) else None
        view_id = hashlib.sha256(_json({
            "source_id": source_id,
            "as_of": require_utc(as_of, "as_of"),
            "digests": [item["semantic_digest"] for item in eligible_metadata],
        }).encode()).hexdigest()
        return tuple(page), len(eligible_metadata), next_offset, view_id

    def get(self, *, record_id, as_of):
        for source_id in self.datasets:
            for record in self._visible(source_id, as_of, record_id=record_id):
                if record.record_id == record_id:
                    return record
        return None

    def visible_records(self, *, source_id, as_of):
        return [] if source_id not in self.datasets else self._visible(source_id, as_of)

    def latest_visible(self, *, source_id, logical_key, as_of):
        if source_id not in self.datasets:
            return None
        eligible = [record for record in self._visible(source_id, as_of) if record.logical_key == logical_key]
        if not eligible:
            return None
        order_types = {type(record.native_order) for record in eligible}
        if None in (record.native_order for record in eligible) or len(order_types) != 1:
            raise ValueError("latest_visible requires one comparable native revision order")
        maximum = max(record.native_order for record in eligible)
        tied = [record for record in eligible if record.native_order == maximum]
        if len({record.vintage_key for record in tied}) > 1:
            raise ValueError("latest_visible has ambiguous native revision order")
        return min(tied, key=lambda record: record.record_id)

    def source_version_records(self, source_id):
        return [_record(row) for row in self.datasets[source_id].to_table().to_pylist()]

    def visible_by_ids(self, *, source_id, as_of, record_ids):
        if not record_ids:
            return []
        quoted = ["'" + identifier.replace("'", "''") + "'" for identifier in record_ids]
        predicate = _visible_filter(as_of) + " AND record_id IN (" + ",".join(quoted) + ")"
        rows = self.datasets[source_id].scanner(
            filter=predicate, prefilter=True, fast_search=False).to_table().to_pylist()
        by_id = {row["record_id"]: _record(row) for row in rows}
        return [by_id[identifier] for identifier in record_ids]

    def _visible(self, source_id, as_of, *, record_id=None):
        predicate = _visible_filter(as_of)
        if record_id is not None:
            escaped = record_id.replace("'", "''")
            predicate += f" AND record_id = '{escaped}'"
        table = self.datasets[source_id].scanner(
            filter=predicate, prefilter=True, fast_search=False,
            **({"limit": 1} if record_id is not None else {}),
        ).to_table()
        return [_record(row) for row in table.to_pylist()]


def make(source_id, name, when, *, logical=None, order=None, vintage=None) -> Record:
    return Record(f"{source_id}:{name}", source_id, "fixture", logical or name, vintage or name, order, when,
                  AvailabilityEvidence("exact", "source_declared_time", "fixture"), "text",
                  {"title": name, "text": f"body of {name}"}, {"fixture": True}, "fixture")


def corpus() -> list[Record]:
    """Six months (October to March, across a year end) of news and versioned Records."""
    rng = random.Random(5)
    records = []
    for i in range(48):
        when = MONTH_STARTS[i % 6] + timedelta(seconds=rng.randrange(28 * 86_400))
        if i % 5 == 0:                                   # ties at day starts
            when = when.replace(hour=0, minute=0, second=0)
        records.append(make(NEWS, f"n{i:02d}", when))
    records += [make(NEWS, "edge-dec", NEW_YEAR - TICK), make(NEWS, "edge-jan", NEW_YEAR)]
    records += [make(NEWS, name, TIE) for name in ("tie-c", "tie-a", "tie-b")]
    # Versions of one business object spread over months, read through latest_visible.
    for key in range(8):
        offsets = sorted(rng.sample(range(0, 180 * 86_400, 3_600), rng.randint(1, 4)))
        records += [make(REVISIONS, f"k{key}:r{order}", START + timedelta(seconds=offset),
                         logical=f"k{key}", order=order) for order, offset in enumerate(offsets, 1)]
    day = timedelta(days=1)
    records += [
        make(REVISIONS, "mixed:r1", START + 35 * day, logical="mixed", order=1),
        make(REVISIONS, "mixed:r2", NEW_YEAR + 4 * day, logical="mixed", order="2"),
        make(REVISIONS, "unordered:r1", START + 2 * day, logical="unordered", order=1),
        make(REVISIONS, "unordered:r2", START + 61 * day, logical="unordered"),
        make(REVISIONS, "ambiguous:r1", START + 9 * day, logical="ambiguous", order=1),
        make(REVISIONS, "ambiguous:a", MONTH_STARTS[4], logical="ambiguous", order=2, vintage="a"),
        make(REVISIONS, "ambiguous:b", MONTH_STARTS[4] + day, logical="ambiguous", order=2, vintage="b"),
        make(REVISIONS, "tied:b", NEW_YEAR + 2 * day, logical="tied", order=3, vintage="same"),
        make(REVISIONS, "tied:a", MONTH_STARTS[5] + 2 * day, logical="tied", order=3, vintage="same"),
    ]
    return records


def steps(records: list[Record]) -> list[list[Record]]:
    """The runs, in order: December and half of January; February (a later month); October
    (an earlier month, leaving November absent); November and the rest of January (a month
    that was absent and one that exists); March plus December Records repeated unchanged."""
    runs: list[list[Record]] = [[] for _ in range(5)]
    first_or_fourth = 0
    for record in sorted(records, key=lambda record: record.record_id):
        month = month_of(record.available_at)
        if month == "2026-01":
            runs[0 if first_or_fourth % 2 == 0 else 3].append(record)
            first_or_fourth += 1
        else:
            runs[{"2025-12": 0, "2026-02": 1, "2025-10": 2, "2025-11": 3, "2026-03": 4}[month]].append(record)
    runs[4] += [record for record in runs[0] if month_of(record.available_at) == "2025-12"][:3]
    return runs


def outcome(read, **arguments):
    """A read's result, or the error it raised, so that failures are compared too."""
    try:
        return read(**arguments)
    except (KeyError, ValueError) as error:
        return type(error).__name__, str(error)


def instants(records: list[Record]) -> list[datetime]:
    """Before everything, each month boundary and the microsecond before it, a few Record times."""
    times = [START - timedelta(days=1), TIE - TICK, TIE]
    times += [boundary + shift for boundary in MONTH_STARTS for shift in (-TICK, timedelta(0))]
    times += sorted(record.available_at for record in records)[::9]
    return sorted(set(times))


def same_page(store, oracle, environment, source_id, as_of, limit, offset):
    page = store.browse(source_id=source_id, as_of=as_of, limit=limit, offset=offset,
                        environment_version=environment)
    expected = oracle.browse(source_id=source_id, as_of=as_of, limit=limit, offset=offset)
    assert (page.records, page.total, page.next_offset, page.visible_view_id) == expected, (
        source_id, as_of, limit, offset)
    return page


def assert_same_reads(store, environment, oracle, times, *, thorough):
    """The whole visible set at every time; ``thorough`` adds, at every third time, each page,
    latest_visible for each business object, fetches by id and edge pages, then ``get``."""
    refs = store.resolve(environment).sources
    deep = set(times[::3]) if thorough else set()
    for source_id in (NEWS, REVISIONS, UNPUBLISHED):
        published = source_id in refs
        if published:
            assert store.source_version_records(refs[source_id]) == oracle.source_version_records(source_id)
        keys = sorted({record.logical_key for record in oracle.source_version_records(source_id)}) if (
            source_id == REVISIONS) else []
        for as_of in times:
            visible = store.visible_records(source_id=source_id, as_of=as_of, environment_version=environment)
            assert visible == oracle.visible_records(source_id=source_id, as_of=as_of), (source_id, as_of)
            same_page(store, oracle, environment, source_id, as_of, 1000, 0)
            if as_of not in deep:
                continue
            for key in keys:
                arguments = {"source_id": source_id, "logical_key": key, "as_of": as_of}
                assert outcome(store.latest_visible, **arguments, environment_version=environment) == \
                    outcome(oracle.latest_visible, **arguments), (key, as_of)
            if not published:
                continue
            offset = 0                                   # every page, in order, across months
            while (offset := same_page(store, oracle, environment, source_id, as_of, 7, offset).next_offset):
                pass
            total = len(visible)
            for limit, offset in ((1, 0), (3, total), (3, total + 5), (5, max(total - 1, 0))):
                same_page(store, oracle, environment, source_id, as_of, limit, offset)
            ids = [record.record_id for record in visible]
            random.Random(total).shuffle(ids)
            for wanted in (ids + ids[:2], ids[:3] + [f"{source_id}:hidden-or-missing"]):
                assert outcome(store.visible_by_ids, ref=refs[source_id], as_of=as_of, record_ids=wanted) == \
                    outcome(oracle.visible_by_ids, source_id=source_id, as_of=as_of, record_ids=wanted)
    every = [record.record_id for source_id in (NEWS, REVISIONS) if source_id in refs
             for record in oracle.source_version_records(source_id)] + ["forecast-news:missing"]
    for as_of, step in ((times[len(times) // 2], 3), (times[-1], 1)) if thorough else ((times[-1], 5),):
        for record_id in every[::step]:
            assert store.get(record_id=record_id, as_of=as_of, environment_version=environment) == \
                oracle.get(record_id=record_id, as_of=as_of), (record_id, as_of)


def test_month_segments_read_exactly_like_one_whole_table(tmp_path):
    records = corpus()
    times = instants(records)
    store = RecordStore(tmp_path / "segmented")
    refs, cumulative, published = {}, {NEWS: {}, REVISIONS: {}}, []
    for number, run in enumerate(steps(records)):
        for source_id in (NEWS, REVISIONS):
            items = tuple(record for record in run if record.source_id == source_id)
            if items:
                refs[source_id] = store.stage(AdapterRun(f"step-{number}", source_id, {}, items),
                                              base_source_version=refs.get(source_id))
                cumulative[source_id].update({record.record_id: record for record in items})
        environment = store.publish(refs).environment_version
        oracle = WholeTableStore(tmp_path / f"whole-{number}",
                                 {source_id: list(found.values()) for source_id, found in cumulative.items() if found})
        assert_same_reads(store, environment, oracle, times if number == 4 else times[::3], thorough=number == 4)
        published.append((environment, oracle))
    # Each older Environment version still reads exactly what it read as the head.
    for environment, oracle in published[:-1]:
        assert_same_reads(store, environment, oracle, times[::4], thorough=False)
    news = store.source_version(refs[NEWS])
    assert [segment.month for segment in news.segments] == [
        "2025-10", "2025-11", "2025-12", "2026-01", "2026-02", "2026-03"]
