"""EIA WTI spot and NYMEX crude oil futures prices from EIA's data browser workbooks (see README.md).

One Record per series and trading day: WTI Cushing spot (``RWTC``) and the NYMEX light sweet crude
contracts 1 to 4 (``RCLC1`` .. ``RCLC4``, which end at EIA on 2024-04-05). EIA posts these daily
prices with its weekly petroleum data, so a day's price is visible at the end (New York) of the
first Weekly Petroleum Status Report release day at least two days after the trading day; the
release days come from the WPSR archive page. A selection:

    {"files": ["RWTCd.xls", "RCLC1d.xls"], "archive": "wpsr-archive.html",
     "start_day": "2024-03-25", "end_day": "2024-04-05"}

Values are read from today's workbooks: EIA does not revise them (0 of 9,085 WTI days differ from
Wayback copies). The CL contracts' first prints are not verified that way: ``first_print_unverified``.
The prices are not EIA's own: each series carries its data owner's license tag (``LICENSE_TAGS``).
"""

from __future__ import annotations

import bisect
from datetime import date, time, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters._eia import ZONE
from worldreset.adapters._eia.calendar import selected_days
from worldreset.adapters._eia.dnav import read_workbook, unit_of
from worldreset.adapters._eia.wpsr import regular_release_days
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "eia-crude-prices"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "eia-crude-prices-v2"      # raise it whenever a parsing or time rule changes
UNVERIFIED_FIRST_PRINTS = ("RCLC",)          # series whose today's values are not checked against copies
# EIA republishes other owners' prices, which its public-domain grant does not cover ("information
# resources contributed or licensed by private individuals, companies, or organizations"): WTI spot
# is Refinitiv's (an LSEG business), the futures settlements NYMEX's (CME Group). See README.md.
LSEG_TAG = "lseg-refinitiv-via-eia:third-party-not-public-domain:cite-eia-public-release-needs-lseg"
CME_TAG = "cme-nymex-via-eia:third-party-not-public-domain:cite-eia-public-release-needs-cme"
LICENSE_TAGS = {"RWTC": LSEG_TAG, "RCLC1": CME_TAG, "RCLC2": CME_TAG, "RCLC3": CME_TAG, "RCLC4": CME_TAG}
# Prices EIA printed and later took out of its files: its release of 2019-11-14 carried Veterans
# Day 2019 (Wayback copies RWTCd.xls 20191118214946: 56.61, RCLC1d.xls 20191118215010: 56.86);
# by 2020 the day is gone. A price that was public is not dropped silently: a Gap names it. No
# copy of RCLC2-4 exists between 2017-06 and 2021-04, so whether they printed it is unknown.
REMOVED_PRINTS = frozenset({("RWTC", date(2019, 11, 11)), ("RCLC1", date(2019, 11, 11))})


def release_day(trade_day: date, releases: list[date]) -> date | None:
    """The first WPSR release day on or after ``trade_day`` + 2 days, None when none is listed."""
    index = bisect.bisect_left(releases, trade_day + timedelta(2))
    return releases[index] if index < len(releases) else None


class EiaCrudePricesAdapter:
    """Read the release days from the WPSR archive page, then every selected workbook."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.start, self.end = selected_days(self.selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        try:
            archive = recorder.load(self.selection["archive"])
            releases = regular_release_days(archive.path.read_text(encoding="utf-8", errors="replace"))
            if not releases:
                raise ValueError("no issue listed")
        except (OSError, ValueError) as error:
            recorder.gap(self.selection["archive"], f"release_days_unavailable:{type(error).__name__}")
            return recorder.finish()
        unreleased = 0
        for filename in self.selection["files"]:
            try:
                capture = recorder.load(filename)
                book = read_workbook(capture.path)
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(filename, f"capture_unavailable:{type(error).__name__}")
                continue
            for series in book.series:
                printed = dict(series.points)
                for key, day in sorted(REMOVED_PRINTS):
                    if key == series.key and self.start <= day <= self.end and printed.get(day) is None:
                        recorder.gap(f"{key}:{day.isoformat()}", "printed_then_removed")
                for day, value in series.points:
                    if not self.start <= day <= self.end or value is None:
                        continue
                    released = release_day(day, releases)
                    if released is None:
                        unreleased += 1        # after the archive page's last issue
                        recorder.gap(f"{series.key}:{day.isoformat()}", "no_release_listed_after_day")
                        continue
                    recorder.record(price_record(series.key, series.name, day, value, released,
                                                 capture, archive.url))
        return recorder.finish(extras={"days_after_last_listed_release": unreleased})


def price_record(key: str, name: str, day: date, value: str, released: date, capture: Any,
                 archive_url: str) -> Record:
    logical = f"{key}:{day.isoformat()}"
    return Record(
        record_id=f"{SOURCE_ID}:{logical}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=logical, vintage_key="published", native_order=None,
        available_at=end_of_day(released, ZONE),
        availability=AvailabilityEvidence(
            "day", "source_declared_time",
            f"{archive_url}#wpsr_release={released.isoformat()};trade_date={day.isoformat()}", ZONE),
        payload_kind="daily_price",
        payload={"series": key, "name": name, "trade_date": day.isoformat(), "value": value,
                 "unit": unit_of(name), "release_day": released.isoformat(),
                 "flag": "first_print_unverified" if key.startswith(UNVERIFIED_FIRST_PRINTS) else None},
        provenance=capture.as_provenance(), license_tag=LICENSE_TAGS[key],
        observed_at=at_local(day, time(14, 30), ZONE),
    )
