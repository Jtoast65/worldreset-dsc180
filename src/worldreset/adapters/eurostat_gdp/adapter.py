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
``feed/page-<n>.xml``, the euro-indicators Atom feed (``_eurostat.feed``), which says which
REVDATEs are GDP release days. ``available_at`` is 11:00 Europe/Luxembourg on a GDP release day,
else the end of the REVDATE in Luxembourg (a database update with no release).
"""

from __future__ import annotations

from datetime import date, time
from pathlib import Path
from typing import Any

from worldreset.adapters._eurostat.feed import FeedEntry, feed_file, gdp_estimate, parse_feed
from worldreset.adapters._eurostat.jsonstat import read_jsonstat
from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "eurostat-gdp"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eurostat-gdp-v2"     # raise it whenever a parsing or time rule changes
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
DIMENSIONS = ("freq", "revdate", "s_adj", "unit", "geo", "time")


def quarter(text: str) -> tuple[int, int]:
    """``2025-Q1`` -> (2025, 1)."""
    year, number = text.split("-Q")
    if not 1 <= int(number) <= 4:
        raise ValueError(f"not a quarter: {text}")
    return int(year), int(number)


def shift(at: tuple[int, int], by: int) -> tuple[int, int]:
    index = at[0] * 4 + at[1] - 1 + by
    return index // 4, index % 4 + 1


def selected_quarters(selection: dict[str, Any]) -> tuple[tuple[int, int], tuple[int, int]]:
    first, last = quarter(selection["quarters"]["from"]), quarter(selection["quarters"]["to"])
    if last < first:
        raise ValueError("quarters.to is before quarters.from")
    return first, last


def _released_quarter(day: date) -> str:
    """The quarter a GDP release on ``day`` reports: the one before the release's own quarter."""
    year, number = shift((day.year, (day.month - 1) // 3 + 1), -1)
    return f"{year}-Q{number}"


def _growth(level: float, base: float | None) -> float | None:
    """Percent change, rounded to one decimal as Eurostat prints growth; None without a base."""
    if base is None or base == 0:
        return None
    return round((level / base - 1) * 100, 1)


def read_levels(body: bytes) -> dict[tuple[str, str, str, str, str], float]:
    """{(revdate, s_adj, unit, geo, quarter): level} from the API's JSON-stat answer."""
    cube = read_jsonstat(body)
    if set(cube.dimensions) != set(DIMENSIONS):
        raise ValueError(f"unexpected dimensions {cube.dimensions}")
    position = {name: index for index, name in enumerate(cube.dimensions)}
    return {tuple(key[position[name]] for name in DIMENSIONS[1:]): value
            for key, (value, _) in cube.cells.items() if value is not None}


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
        releases: dict[date, tuple[FeedEntry, str]] = {}
        for page in self.selection["feed_pages"]:
            try:
                entries = parse_feed(recorder.load(feed_file(page)).path.read_bytes())
            except (OSError, ValueError) as error:
                # Without the page a release day reads as a database update: later, never early.
                recorder.gap(feed_file(page), f"feed_unavailable:{type(error).__name__}")
                continue
            for entry in entries:
                estimate = gdp_estimate(entry.title, entry.published.date())
                if estimate:
                    releases.setdefault(entry.published.date(), (entry, estimate))
        # Each quarter's first GDP release: no vintage can show a quarter before it.
        first_release: dict[str, date] = {}
        for day in sorted(releases):
            first_release.setdefault(_released_quarter(day), day)
        try:
            capture = recorder.load(DATA_FILE)
            cells = read_levels(capture.path.read_bytes())
        except (OSError, ValueError, KeyError) as error:
            recorder.gap(DATA_FILE, f"capture_unavailable:{type(error).__name__}")
            return recorder.finish()
        series = sorted({key[1:4] for key in cells})
        revdates = sorted({key[0] for key in cells})
        newest: dict[tuple[str, ...], str] = {}           # (revdate, s_adj, unit, geo) -> quarter
        for key in cells:
            newest[key[:4]] = max(newest.get(key[:4], key[4]), key[4])
        # With every REVDATE captured, the first one printing a quarter is its first print.
        first = "first_in_capture" if self.selection.get("revdates") else "first_print"
        for s_adj, unit, geo in series:
            emitted: dict[str, tuple[float, float | None, float | None]] = {}
            for revdate in revdates:
                held = newest.get((revdate, s_adj, unit, geo))
                if held is None:
                    continue
                # The REVDATE 2019-01-11 holds 2018-Q4, first released on 2019-01-31: a vintage
                # opens no earlier than the first release of the newest quarter it holds. Without
                # that release in the feed read (a page missing, pages that do not reach it) the
                # vintage cannot be dated safely: a Gap, never an opening at its REVDATE.
                ahead = first_release.get(held)
                if ahead is None:
                    recorder.gap(DATA_FILE, f"quarter_release_unknown:{held}:{revdate}:{geo}:{s_adj}")
                    continue
                release = releases.get(date.fromisoformat(revdate))
                if ahead > date.fromisoformat(revdate):
                    release = releases[ahead]
                for year, number in self._quarters():
                    text = f"{year}-Q{number}"
                    level = cells.get((revdate, s_adj, unit, geo, text))
                    if level is None:
                        continue
                    prior_q = cells.get((revdate, s_adj, unit, geo, "{}-Q{}".format(*shift((year, number), -1))))
                    prior_y = cells.get((revdate, s_adj, unit, geo, "{}-Q{}".format(*shift((year, number), -4))))
                    values = (level, _growth(level, prior_q), _growth(level, prior_y))
                    if emitted.get(text) == values:
                        continue
                    change = "revision" if text in emitted else first
                    emitted[text] = values
                    recorder.record(self._record(geo, s_adj, unit, text, revdate, values, change,
                                                 release, capture))
        return recorder.finish(extras={"revdates": len(revdates), "gdp_release_days": len(releases)})

    def _quarters(self) -> list[tuple[int, int]]:
        out, current = [], self.first
        while current <= self.last:
            out.append(current)
            current = shift(current, 1)
        return out

    def _record(self, geo: str, s_adj: str, unit: str, quarter: str, revdate: str,
                values: tuple[float, float | None, float | None], change: str,
                release: tuple[FeedEntry, str] | None, capture: CapturedArtifact) -> Record:
        day = date.fromisoformat(revdate)
        if release:
            entry, estimate = release
            available = at_local(entry.published.date(), RELEASE_TIME, ZONE)
            kind = "gdp_release" if entry.published.date() == day else "vintage_ahead_of_release"
            evidence = AvailabilityEvidence(
                "exact", "source_declared_time",
                f"{entry.link}#published={entry.published.isoformat()};"
                f"estimate={estimate};rule=gdp-release-day-11:00-Europe/Luxembourg")
        else:
            available, kind = end_of_day(day, ZONE), "database_update"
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
                     "revdate_kind": kind,
                     "estimate": release[1] if release else None,
                     "release_code": release[0].code if release else None},
            provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
        )
