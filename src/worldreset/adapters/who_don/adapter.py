"""WHO Disease Outbreak News, Emergency Committee and PHEIC items, and DG speeches (see README.md)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import CdxRow, copy_time, copy_url, read_copy, read_listing
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "who-don"
ARCHETYPE = "event_tables"
ADAPTER_VERSION = "who-don-v5"

LICENSE_TAG = "who:website-terms-of-use:acknowledge-WHO-per-item"
# DateCreated on notices displayed before this day is a CMS import, not publication.
CMS_MIGRATION = date(2021, 6, 1)
# Two DON listing rows are one notice; every other shared DonId (2019DON names 27 items) is not.
DUPLICATE_DON_ID = "2020-DON286"
LISTING_ROUTES = ("don", "newsitems", "speeches")
# Raw captures of WHO's old site and of the Archive's listings, read by _old_site and _captures.
EVIDENCE_ROUTES = ("cdx", "old-site-listing", "old-site-copy", "page-copy")
SITE = "https://www.who.int"
# WHO's zone (tzdata names Switzerland's zone after Zurich).
GENEVA = ZoneInfo("Europe/Zurich")
# Notices displayed before the 2021 migration were first published on WHO's old site, at
# who.int/csr/don/<slug>/en/, which answered until the end of 2021 (the 2019 archive page's last
# capture is 2021-12-04).
OLD_SITE_END = date(2021, 12, 31)
_MONTHS = ("January|February|March|April|May|June|July|August|September|October|November|"
           "December")
# A notice as an old-site listing page links it: the year archive prints the date as the link
# text and the title after it; the DON index and the Ebola DRC page print them the other way round.
_OLD_LISTED = re.compile(
    r'<a href="(?:https?://www\.who\.int)?/csr/don/([^"/]+)/en/?"[^>]*>([^<]*)</a>\s*'
    r'(?:<!--[^>]*-->)?\s*<br>\s*<span class="link_info">([^<]*)</span>', re.IGNORECASE)
_OLD_LINK = re.compile(r'href="(?:https?://www\.who\.int)?/csr/don/([^"/]+)/en/?"', re.IGNORECASE)
_OLD_DATE = re.compile(rf"\d{{1,2}} (?:{_MONTHS}) \d{{4}}")
_OLD_SLUG_NAME = re.compile(rf"(\d{{1,2}}-(?:{_MONTHS})-\d{{4}}-.+)-en", re.IGNORECASE)
_STAMP = re.compile(r'<meta name="DC\.date\.published" content="([^"]+)"')


def page_urls(route: str, item: dict[str, Any]) -> list[str]:
    """The item's public page: today's URL first, then the URLs WHO served it under before.

    WHO moved news pages from news-room/detail to news/item in October 2020 (the news/item URLs
    are first captured 2020-10-13..21). Speeches were under dg/speeches/detail in 2019-20 (the
    PHEIC statements of 2019-07-17 and 2020-01-30 are first captured there), then
    director-general/speeches/detail (the May 2023 briefings, captured there on their day), now
    news-room/speeches/item. A page published before a move was captured under its URL of the
    time, so its first capture is looked up under each one.
    """
    name = item["UrlName"]
    if route == "don":
        return [f"{SITE}/emergencies/disease-outbreak-news/item/{name}"]
    if route == "newsitems":
        path = item["ItemDefaultUrl"]
        return [f"{SITE}/news/item{path}", f"{SITE}/news-room/detail{path}"]
    if route == "speeches":
        return [f"{SITE}/{folder}/{name}" for folder in
                ("news-room/speeches/item", "director-general/speeches/detail", "dg/speeches/detail")]
    raise ValueError(f"route {route!r} has no page URL")


def item_key(route: str, item: dict[str, Any]) -> str:
    """The Record's logical key: UrlName, except for a news item, whose page path is the key.

    WHO reuses a UrlName for news items (the Ebola Emergency Committee statements of 2019-06-14
    and 2019-10-18 share one); their ItemDefaultUrl, which starts with the display date, is unique.
    """
    if route == "newsitems":
        return item["ItemDefaultUrl"].lstrip("/")
    return item["UrlName"]


def display_day(item: dict[str, Any]) -> date:
    """D, the UTC date of PublicationDateAndTime: the date WHO's site displays for the item."""
    return _instant(item["PublicationDateAndTime"]).date()


def _geneva_day(item: dict[str, Any]) -> date:
    """The date of PublicationDateAndTime in Geneva: D, or D+1 for a stamp from Geneva's
    midnight to UTC's (22:00 or 23:00Z onwards)."""
    return _instant(item["PublicationDateAndTime"]).astimezone(GENEVA).date()


def capture_days(route: str, item: dict[str, Any], *, pheic: bool) -> tuple[date, date] | None:
    """The UTC days whose Wayback captures the time rule reads for this item, or None.

    A DON created 1–7 days after D, or re-created more than 7 days after a D on or after the 2021
    migration: D through the day of DateCreated (the rule's bound is never later than DateCreated,
    so a later capture cannot change it). A PHEIC start or end: D and D+1, the days that keep the
    end of D; ``acquire`` lists the later days only when these hold no capture.
    """
    day = display_day(item)
    if route != "don":
        return (day, day + timedelta(days=1)) if pheic else None
    created = _instant(item["DateCreated"]).date()
    lag = (created - day).days
    if 1 <= lag <= 7 or (lag > 7 and day >= CMS_MIGRATION):
        return day, created
    return None


def _title(route: str, item: dict[str, Any]) -> str:
    """The heading the page shows.

    For a DON, OverrideTitle when WHO set one (2026-DON622, checked 2026-10-29); else Title plus
    TitleSuffix when that is set (the h1 of 2019-DON149, 2020-DON236 and 2020-DON251 carries the
    suffix). The suffix is not added to an OverrideTitle: on the A(H10N3) notice the h1 is the
    OverrideTitle alone, without its suffix "Disease Outbreak News".
    """
    if route != "don":
        return item["Title"]
    if item["OverrideTitle"]:
        return item["OverrideTitle"]
    if item["TitleSuffix"]:
        return f"{item['Title']} {item['TitleSuffix']}"
    return item["Title"]


def _instant(text: str) -> datetime:
    """An ISO timestamp as UTC; a timestamp with no zone is read as UTC."""
    value = datetime.fromisoformat(text)
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _near(day: date, first: CdxRow | None) -> bool:
    """A capture on the display day or the next UTC day."""
    return first is not None and 0 <= (first.time.date() - day).days <= 1


def _available(route: str, item: dict[str, Any], first: CdxRow | None, *, pheic: bool,
               reference: str, old: tuple[datetime, AvailabilityEvidence] | None = None,
               ) -> tuple[datetime, AvailabilityEvidence, str | None]:
    """When the item became public, its evidence, and a limit tag when D is not the gate.

    The agreed rule (``_by_rule``), never earlier than the end of the item's Geneva date. WHO's
    2021 import stored date-only stamps as Geneva midnight (written 22:00Z or 23:00Z), and later
    editors set stamps just after it, so a stamp from Geneva's midnight to UTC's names either its
    UTC date or the next day: "Emergency Committee press conference - 14 June 2019" is stamped
    2019-06-13T22:00Z, the 2020-DON286 notice (original page: 9 July 2020) 2020-07-08T22:00Z, the
    24 February 2020 briefing 2020-02-23T23:01Z; but 67 briefings stamped at Geneva midnight print
    the UTC date. The later date is the safe one. A Wayback capture on D shows the item was out on
    D, which keeps the end of D (the Ebola DRC end, stamped 2020-06-26T22:00Z, captured 17:30Z);
    so does a pre-migration notice's evidence on D (``old``).
    """
    available_at, evidence, limit = _by_rule(route, item, first, pheic=pheic, reference=reference,
                                             old=old)
    day, geneva_day = display_day(item), _geneva_day(item)
    shown = old[0] if old is not None else first.time if first is not None else None
    if geneva_day == day or (shown is not None and shown.date() <= day):
        return available_at, evidence, limit
    floor = end_of_day(geneva_day, "UTC")
    if available_at >= floor:
        return available_at, evidence, limit
    return floor, AvailabilityEvidence(
        "day", "source_declared_time", f"{reference}; Geneva date {geneva_day}", "UTC"), limit


def _by_rule(route: str, item: dict[str, Any], first: CdxRow | None, *, pheic: bool,
             reference: str, old: tuple[datetime, AvailabilityEvidence] | None = None,
             ) -> tuple[datetime, AvailabilityEvidence, str | None]:
    """The agreed rule on D. ``first`` is the earliest Wayback capture of the item's page over the
    days ``capture_days`` names (and, for a PHEIC item with none on D or D+1, every later day),
    under any of its URLs. ``old`` is a pre-migration notice's earliest evidence
    (``_old_evidence``)."""
    day = display_day(item)
    day_end = end_of_day(day, "UTC")
    by_day = AvailabilityEvidence("day", "source_declared_time", reference, "UTC")
    if route != "don":
        if not pheic:
            return day_end, by_day, None
        # ``first`` is set: run() makes a PHEIC item without any capture a Gap.
        if _near(day, first):
            return day_end, _day_kept_by(reference, first), None
        return first.time, _by_capture(first), "pheic_opened_at_first_capture"
    if old is not None:
        # A pre-migration notice: its earliest evidence, never before the end of D. Some went up
        # on the old site a day or more after the date they print (2019-DON176, dated 11 July
        # 2019: its page's first copy says published 12 July 18:27, and the Ebola DRC page of
        # 12 July 07:51 does not link it yet), so the printed date is not evidence alone.
        when, evidence = old
        if when <= day_end:
            return day_end, AvailabilityEvidence(
                "day", "source_declared_time", f"{reference}; {evidence.reference}", "UTC"), None
        return when, evidence, "opened_after_display_day"
    created = _instant(item["DateCreated"])
    lag = (created.date() - day).days
    if lag <= 0:
        return day_end, by_day, None
    if lag > 7 and _near(day, first):
        return day_end, _day_kept_by(reference, first), None
    # The earlier of DateCreated and the first capture; a back-dated notice (lag 1–7) never
    # before the end of D.
    if first is not None and first.time < created:
        bound, evidence = first.time, _by_capture(first)
    else:
        bound = created
        evidence = AvailabilityEvidence(
            "exact", "direct_public_time", f"{reference}&DateCreated={item['DateCreated']}")
    if lag > 7:
        return bound, evidence, "recreated_not_on_display_day"
    if bound <= day_end:
        return day_end, by_day, None
    return bound, evidence, None


def _first_capture(urls: list[str], rows: list[CdxRow]) -> CdxRow | None:
    """The earliest of ``rows`` whose own URL is one of ``urls``, the item's page URLs, so a
    copy of the item's page and not of another URL the Archive files under the same key (one
    listing holds a capture of "news-room/detail//05-05-2023-…", with a doubled slash). Scheme,
    "www.", percent-encoding, case and a trailing slash do not count: WHO serves the same page
    for each. Whether a page at the item's URL was the item cannot be told from the URL: a
    UrlName WHO reused for another page would pass (none is reused in the speeches or notices
    listings; a news path starts with its date).
    """
    pages = {_page_path(url) for url in urls}
    return min((row for row in rows if _page_path(row.original) in pages),
               key=lambda row: row.time, default=None)


def _page_path(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    return (parts.hostname or "").removeprefix("www."), unquote(parts.path).rstrip("/").lower()


def _day_kept_by(reference: str, first: CdxRow) -> AvailabilityEvidence:
    """The display day, citing the capture on D or D+1 that keeps it."""
    return AvailabilityEvidence(
        "day", "source_declared_time",
        f"{reference}; first capture {copy_url(first.timestamp, first.original)}", "UTC")


def _by_capture(first: CdxRow) -> AvailabilityEvidence:
    """Evidence of the copy the Archive took first, by its URL (which names the page's URL)."""
    return AvailabilityEvidence("exact", "exact_payload_capture",
                                copy_url(first.timestamp, first.original))


class _OldSite(NamedTuple):
    listed: set[OldListing]                             # what the listing pages list
    shown: list[tuple[datetime, set[str], str]]         # (capture time, linked slugs, copy URL)
    stamps: dict[str, list[tuple[str, str]]]            # UrlName -> [(stamp, reference)]


def _old_evidence(item: dict[str, Any], slugs: frozenset[str], rows: list[CdxRow],
                  site: _OldSite) -> tuple[datetime, AvailabilityEvidence] | None:
    """The earliest evidence that a pre-migration notice was public, or None: the first capture
    of its old or today's page, the DC.date.published of its old page's first copy, or the first
    copy of an old-site listing page that links it."""
    urls = page_urls("don", item) + [old_page_url(slug) for slug in sorted(slugs)]
    found: list[tuple[datetime, AvailabilityEvidence]] = []
    first = _first_capture(urls, rows)
    if first is not None:
        found.append((first.time, _by_capture(first)))
    for stamp, reference in site.stamps.get(item["UrlName"], ()):
        shown = stamp_time(stamp, item)
        if shown is not None:
            found.append((shown[0], AvailabilityEvidence(
                "day" if shown[1] else "exact", "source_declared_time", reference,
                "UTC" if shown[1] else None)))
    linked = sorted((seen, url, min(slugs & links))
                    for seen, links, url in site.shown if slugs & links)
    if linked:
        seen, url, slug = linked[0]
        found.append((seen, AvailabilityEvidence(
            "exact", "exact_payload_capture", f"{url}#links={old_page_url(slug)}")))
    return min(found, key=lambda pair: pair[0], default=None)


class _Listed:
    def __init__(self, route: str, item: dict[str, Any], capture: CapturedArtifact) -> None:
        self.route = route
        self.item = item
        self.capture = capture


class WhoDonAdapter:
    """Read the Raw captures a selection names and emit Records with explicit gaps."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        pheic = set(self.selection.get("pheic_url_names", ()))
        captured = self._captures(recorder)
        site = self._old_site(recorder)
        listed: list[_Listed] = []
        for entry in self.selection["captures"]:
            route = entry["route"]
            if route in EVIDENCE_ROUTES:
                continue
            if route not in LISTING_ROUTES:
                raise ValueError(f"route {route!r} is not implemented")
            filename = entry["filename"]
            try:
                capture = recorder.load(filename)
                items = json.loads(capture.path.read_bytes())["value"]
            except OSError:
                recorder.gap(filename, "missing_file")
                continue
            except (ValueError, KeyError):
                recorder.gap(filename, "bad_capture")
                continue
            listed.extend(_Listed(route, item, capture) for item in items)
        # The 2020-DON286 pair is one notice listed twice: "influenza-a(h1n2)-variant-virus-brazil"
        # stamped 2020-07-08T22:00Z (Geneva midnight of 9 July) and "2020-DON286" stamped
        # 2020-07-09T18:00Z. As agreed the earlier-stamped row is kept; the Geneva date opens it
        # at the end of 9 July, the date its original page prints. The two rows differ in title
        # and date and are one notice by decision, so the content compared is the identity
        # itself; the other row counts as a duplicate copy.
        listed.sort(key=lambda row: _instant(row.item["PublicationDateAndTime"]))
        copies = recorder.native_copies()
        for row in listed:
            identity = (DUPLICATE_DON_ID if row.route == "don" and row.item["DonId"] == DUPLICATE_DON_ID
                        else item_key(row.route, row.item))
            copies.add(identity, identity, row)
        limits: dict[str, list[str]] = {
            "pheic_opened_at_first_capture": [], "recreated_not_on_display_day": [],
            "opened_after_display_day": []}
        slugs = old_slugs([row.item for row in copies.kept()
                           if row.route == "don" and premigration(row.item)], site.listed)
        for row in copies.kept():
            key = item_key(row.route, row.item)
            is_pheic = row.item["UrlName"] in pheic
            if row.route == "don" and premigration(row.item):
                old = _old_evidence(row.item, slugs[key], captured.get(key, []), site)
                if old is None:
                    # Some notices went up on the old site days after the date they print, so
                    # the printed date alone does not date one: with no capture, no stamp and
                    # no listing that shows it, nothing does.
                    recorder.gap(key, "not_captured")
                    continue
                record, limit = self._record(row, None, False, old)
                recorder.record(record)
                if limit:
                    limits[limit].append(record.logical_key)
                continue
            first = _first_capture(page_urls(row.route, row.item), captured.get(key, []))
            if is_pheic and first is None:
                # The rule keeps the end of D for a PHEIC start or end only with a capture on D
                # or D+1, and otherwise opens it at its first capture: with none, nothing dates it.
                recorder.gap(key, "pheic_not_captured")
                continue
            record, limit = self._record(row, first, is_pheic)
            recorder.record(record)
            if limit:
                limits[limit].append(record.logical_key)
        extras = {key: names for key, names in limits.items() if names}
        return recorder.finish(extras=extras or None)

    def _captures(self, recorder: RunRecorder) -> dict[str, list[CdxRow]]:
        """The HTTP 200 captures of each item, by logical key, over all its listings (one per URL
        its page has had)."""
        found: dict[str, list[CdxRow]] = {}
        for entry in self.selection["captures"]:
            if entry["route"] != "cdx":
                continue
            filename, key = entry["filename"], entry["key"]
            try:
                rows = read_listing(recorder.load(filename).path)
            except OSError:
                recorder.gap(filename, "missing_file")
                continue
            except (ValueError, KeyError):
                recorder.gap(filename, "bad_capture")
                continue
            found.setdefault(key, []).extend(row for row in rows if row.statuscode == "200")
        return found

    def _old_site(self, recorder: RunRecorder) -> _OldSite:
        """What the old site's Raw captures say: the notices the listing pages list (date and
        title), the slugs each listing-page copy links (with its capture time), and each old
        page's stamp."""
        site = _OldSite(set(), [], {})
        for entry in self.selection["captures"]:
            route, filename = entry["route"], entry["filename"]
            if route not in ("old-site-listing", "old-site-copy", "page-copy"):
                continue
            try:
                capture = recorder.load(filename)
                if route == "old-site-listing":
                    continue
                html = read_copy(recorder.load, filename).decode("utf-8", "replace")
            except OSError:
                recorder.gap(filename, "missing_file")
                continue
            except (ValueError, KeyError):
                recorder.gap(filename, "bad_capture")
                continue
            if route == "page-copy":
                stamp = old_stamp(html)
                if stamp is not None:           # a renamed page has a copy under each slug
                    site.stamps.setdefault(entry["key"], []).append(
                        (stamp, f"{capture.url}#DC.date.published={stamp}"))
                continue
            site.shown.append((copy_time(capture.url), old_linked(html), capture.url))
            site.listed.update(old_listed(html))
        return site

    def _record(self, row: _Listed, first: CdxRow | None, pheic: bool,
                old: tuple[datetime, AvailabilityEvidence] | None = None) -> tuple[Record, str | None]:
        item, route = row.item, row.route
        url_name, key = item["UrlName"], item_key(route, item)
        available_at, evidence, limit = _available(
            route, item, first, pheic=pheic, reference=f"{row.capture.url}#UrlName={url_name}",
            old=old)
        payload: dict[str, Any] = {
            "url_name": url_name,
            # WHO prints "" for one notice (06-july-2018-ebola-drc-en): no DonId.
            "don_id": (item["DonId"] or None) if route == "don" else None,
            "title": _title(route, item),
            "item_type": ("pheic_announcement" if pheic
                          else "don" if route == "don" else "ec_statement"),
            "news_type": (item["NewsType"] if route == "newsitems"
                          else "Speech" if route == "speeches" else None),
            "display_date": display_day(item).isoformat(),
            "who_url": page_urls(route, item)[0],
        }
        return Record(
            record_id=f"{SOURCE_ID}:{key}:1",
            source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=key, vintage_key="1", native_order=None,
            available_at=available_at, availability=evidence,
            payload_kind="notice", payload=payload,
            provenance=row.capture.as_provenance(), license_tag=LICENSE_TAG,
        ), limit


# --- notices displayed before the 2021 migration --------------------------------------------


class OldListing(NamedTuple):
    """One notice an old-site listing page links: the slug of its page (lower case), and the
    date and title printed beside the link."""

    slug: str
    day: date
    title: str


def premigration(item: dict[str, Any]) -> bool:
    """A notice displayed before the 2021 migration and created there more than 7 days later."""
    day = display_day(item)
    return (_instant(item["DateCreated"]).date() - day).days > 7 and day < CMS_MIGRATION


def old_listing_pages(years: Iterable[int]) -> dict[str, str]:
    """The old site's pages that listed notices: each year's archive, the DON index, and the
    Ebola DRC situation-report page, which linked the weekly Ebola updates of 2018-20."""
    pages = {f"year-{year}": f"{SITE}/csr/don/archive/year/{year}/en/" for year in sorted(years)}
    pages["don-index"] = f"{SITE}/csr/don/en/"
    pages["ebola-drc-sitreps"] = f"{SITE}/ebola/situation-reports/drc-2018/en/"
    return pages


def old_page_url(slug: str) -> str:
    return f"{SITE}/csr/don/{slug}/en/"


def old_listed(html: str) -> list[OldListing]:
    """The notices an old-site listing page links, with the date and title it prints."""
    found = []
    for slug, first, second in _OLD_LISTED.findall(html):
        printed, title = (first, second) if _OLD_DATE.fullmatch(first.strip()) else (second, first)
        day = datetime.strptime(f"{printed.strip()} +0000", "%d %B %Y %z").date()
        found.append(OldListing(slug.lower(), day, " ".join(title.split())))
    return found


def old_linked(html: str) -> set[str]:
    """The slugs of every notice page an old-site page links (lower case)."""
    return {slug.lower() for slug in _OLD_LINK.findall(html)}


def old_slugs(notices: Iterable[dict[str, Any]],
              listed: Iterable[OldListing]) -> dict[str, frozenset[str]]:
    """The slugs of each pre-migration notice's old page, by UrlName (several when WHO renamed the
    page: "14-january-2020-novel-coronavirus-thailand" and "...-thailand-ex-china").

    Most UrlNames migrated from the old site keep the slug ("06-july-2018-ebola-drc-en"). For the
    others ("2019-DON166") the listing pages give it: the notices printed on D or the Geneva
    date whose title holds every word of the notice's (Title, OverrideTitle, or Title with its
    TitleSuffix), or the other way round: WHO's titles drift ("Middle East respiratory syndrome
    coronavirus – Saudi Arabia" is listed as "... (MERS-CoV) – Saudi Arabia"). A slug two
    notices could claim belongs to neither.
    """
    by_day: dict[date, set[OldListing]] = {}
    for entry in listed:
        by_day.setdefault(entry.day, set()).add(entry)
    found: dict[str, frozenset[str]] = {}
    named: set[str] = set()                   # notices whose UrlName names their slug
    claimants: dict[str, set[str]] = {}       # slug -> the notices (by identity) claiming it
    for item in notices:
        identity = DUPLICATE_DON_ID if item["DonId"] == DUPLICATE_DON_ID else item["UrlName"]
        if named_by_old_slug(item):
            named.add(item["UrlName"])
            found[item["UrlName"]] = frozenset({item["UrlName"][:-3].lower()})
        else:
            titles = [words for words in (
                _words(item["Title"]), _words(item["OverrideTitle"]),
                _words(f"{item['Title']} {item['TitleSuffix']}")) if words]
            found[item["UrlName"]] = frozenset(
                entry.slug for day in {display_day(item), _geneva_day(item)}
                for entry in by_day.get(day, ())
                if any(title <= _words(entry.title) or _words(entry.title) <= title
                       for title in titles))
        for slug in found[item["UrlName"]]:
            claimants.setdefault(slug, set()).add(identity)
    # A slug the UrlName names stays that notice's; a matched one must be claimed once.
    return {name: slugs if name in named
            else frozenset(slug for slug in slugs if len(claimants[slug]) == 1)
            for name, slugs in found.items()}


def named_by_old_slug(item: dict[str, Any]) -> bool:
    """Whether the UrlName is the old page's slug plus "-en" (as for most notices of 2017-18)."""
    return _OLD_SLUG_NAME.fullmatch(item["UrlName"]) is not None


def old_stamp(html: str) -> str | None:
    """The old page's DC.date.published, as printed ("2019-07-12 18:27:03"), or None."""
    match = _STAMP.search(html)
    return None if match is None else match[1]


def stamp_time(stamp: str, item: dict[str, Any]) -> tuple[datetime, bool] | None:
    """When an old page's DC.date.published shows the notice out, and whether that is a whole
    day; None when it shows nothing.

    The stamp is the page's last (re-)publication before the capture, so an upper bound of its
    first publication; it names no zone and is read as UTC, the latest it can mean (WHO's CMS ran
    on Geneva time, one or two hours ahead). A stamp of exactly 00:00:00 is a date someone set,
    not a publication time (four of the 332 backfill stamps): on or before the printed date (D or
    the Geneva date) it only restates that date, which is not evidence; a later date stands for
    the end of that date.
    """
    value = datetime.fromisoformat(stamp).replace(tzinfo=UTC)
    if value.time() != time(0):
        return value, False
    if value.date() <= _geneva_day(item):
        return None
    return end_of_day(value.date(), "UTC"), True


def _words(title: str) -> frozenset[str]:
    """A title's words, lower case, without punctuation or "the"."""
    return frozenset(re.findall(r"[a-z0-9]+", title.lower())) - {"the"}
