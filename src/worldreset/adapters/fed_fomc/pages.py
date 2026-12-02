"""Reading the Federal Reserve's pages: the press-release listing, a page's text, its "Last
Update" day and its links, and the target range an Implementation Note states."""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from fractions import Fraction
from typing import Any

BASE_URL = "https://www.federalreserve.gov"
ZONE = "America/New_York"
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december")
_LONG_DATE = r"([A-Z][a-z]+ \d{1,2}, \d{4})"
_LAST_UPDATE = re.compile(r'id="lastUpdate"[^>]*>\s*Last Update:\s*' + _LONG_DATE)
_RELEASE_TIME = re.compile(r'class="releaseTime">\s*For release at (\d{1,2}):(\d{2}) ([ap])\.m\. (?:EDT|EST|ET)')


@dataclass(frozen=True)
class Item:
    """One entry of the press-release listing (``/json/ne-press.json``)."""

    time: datetime      # naive, America/New_York, as the listing prints it
    title: str
    link: str           # the path, as listed
    category: str


def listing(body: bytes) -> list[Item]:
    """The listing's items; its last entry (``updateDate``) is not one."""
    items = []
    for entry in json.loads(body.decode("utf-8-sig")):
        if "l" not in entry:
            continue
        stamp = entry["d"]
        try:
            when = datetime.strptime(stamp, "%m/%d/%Y %I:%M:%S %p")    # noqa: DTZ007 (New York)
        except ValueError:
            when = datetime.strptime(stamp, "%m/%d/%Y")                 # noqa: DTZ007 (no time)
        items.append(Item(when, html.unescape(entry["t"]).strip(), entry["l"], entry.get("pt", "")))
    return items


def long_date(text: str) -> date:
    month, day, year = text.replace(",", "").split()
    return date(int(year), _MONTHS.index(month.lower()) + 1, int(day))


def last_update(markup: str) -> date | None:
    found = _LAST_UPDATE.search(markup)
    return long_date(found.group(1)) if found else None


def printed_release_time(markup: str) -> tuple[int, int] | None:
    """The (hour, minute) a press release prints ("For release at 2:00 p.m. EDT"), if any."""
    found = _RELEASE_TIME.search(markup)
    if not found:
        return None
    hour, minute, half = found.groups()
    return int(hour) % 12 + (12 if half == "p" else 0), int(minute)


def links(markup: str, pattern: str) -> list[str]:
    """The site paths the page links to that match ``pattern``, in page order, once each."""
    seen: list[str] = []
    for found in re.finditer(r'href="(?:https://www\.federalreserve\.gov)?(/[^"#?]+)"', markup):
        path = found.group(1)
        if re.fullmatch(pattern, path) and path not in seen:
            seen.append(path)
    return seen


_BLOCK = re.compile(r"</?(?:p|div|h\d|li|tr|table|thead|tbody|ul|ol|br|caption)\b[^>]*>", re.IGNORECASE)


def page_text(markup: str) -> str:
    """The page's content as text: from ``<div id="content">`` to the Last Update line, without
    scripts, the share menu or the section navigation; blocks on their own lines, table cells
    separated by " | "."""
    start = markup.find('id="content"')
    end = markup.find('id="lastUpdate"')
    if start < 0 or end < start:
        raise ValueError("page has no content block before its Last Update")
    body = markup[start:end]
    body = re.sub(r"<script.*?</script>|<style.*?</style>|<noscript.*?</noscript>", "", body,
                  flags=re.DOTALL | re.IGNORECASE)
    body = re.sub(r'<li class="share.*?</ul>\s*</li>', "", body, flags=re.DOTALL)
    body = re.sub(r'<div id="t4_nav".*?</div>', "", body, flags=re.DOTALL)
    body = re.sub(r"</t[dh]>", " | ", body, flags=re.IGNORECASE)
    body = _BLOCK.sub("\n", body)
    text = html.unescape(re.sub(r"<[^>]+>", "", body)).replace(" ", " ").replace("\r", "")
    lines = [re.sub(r"[ \t]+", " ", line).strip(" |") for line in text.split("\n")]
    text = "\n".join(line for line in lines if line and line not in ("Share", "id=\"content\">"))
    text = re.sub(r'^.*?">\n', "", text, count=1) if text.startswith('id=') else text
    if len(text) < 200:
        raise ValueError("page text too short")
    return text


# --- target range -------------------------------------------------------------------------

_NUMBER = r"\d+(?:-\d+/\d+)?|\d+/\d+|\d+\.\d+"
_RANGE = re.compile(rf"target range (?:for the federal funds rate )?(?:by [^,]{{1,40}}, )?(?:of|at|to) ({_NUMBER}) (?:percent )?to ({_NUMBER}) percent")
_IOER = re.compile(r"interest rate paid on (?:required and )?excess reserve balances (?:at|to) (\d+\.\d+) percent")
_IORB = re.compile(r"interest rate paid on reserve balances (?:at|to) (\d+\.\d+) percent")
_RRP = re.compile(r"overnight reverse repurchase (?:agreement )?operations[^.]*?at an offering rate of (\d+(?:\.\d+)?) percent")
_ACTION = re.compile(r"decided (?:today )?to (raise|lower|maintain|keep) the target range")
# The decision's own sentence, never a dissent ("preferred ... to raise the target range ...
# by 0.5 percentage point", 2022-03-16 and 2022-06-15).
_BY = re.compile(r"decided (?:today )?to (?:raise|lower) the target range for the federal funds rate by (\d+(?:/\d+)?|\d+\.\d+) percentage point")


def plain(text: str) -> str:
    """Hyphens as ASCII (the Fed prints U+2011 in "1‑1/2"), spaces collapsed."""
    return re.sub(r"\s+", " ", text.replace("‑", "-").replace("‐", "-")
                  .replace("–", "-"))


def rate(printed: str) -> float:
    """"1-3/4" -> 1.75, "1/4" -> 0.25, "0" -> 0.0, "0.75" -> 0.75."""
    if "." in printed:
        return float(printed)
    whole, _, part = printed.partition("-")
    if "/" in whole:
        return float(Fraction(whole))
    return float(int(whole) + (Fraction(part) if part else 0))


def target_range(note: str | None, statement: str) -> dict[str, Any]:
    """The target range for the federal funds rate and the administered rates, as printed.

    The range comes from the Implementation Note's directive, or, for a statement with no note
    (2020-03-23), from the statement itself; the interest rate on reserves (IOER up to 2021-06-16,
    IORB from 2021-07-28) and the ON RRP offering rate from the note. The action and, when the
    statement prints it ("by 1/4 percentage point"), the change, from the statement. A text that
    gives no range raises.
    """
    source = plain(note if note is not None else statement)
    said = plain(statement)
    found = _RANGE.search(source) or _RANGE.search(said)
    if found is None:
        raise ValueError("no target range stated")
    lower, upper = found.groups()
    reserves = _IORB.search(source) or _IOER.search(source) if note is not None else None
    reserves_name = None
    if reserves is not None:
        reserves_name = "IORB" if reserves.re is _IORB else "IOER"
    rrp = _RRP.search(source) if note is not None else None
    found_action = _ACTION.search(said)
    action = None
    if found_action:
        action = "maintain" if found_action.group(1) == "keep" else found_action.group(1)
    by = _BY.search(said)
    change = None
    if action == "maintain":
        change = 0
    elif by and action:
        change = round(rate(by.group(1)) * 100) * (1 if action == "raise" else -1)
    return {"lower": rate(lower), "upper": rate(upper), "range_printed": f"{lower} to {upper} percent",
            "action": action, "change_bp": change,
            "change_bp_from": "statement" if change is not None else None,
            "reserve_rate": float(reserves.group(1)) if reserves else None,
            "reserve_rate_name": reserves_name,
            "on_rrp_rate": float(rrp.group(1)) if rrp else None,
            "range_from": "implementation_note" if note is not None and _RANGE.search(source)
            else "statement"}
