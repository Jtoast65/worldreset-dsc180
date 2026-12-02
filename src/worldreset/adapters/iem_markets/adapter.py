"""Iowa Electronic Markets: each market's prospectus and its daily prices (see README.md).

``acquire.py`` writes the selection: per market its info page, its prospectus page (when the
info page links one), one price-history page per month and, unless ``wayback`` is false, the
Archive's first copies of the prospectus and of the old ``pr_<market>.html`` page; and the
markets found by probing Market_IDs, with their price pages only.

- ``daily_price``: one row per market x contract x trade day as printed. A price printed 0.000
  is null; a row with zero units is ``carried`` (its last price is carried from an earlier day).
  Rows dated before the market's Open Date are dropped. A row opens at the end of its trade day
  in Iowa City (America/Chicago): the day's low and high span the whole day and the last price
  is the last trade before midnight.
- ``prospectus``: one per market, from the earliest copy of it we hold. A Wayback copy opens at
  its capture time; today's page, when it is the only copy, at the time we captured it. With no
  copy, a Gap.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.iem_markets import pages
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import copy_time, read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "iem-markets"
ARCHETYPE = "prediction_market_prices"
ADAPTER_VERSION = "iem-markets-v1"      # raise it whenever a parsing or time rule changes
ZONE = "America/Chicago"
LICENSE_TAG = "uiowa-iem:no-license-stated:cite-iem-short-quotes-of-prospectus"
UNIT = "USD per contract paying $1 (read as a probability)"


class IemMarketsAdapter:
    """``prospectus`` documents and ``daily_price`` rows."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.start = date.fromisoformat(self.selection["start_day"])
        self.end = date.fromisoformat(self.selection["end_day"])

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        for market in self.selection.get("markets", []):
            try:
                capture = recorder.load(market["info"])
                info = pages.info(capture.url, capture.path.read_text(errors="replace"))
            except (OSError, ValueError) as error:
                recorder.gap(market["info"], f"info_page_unreadable:{type(error).__name__}")
                continue
            self._prospectus(recorder, market, info)
            self._prices(recorder, info.market, info.market_id, market["prices"],
                         info.opens.date() if info.opens else None, dict(info.assets))
        for market in self.selection.get("probed", []):
            # Found by Market_ID: no info page, so no Open Date and no prospectus link.
            recorder.gap(None, f"no_prospectus:{market['market']}")
            self._prices(recorder, market["market"], market["market_id"], market["prices"], None,
                         {})
        return recorder.finish()

    # Prospectus ---------------------------------------------------------------------------

    def _copies(self, recorder: RunRecorder, market: dict[str, Any]) -> list[CapturedArtifact]:
        """The copies of the prospectus we hold, earliest first."""
        held: list[CapturedArtifact] = []
        for entry in (market.get("wayback") or {}).values():
            if entry.get("copy"):
                try:
                    held.append(recorder.load(entry["copy"]))
                except (OSError, ValueError):
                    recorder.gap(entry["copy"], "prospectus_copy_unavailable")
        if market.get("prospectus"):
            try:
                held.append(recorder.load(market["prospectus"]))
            except (OSError, ValueError):
                recorder.gap(market["prospectus"], "prospectus_page_unavailable")
        return sorted(held, key=self._seen)

    @staticmethod
    def _seen(capture: CapturedArtifact) -> Any:
        return copy_time(capture.url) if "web.archive.org" in capture.url else capture.captured_at

    def _prospectus(self, recorder: RunRecorder, market: dict[str, Any], info: pages.Info) -> None:
        copies = self._copies(recorder, market)
        if not copies:
            recorder.gap(market["info"], f"no_prospectus:{info.market}")
            return
        first = copies[0]
        archived = "web.archive.org" in first.url
        try:
            body = read_copy(recorder.load, first.locator) if archived else first.path.read_bytes()
            title, text = pages.prospectus_text(body.decode("utf-8", errors="replace"))
        except (OSError, ValueError) as error:
            recorder.gap(first.locator, f"prospectus_unreadable:{type(error).__name__}")
            return
        opens = self._seen(first)
        recorder.record(Record(
            record_id=f"{SOURCE_ID}:prospectus:{info.market}:first_copy",
            source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=f"prospectus:{info.market}", vintage_key="first_copy", native_order=None,
            available_at=opens,
            availability=AvailabilityEvidence("exact", "exact_payload_capture",
                                              f"{first.url}#sha256={first.sha256}", ZONE),
            payload_kind="prospectus",
            payload={"market": info.market, "market_id": info.market_id, "title": title,
                     "text": text, "description": info.description,
                     "contracts": [{"contract": code, "description": terms}
                                   for code, terms in info.assets],
                     "open_date": info.opens.isoformat() if info.opens else None,
                     "close_date": info.closes.isoformat() if info.closes else None,
                     "info_url": info.url, "copy": "wayback" if archived else "today"},
            provenance=first.as_provenance(), license_tag=LICENSE_TAG))

    # Prices -------------------------------------------------------------------------------

    def _prices(self, recorder: RunRecorder, market: str, market_id: int,
                months: dict[str, str], opens: date | None, terms: dict[str, str]) -> None:
        for month, locator in sorted(months.items()):
            try:
                capture = recorder.load(locator)
                markup = capture.path.read_text(errors="replace")
                rows, bad = pages.prices(markup)
            except (OSError, ValueError) as error:
                recorder.gap(locator, f"price_page_unreadable:{market}:{month}:{type(error).__name__}")
                continue
            printed = pages.price_market(markup)
            if printed != market:
                recorder.gap(locator, f"price_page_names_other_market:{market}:{month}:{printed or 'none'}")
                continue
            for text in bad:
                recorder.raw_only_row(locator, f"row_without_seven_cells:{text[:60]}")
            if not rows:
                recorder.gap(locator, f"no_rows:{market}:{month}")
            for row in rows:
                if f"{row.trade_day:%Y-%m}" != month:
                    recorder.raw_only_row(locator, f"row_outside_month:{row.trade_day}")
                elif opens and row.trade_day < opens:
                    recorder.raw_only_row(locator, f"row_before_open_date:{row.trade_day}")
                elif self.start <= row.trade_day <= self.end:
                    recorder.record(self._row(market, market_id, row, capture,
                                              terms.get(row.contract)))

    @staticmethod
    def _row(market: str, market_id: int, row: pages.Price, capture: CapturedArtifact,
             terms: str | None) -> Record:
        day = row.trade_day.isoformat()
        units = int(pages.number(row.units))
        return Record(
            record_id=f"{SOURCE_ID}:{market}:{row.contract}:{day}",
            source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=f"{market}:{row.contract}:{day}", vintage_key="as_published",
            native_order=None,
            available_at=end_of_day(row.trade_day, ZONE),
            availability=AvailabilityEvidence(
                "day", "source_declared_time",
                f"{capture.url}#trade_day={day};rule=end-of-trade-day-{ZONE}", ZONE),
            payload_kind="daily_price",
            payload={"market": market, "market_id": market_id, "contract": row.contract,
                     "contract_terms": terms, "trade_day": day, "units": units,
                     "dollar_volume": pages.number(row.dollar_volume),
                     "low": pages.price(row.low), "high": pages.price(row.high),
                     "last": pages.price(row.last), "carried": units == 0,
                     "low_printed": row.low, "high_printed": row.high, "last_printed": row.last,
                     "unit": UNIT},
            provenance=capture.as_provenance(), license_tag=LICENSE_TAG)

