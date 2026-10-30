"""WHO Disease Outbreak News, Emergency Committee items and DG speeches (see README.md)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "who-don"
ARCHETYPE = "event_tables"
ADAPTER_VERSION = "who-don-v2"

LICENSE_TAG = "who:website-terms-of-use:acknowledge-WHO-per-item"
# DateCreated on notices displayed before this day is a CMS import, not publication.
CMS_MIGRATION = date(2021, 6, 1)
# Two listing rows are one notice. Every other shared DonId (2019DON names 27 items) is not.
DUPLICATE_DON_ID = "2020-DON286"
LISTING_ROUTES = ("don", "newsitems", "speeches")
ITEM_TYPE = {
    "don": "disease-outbreak-news",
    "newsitems": "emergency-committee",
    "speeches": "speech",
}


def page_url(route: str, item: dict[str, Any]) -> str:
    """The public page for one listing row. News uses WHO's ItemDefaultUrl path."""
    name = item["UrlName"]
    if route == "don":
        return f"https://www.who.int/emergencies/disease-outbreak-news/item/{name}"
    if route == "newsitems":
        path = item.get("ItemDefaultUrl") or f"/{name}"
        if not str(path).startswith("/"):
            path = "/" + str(path)
        return "https://www.who.int/news/item" + str(path)
    if route == "speeches":
        return f"https://www.who.int/news-room/speeches/item/{name}"
    raise ValueError(f"route {route!r} has no page URL")


def _title(item: dict[str, Any]) -> str:
    """The heading the notice page shows.

    OverrideTitle is the ``h1`` when WHO set one (2026-DON622, checked 2026-10-29). Otherwise
    Title, plus TitleSuffix when that is set: on 2020-DON236 the suffix ``(ex-China)`` is on the
    page (the ``h1`` has since been rewritten to ``COVID-19 - Japan - (ex-China)``; the listing
    Title is still ``Novel Coronavirus – Japan``).
    """
    override = item.get("OverrideTitle")
    if isinstance(override, str) and override.strip():
        base = override.strip()
    else:
        base = item["Title"]
    suffix = item.get("TitleSuffix")
    if isinstance(suffix, str) and suffix.strip() and suffix.strip() not in base:
        return f"{base} {suffix.strip()}"
    return base


def _instant(text: str) -> datetime:
    """An ISO timestamp as UTC; a timestamp with no zone is read as UTC."""
    value = datetime.fromisoformat(text)
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _parse_cdx(body: bytes) -> datetime | None:
    """The earliest HTTP 200 timestamp in a CDX JSON listing, or None when it names none."""
    rows = json.loads(body)
    if not isinstance(rows, list):
        raise TypeError("CDX listing is not a list")
    found: list[datetime] = []
    for row in rows:
        if not isinstance(row, list) or not row or row[0] == "timestamp":
            continue
        stamp = str(row[0])
        if len(stamp) < 8 or not stamp.isdigit():
            continue
        if len(row) > 1 and str(row[1]) not in ("200", "statuscode"):
            continue
        found.append(datetime.strptime(stamp[:14].ljust(14, "0"), "%Y%m%d%H%M%S").replace(tzinfo=UTC))
    return min(found) if found else None


def _near(display_day: date, first: datetime | None) -> bool:
    """A capture on the display day or the next UTC day."""
    return first is not None and 0 <= (first.date() - display_day).days <= 1


def _available(route: str, display_day: date, created: datetime | None,
               first: datetime | None, *, pheic: bool,
               reference: str) -> tuple[datetime, AvailabilityEvidence, str | None]:
    """When the item became public, its evidence, and a limit tag when the day is not the gate.

    ``first`` is the earliest Wayback capture of the page. News and speeches ignore DateCreated.
    A PHEIC start or end stays at the end of D only when that capture falls on D or D+1.
    """
    day_end = end_of_day(display_day, "UTC")
    by_day = AvailabilityEvidence("day", "source_declared_time", reference, "UTC")
    if route != "don":
        if pheic and first is not None and not _near(display_day, first):
            return first, _by_capture(reference, first), "pheic_opened_at_first_capture"
        return day_end, by_day, None
    if created is None:
        return day_end, by_day, None
    lag = (created.date() - display_day).days
    by_created = AvailabilityEvidence(
        "exact", "direct_public_time", f"{reference}&DateCreated={created.isoformat()}")
    if lag <= 0:
        return day_end, by_day, None
    if lag <= 7:
        bound = created if first is None else min(created, first)
        if first is not None and bound == first and bound != created:
            return max(day_end, bound), _by_capture(reference, first), None
        return max(day_end, bound), by_created, None
    if display_day < CMS_MIGRATION:
        return day_end, by_day, None
    if _near(display_day, first):
        return day_end, by_day, None
    bound = created if first is None else min(created, first)
    evidence = _by_capture(reference, first) if first is not None and bound == first else by_created
    return bound, evidence, "recreated_not_on_display_day"


def _by_capture(reference: str, first: datetime) -> AvailabilityEvidence:
    return AvailabilityEvidence(
        "exact", "exact_payload_capture", f"{reference}&first_capture={first.isoformat()}")


class _Listed:
    def __init__(self, route: str, item: dict[str, Any], capture: CapturedArtifact) -> None:
        self.route = route
        self.item = item
        self.capture = capture


def _copy_key(item: dict[str, Any]) -> str:
    if item.get("DonId") == DUPLICATE_DON_ID or item.get("UrlName") == DUPLICATE_DON_ID:
        return DUPLICATE_DON_ID
    return str(item["UrlName"])


class WhoDonAdapter:
    """Read the Raw captures a selection names and emit Records with explicit gaps."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        pheic = set(self.selection.get("pheic_url_names") or [])
        first_capture = self._captures(recorder)
        listed: list[_Listed] = []
        for entry in self.selection["captures"]:
            route = entry["route"]
            if route == "cdx":
                continue
            if route not in LISTING_ROUTES:
                raise ValueError(f"route {route!r} is not implemented")
            filename = entry["filename"]
            try:
                capture = recorder.load(filename)
                items = json.loads(capture.path.read_bytes())["value"]
                if not isinstance(items, list):
                    raise TypeError("value is not a list")
            except OSError:
                recorder.gap(filename, "missing_file")
                continue
            except (ValueError, KeyError, TypeError):
                recorder.gap(filename, "bad_capture")
                continue
            listed.extend(_Listed(route, item, capture) for item in items)
        listed.sort(key=lambda row: _instant(row.item["PublicationDateAndTime"]))
        copies = recorder.native_copies()
        for row in listed:
            # The 2020-DON286 pair is one notice under two UrlNames. Same content keeps the
            # earlier row and counts the later one as a duplicate copy.
            content = DUPLICATE_DON_ID if _copy_key(row.item) == DUPLICATE_DON_ID else row.item["UrlName"]
            copies.add(_copy_key(row.item), content, row)
        limits: dict[str, list[str]] = {
            "pheic_opened_at_first_capture": [], "recreated_not_on_display_day": []}
        for row in copies.kept():
            record, limit = self._record(row, first_capture, pheic)
            recorder.record(record)
            if limit:
                limits[limit].append(record.logical_key)
        extras = {key: names for key, names in limits.items() if names}
        return recorder.finish(extras=extras or None)

    def _captures(self, recorder: RunRecorder) -> dict[str, datetime | None]:
        found: dict[str, datetime | None] = {}
        for entry in self.selection["captures"]:
            if entry["route"] != "cdx":
                continue
            filename, name = entry["filename"], entry["url_name"]
            try:
                capture = recorder.load(filename)
                found[name] = _parse_cdx(capture.path.read_bytes())
            except OSError:
                recorder.gap(filename, "missing_file")
            except (ValueError, TypeError):
                recorder.gap(filename, "bad_capture")
        return found

    def _record(self, row: _Listed, first_capture: dict[str, datetime | None],
                pheic: set[str]) -> tuple[Record, str | None]:
        item, route = row.item, row.route
        url_name = item["UrlName"]
        display_day = _instant(item["PublicationDateAndTime"]).date()
        created = _instant(item["DateCreated"]) if route == "don" and item.get("DateCreated") else None
        page = page_url(route, item)
        reference = f"{row.capture.url}#UrlName={url_name}"
        available_at, evidence, limit = _available(
            route, display_day, created, first_capture.get(url_name),
            pheic=url_name in pheic, reference=reference)
        payload: dict[str, Any] = {
            "url_name": url_name,
            "don_id": item.get("DonId"),
            "title": _title(item),
            "item_type": ITEM_TYPE[route],
            "published": display_day.isoformat(),
            "who_url": page,
        }
        return Record(
            record_id=f"{SOURCE_ID}:{url_name}:1",
            source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=url_name, vintage_key="1", native_order=None,
            available_at=available_at, availability=evidence,
            payload_kind="notice", payload=payload,
            provenance=row.capture.as_provenance(), license_tag=LICENSE_TAG,
        ), limit
