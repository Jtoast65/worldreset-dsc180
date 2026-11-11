"""Eurostat GDP vintages from ``ei_na_q_vtg`` (see README.md).

One Record per geo x seasonal adjustment x unit x quarter at each REVDATE (vintage) where the
level or its growth rates changed: the first REVDATE that prints a quarter, then each one that
revises it. q/q and y/y growth are computed inside one vintage, from that vintage's own levels,
so they share the level's ``available_at`` and cannot leak a later revision. A selection:

    {"geos": ["EA", "EU"], "s_adj": ["SCA", "NSA"],
     "quarters": {"from": "2016-Q1", "to": "2026-Q2"},
     "revdates": null,                 # or a list of REVDATEs to capture (the sample)
     "feed_pages": [1, 2, 3, 4, 5, 6, 7, 8, 9]}

Raw captures: ``ei_na_q_vtg.json`` (the dissemination API's JSON-stat answer for the selection,
four quarters earlier than ``quarters.from`` so the first quarter's y/y can be computed) and
``feed/page-<n>.xml``, the euro-indicators Atom feed, which says which REVDATEs are GDP release
days. ``available_at`` is 11:00 Europe/Luxembourg on a GDP release day, else the end of the
REVDATE in Luxembourg (a database update with no release).
"""

from __future__ import annotations

import json
from datetime import date, time
from pathlib import Path
from typing import Any

from worldreset.adapters.eurostat_gdp.feed import gdp_estimate, parse_feed
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "eurostat-gdp"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eurostat-gdp-v1"     # raise it whenever a parsing or time rule changes
ZONE = "Europe/Luxembourg"
RELEASE_TIME = time(11, 0)
DATA_FILE = "ei_na_q_vtg.json"
LICENSE_TAG = "eurostat:cc-by-4.0:cite-eurostat"
NA_ITEM = "B1GQ"
NA_ITEM_LABEL = "Gross domestic product at market prices (real GDP)"
GEO_LABELS = {"EA": "Euro area (changing composition: EA20 in 2023-2025, EA21 from 2026)",
              "EU": "European Union (changing composition: EU27 from 2020)"}
S_ADJ_LABELS = {"SCA": "Seasonally and calendar adjusted", "NSA": "Unadjusted"}
UNIT_LABELS = {"CLV05_MEUR": "Chain-linked volumes (2005), million euro"}


def feed_file(page: int) -> str:
    return f"feed/page-{page}.xml"


def _quarter(text: str) -> tuple[int, int]:
    year, quarter = text.split("-Q")
    if not 1 <= int(quarter) <= 4:
        raise ValueError(f"not a quarter: {text}")
    return int(year), int(quarter)


def _shift(quarter: tuple[int, int], by: int) -> tuple[int, int]:
    index = quarter[0] * 4 + quarter[1] - 1 + by
    return index // 4, index % 4 + 1


def selected_quarters(selection: dict[str, Any]) -> tuple[tuple[int, int], tuple[int, int]]:
    first, last = _quarter(selection["quarters"]["from"]), _quarter(selection["quarters"]["to"])
    if last < first:
        raise ValueError("quarters.to is before quarters.from")
    return first, last


def _growth(level: float, base: float | None) -> float | None:
    """Percent change, rounded to one decimal as Eurostat prints growth; None without a base."""
    if base is None or base == 0:
        return None
    return round((level / base - 1) * 100, 1)


def read_jsonstat(body: bytes) -> dict[tuple[str, str, str, str, str], float]:
    """{(revdate, s_adj, unit, geo, quarter): level} from the API's JSON-stat answer."""
    data = json.loads(body)
    ids, sizes = data["id"], data["size"]
    if set(ids) != {"freq", "revdate", "s_adj", "unit", "geo", "time"}:
        raise ValueError(f"unexpected dimensions {ids}")
    codes = {name: {position: code for code, position
                    in data["dimension"][name]["category"]["index"].items()} for name in ids}
    cells: dict[tuple[str, str, str, str, str], float] = {}
    for flat, value in data["value"].items():
        index, position = int(flat), {}
        for name, size in zip(reversed(ids), reversed(sizes)):
            position[name] = codes[name][index % size]
            index //= size
        if value is None:
            continue
        cells[(position["revdate"], position["s_adj"], position["unit"], position["geo"],
               position["time"])] = float(value)
    return cells


class EurostatGdpAdapter:
    """Read the vintages and the feed; emit a Record per series and quarter where it changed."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.first, self.last = selected_quarters(self.selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root,
                               discovery_cursor=self.selection["quarters"]["to"])
        releases: dict[date, dict[str, Any]] = {}
        for page in self.selection.get("feed_pages") or ():
            try:
                capture = recorder.load(feed_file(page))
                entries = parse_feed(capture.path.read_bytes())
            except (OSError, ValueError, KeyError) as error:
                # Without the page a release day reads as a database update: later, never early.
                recorder.gap(feed_file(page), f"feed_unavailable:{type(error).__name__}")
                continue
            for entry in entries:
                estimate = gdp_estimate(entry["title"], entry["published"].date())
                if estimate:
                    releases.setdefault(entry["published"].date(),
                                        {**entry, "estimate": estimate, "feed": capture.url})
        try:
            capture = recorder.load(DATA_FILE)
            cells = read_jsonstat(capture.path.read_bytes())
        except (OSError, ValueError, KeyError, TypeError) as error:
            recorder.gap(DATA_FILE, f"capture_unavailable:{type(error).__name__}")
            return recorder.finish()
        series = sorted({key[1:4] for key in cells})
        revdates = sorted({key[0] for key in cells})
        # With every REVDATE captured, the first one printing a quarter is its first print.
        first = "first_in_capture" if self.selection.get("revdates") else "first_print"
        for s_adj, unit, geo in series:
            emitted: dict[str, tuple[float, float | None, float | None]] = {}
            for revdate in revdates:
                for year, quarter in self._quarters():
                    text = f"{year}-Q{quarter}"
                    level = cells.get((revdate, s_adj, unit, geo, text))
                    if level is None:
                        continue
                    prior_q = cells.get((revdate, s_adj, unit, geo, "{}-Q{}".format(*_shift((year, quarter), -1))))
                    prior_y = cells.get((revdate, s_adj, unit, geo, "{}-Q{}".format(*_shift((year, quarter), -4))))
                    values = (level, _growth(level, prior_q), _growth(level, prior_y))
                    if emitted.get(text) == values:
                        continue
                    change = "revision" if text in emitted else first
                    emitted[text] = values
                    recorder.record(self._record(geo, s_adj, unit, text, revdate, values, change,
                                                 releases.get(date.fromisoformat(revdate)), capture))
        return recorder.finish(extras={"revdates": len(revdates), "gdp_release_days": len(releases)})

    def _quarters(self) -> list[tuple[int, int]]:
        out, current = [], self.first
        while current <= self.last:
            out.append(current)
            current = _shift(current, 1)
        return out

    def _record(self, geo: str, s_adj: str, unit: str, quarter: str, revdate: str,
                values: tuple[float, float | None, float | None], change: str,
                release: dict[str, Any] | None, capture: Any) -> Record:
        day = date.fromisoformat(revdate)
        if release:
            available = at_local(day, RELEASE_TIME, ZONE)
            evidence = AvailabilityEvidence(
                "exact", "source_declared_time",
                f"{release['link']}#published={release['published'].isoformat()};"
                f"estimate={release['estimate']};rule=gdp-release-day-11:00-Europe/Luxembourg")
        else:
            available = end_of_day(day, ZONE)
            evidence = AvailabilityEvidence(
                "day", "source_declared_time",
                f"{capture.url}#revdate={revdate};rule=database-update-end-of-day-Europe/Luxembourg",
                source_local_zone=ZONE)
        level, qoq, yoy = values
        observed = quarter.replace("-", ":")
        key = f"{geo}:{s_adj}:{unit}:{NA_ITEM}:{observed}"
        return Record(
            record_id=f"{SOURCE_ID}:{key}:{revdate}", source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=key, vintage_key=revdate, native_order=None, available_at=available,
            availability=evidence, payload_kind="gdp_vintage",
            payload={"geo": geo, "geo_label": GEO_LABELS.get(geo, geo),
                     "s_adj": s_adj, "s_adj_label": S_ADJ_LABELS.get(s_adj, s_adj),
                     "unit": unit, "unit_label": UNIT_LABELS.get(unit, unit),
                     "na_item": NA_ITEM, "na_item_label": NA_ITEM_LABEL,
                     "quarter": observed, "revdate": revdate, "value": level,
                     "growth_qoq_pct": qoq, "growth_yoy_pct": yoy, "change": change,
                     "revdate_kind": "gdp_release" if release else "database_update",
                     "estimate": release["estimate"] if release else None,
                     "release_code": release["code"] if release else None},
            provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
        )
