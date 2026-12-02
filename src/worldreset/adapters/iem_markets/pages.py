"""Reading the Iowa Electronic Markets pages: list pages, a market's info page, its prospectus
and a month of its price history."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import date, datetime

BASE = "https://iemweb.biz.uiowa.edu"
PRICE_URL = BASE + "/iem_pricehistory/pricehistory/?Market_ID={id}&Month={month}&Year={year}"
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")
COLUMNS = ("Date", "Contract", "Units", "Dollar Volume", "Low Price", "High Price", "Last Price")


def _text(fragment: str) -> str:
    fragment = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", fragment, flags=re.DOTALL | re.IGNORECASE)
    fragment = re.sub(r"</(p|div|h\d|li|tr|table|caption)>|<br\s*/?>", "\n", fragment, flags=re.IGNORECASE)
    fragment = re.sub(r"</t[dh]>", " | ", fragment, flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]+>", " ", fragment)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip(" |") for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def _content(markup: str) -> str:
    """The page's content section; on the old site's pages (Wayback copies), its <body>."""
    start = markup.find('id="content"')
    end = markup.find("<footer")
    if start >= 0 and end > start:
        return markup[markup.index(">", start) + 1:end]
    body = re.search(r"<body[^>]*>(.*)</body>", markup, flags=re.DOTALL | re.IGNORECASE)
    if body is None:
        raise ValueError("page has no content section")
    return body.group(1)


def links(markup: str, kind: str) -> list[str]:
    """The site URLs of ``kind`` ("market" group pages, "iem_market_info", "iem_prospectus") the
    page links to, once each, in page order, without fragments."""
    found: list[str] = []
    for url in re.findall(rf'href="({re.escape(BASE)}/{kind}/[^"#?]+/)', markup):
        if url not in found:
            found.append(url)
    return found


@dataclass(frozen=True)
class Info:
    url: str
    market: str             # the Market Name, e.g. PRES20_WTA
    description: str
    market_id: int
    opens: datetime | None  # Open Date as printed (naive, Iowa City)
    closes: datetime | None
    years: tuple[int, ...]  # the years the price-history form offers
    assets: tuple[tuple[str, str], ...]
    prospectus: str | None


def _stamp(text: str | None) -> datetime | None:
    if not text:
        return None
    return datetime.strptime(text, "%m/%d/%y %H:%M:%S")     # noqa: DTZ007 (Iowa City)


def info(url: str, markup: str) -> Info:
    content = _content(markup)
    text = re.sub(r"\s+", " ", _text(content))
    name = re.search(r"Market Name:\s*(\S+)", text)
    market_id = re.search(r'name\s*=\s*"Market_ID"\s+value\s*=\s*"(\d+)"', markup)
    if not name or not market_id:
        raise ValueError("info page without market name or Market_ID")
    description = re.search(r"Description:\s*(.*?)\s*Open Date:", text)
    opens = re.search(r"Open Date:\s*(\d\d/\d\d/\d\d \d\d:\d\d:\d\d)", text)
    closes = re.search(r"Close Date:\s*(\d\d/\d\d/\d\d \d\d:\d\d:\d\d)", text)
    assets: list[tuple[str, str]] = []
    # The first table after id="Assets" lists the contracts; the bundles and quotes follow.
    block = re.search(r'id\s*=\s*"Assets".*?<table[^>]*>(.*?)</table>', content, flags=re.DOTALL | re.IGNORECASE)
    if block:
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", block.group(1), flags=re.DOTALL | re.IGNORECASE):
            cells = [_text(cell) for cell in re.split(r"<t[dh][^>]*>", row, flags=re.IGNORECASE)[1:]]
            if len(cells) >= 2 and cells[0] != "Name":
                assets.append((cells[0], cells[1]))
    prospectus = links(markup, "iem_prospectus")
    years = tuple(int(y) for y in re.findall(r'<option value="(\d{4})"', markup))
    return Info(url, name.group(1), description.group(1) if description else "",
                int(market_id.group(1)), _stamp(opens.group(1) if opens else None),
                _stamp(closes.group(1) if closes else None), years, tuple(assets),
                prospectus[0] if prospectus else None)


def prospectus_text(markup: str) -> tuple[str, str]:
    """(title, text) of a prospectus page."""
    text = _text(_content(markup))
    if len(text) < 200:
        raise ValueError("prospectus text too short")
    title = text.split("\n", 1)[0]
    return title, text


@dataclass(frozen=True)
class Price:
    trade_day: date
    contract: str
    units: str
    dollar_volume: str
    low: str
    high: str
    last: str


def price_market(markup: str) -> str:
    found = re.search(r"Price History for\s*([^<]*)<", markup)
    return found.group(1).strip() if found else ""


def prices(markup: str) -> tuple[list[Price], list[str]]:
    """The rows of a price-history page and the rows that do not have seven cells. The page
    leaves every other <td> unclosed, so a row is split at each <td> opening."""
    rows, bad = [], []
    table = re.search(r"<TABLE[^>]*>(.*?)</TABLE>", markup, flags=re.DOTALL | re.IGNORECASE)
    if table is None:
        return [], []
    head = [_text(cell) for cell in re.findall(r"<th[^>]*>(.*?)</th>", table.group(1), flags=re.DOTALL | re.IGNORECASE)]
    if head and tuple(head) != COLUMNS:
        raise ValueError(f"price columns {head}")
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table.group(1), flags=re.DOTALL | re.IGNORECASE):
        cells = [_text(cell) for cell in re.split(r"<td[^>]*>", row, flags=re.IGNORECASE)[1:]]
        if not cells:
            continue                    # the header row
        if len(cells) != len(COLUMNS):
            bad.append(_text(row))
            continue
        day = datetime.strptime(cells[0], "%m/%d/%y").date()  # noqa: DTZ007 (a date)
        rows.append(Price(day, *cells[1:]))
    return rows, bad


def number(printed: str) -> float:
    return float(printed.replace(",", ""))


def price(printed: str) -> float | None:
    """A price as printed; 0.000 means no price (the IEM prints it for a day with no quote)."""
    value = number(printed)
    return None if value == 0 else value
