"""Fixture Source (tests only): time-keyed price candles, shown as a table.

One Record per candle, with no versions. ``open_time`` is a datetime filter (a date alone is
that whole UTC day), ``symbol`` and ``interval`` take upper- and lower-case formats, and a page
holding a complete table folds into one ``combine`` line. No test runs an Adapter for it, so it
has no ``adapter.py``. See ``tests/fixture_sources``.
"""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    p = record.payload
    return f"{p.get('symbol')} {p.get('interval')} candle opening {p.get('open_time')}"


SPEC = SourceSpec(
    source_id="fixture-candles",
    adapter="FixtureCandlesAdapter",
    catalog={
        "name": "Fixture price candles (tests only)", "topics": ["fixture", "table", "price", "volume"],
        "purpose": "Hourly OHLC price and volume candles.",
        "fields": {"symbol": field("string", "Trading pair", fmt="upper"),
                   "interval": field("string", "Candle interval, e.g. 1h", fmt="lower"),
                   "open_time": field("datetime", "Candle opening time; use {from, to} for a range")},
        "time_semantics": "Each candle is visible at its close.",
        "versions": None, "form": "table",
        "vertical": "markets",
        # Every value a row's question needs; the close time is the open time plus the interval.
        "table": {"columns": [("open_time", "open_time"), ("open", "open"), ("high", "high"),
                              ("low", "low"), ("close", "close"), ("volume_btc", "volume_base"),
                              ("volume_usdt", "volume_quote"), ("trades", "trade_count"),
                              ("taker_buy_btc", "taker_buy_base_volume"),
                              ("taker_buy_usdt", "taker_buy_quote_volume")],
                  "constants": ["symbol", "interval", "venue"], "order": ["open_time"],
                  "combine": {"open": "first", "high": "max", "low": "min", "close": "last",
                              "volume_base": "sum", "volume_quote": "sum", "trade_count": "sum",
                              "taker_buy_base_volume": "sum", "taker_buy_quote_volume": "sum"}},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)
