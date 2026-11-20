"""Eurostat euro-indicator releases, and the HICP rows each flash and final prints (see README.md).

The selection ``acquire.py`` writes names the feed pages, the release window, the HICP months,
Eurostat's originals of overwritten months and the Wayback first versions (``copies``); every
other file is found by name: ``pages/<code>.html``, ``pdf/<CODE>-EN.pdf``,
``hicp/<dataset>-<month>.json``, ``originals/<dataset>-<month>-<release>.<format>``.

Documents: one ``release`` Record per feed entry published inside the window, at its
``<published>`` time. Its text is the release as published: the HTML page from 2024-02-20, the
EN PDF before. When today's text is a later one (a Corrigendum box on the page, a PDF uploaded
after publication: its URL's ``t=``), today's text is a later version at the correction's own
time, and the first version is the Wayback copy from before it, else the feed's title and
summary.

HICP rows: one ``hicp`` Record per coicop x geo x month and release (FLS flash, FIN final) for
the ten aggregates the flash prints. The dataset is never taken on its own word: a cell opens at
a release only when that release's own tables show it, or when every cell the release prints for
the month equals the dataset (then the month's dataset rows are that release's copy, the index
and the cells it does not print included). Otherwise only the printed cells open and the rest is a
Gap; the dataset's value becomes a later version only at a dated correction (a later version of
the release whose tables agree, the update day a dataset description states for Eurostat's own
original) or where a later release prints it ("2.1r"). A release whose tables are not read
opens only the rate its title states. The printed "Euro area" and "EU" are the dataset's EA and
EU (changing composition); the fixed compositions (EA19, EA20, EA21, EU28, EU27_2020) are not
printed and differ from them in enlargement years (2026-01 unprocessed food y/y: EA 4.2 as
printed, EA21 4.3), so they open only with a month that agrees.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from worldreset.adapters._eurostat.feed import (
    FeedEntry,
    feed_file,
    gdp_estimate,
    headline_rate,
    hicp_release,
    parse_feed,
)
from worldreset.adapters._eurostat.jsonstat import JsonStat, read_jsonstat
from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.eurostat_releases.originals import described_updates, read_original
from worldreset.adapters.eurostat_releases.printed_cells import Printed, pdf_cells, table_cells
from worldreset.adapters.eurostat_releases.release_page import (
    corrigendum_time,
    html_release,
    pdf_text,
    without_contacts,
)
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import copy_time, origin_last_modified, read_copy, read_listing
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import end_of_day

SOURCE_ID = "eurostat-releases"
ARCHETYPE = "text_documents"
ADAPTER_VERSION = "eurostat-releases-v2"
ZONE = "Europe/Luxembourg"
LICENSE_TAG = "eurostat:cc-by-4.0:cite-eurostat"
# The ten aggregates the flash estimate prints, with readable labels. prc_hicp_fpd (ECOICOP 2,
# from 2026-01) calls the all-items index TOTAL; it is stored as CP00 like before.
AGGREGATES = {
    "CP00": "All-items HICP",
    "TOT_X_NRG": "All-items excluding energy",
    "TOT_X_NRG_FOOD_NP": "All-items excluding energy and unprocessed food",
    "TOT_X_NRG_FOOD": "All-items excluding energy, food, alcohol and tobacco (core inflation)",
    "FOOD": "Food, alcohol and tobacco",
    "FOOD_P": "Processed food, alcohol and tobacco",
    "FOOD_NP": "Unprocessed food",
    "NRG": "Energy",
    "IGD_NNRG": "Non-energy industrial goods",
    "SERV": "Services",
}
COLUMNS = ("annual_rate", "monthly_rate", "index")
# prc_hicp_fp holds a later vintage, not the first prints, for the finals up to this reference
# month: every final of 2017-01..2017-11, 2018-01, -02, -03, -04, -06, -08, -10, -11 and 2019-01, -02
# read disagrees with it somewhere, while those of 2019-03, 2019-04 and 2020-06..2020-11 agree on
# every cell they publish (the United Kingdom, printed ":" in 2019-03, 2019-04, 2020-07, -09 and
# -10, left out, its rows closed), and so do the HTML-era ones read. Agreement inside the span
# could be rounding luck, so these finals open their printed cells only, never the dataset's rows.
LATER_VINTAGE_FINALS_UNTIL = "2019-02"
# Today's release page lives at both spellings; the Archive holds copies under each, and
# acquire.py saves one CDX listing per spelling.
PAGE_FORMS = ("https://ec.europa.eu/eurostat/web/products-euro-indicators/w/{code}",
              "https://ec.europa.eu/eurostat/en/web/products-euro-indicators/w/{code}")
Cell = tuple[float | None, str | None]            # value, flags
Row = dict[str, Cell]                             # column -> cell


def dataset(month: str) -> str:
    """prc_hicp_fp up to 2025-12; prc_hicp_fpd (ECOICOP 2, base 2025=100) from 2026-01."""
    return "prc_hicp_fpd" if month >= "2026-01" else "prc_hicp_fp"


def index_unit(month: str) -> str:
    """The index the releases of ``month`` print the base of: 2015=100 to 2025-12, then 2025=100
    (prc_hicp_fpd's flash rows hold only I25)."""
    return "I25" if month >= "2026-01" else "I15"


# The Raw captures, by name (acquire.py writes them).
def hicp_file(month: str) -> str:
    return f"hicp/{dataset(month)}-{month}.json"


def original_file(item: Mapping[str, Any]) -> str:
    return f"originals/{dataset(item['month'])}-{item['month']}-{item['release']}.{item['format']}"


def page_file(code: str) -> str:
    return f"pages/{code}.html"


def pdf_file(code: str) -> str:
    return f"pdf/{code.upper()}-EN.pdf"


def listing_file(code: str, form: int) -> str:
    return f"wayback/cdx/{code}-{form}.json"


def upload_time(url: str) -> datetime:
    """The upload time a PDF URL's ``t=`` (epoch milliseconds) states; every EN PDF link carries
    one, so a URL without it raises."""
    stamps = parse_qs(urlsplit(url).query).get("t")
    if stamps is None:
        raise ValueError(f"PDF URL without t=: {url}")
    return datetime.fromtimestamp(int(stamps[0]) / 1000, UTC)


@dataclass(frozen=True)
class Version:
    """One version of a release's text, and the cells it prints."""

    kind: str                     # feed, page, pdf, wayback-page, wayback-pdf, corrigendum-<day>, pdf-reupload
    text: str
    at: datetime
    evidence: AvailabilityEvidence
    capture: CapturedArtifact
    tables: list[list[list[str]]] | None = None   # an HTML-era page's tables
    pdf: str | None = None                        # a PDF's text


class EurostatReleasesAdapter:
    """Read the feed, then the release documents and the HICP rows the selection names."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.start, self.end = (date.fromisoformat(selection[key]) for key in ("start_day", "end_day"))
        if self.end < self.start:
            raise ValueError("end_day is before start_day")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        entries: dict[str, tuple[FeedEntry, CapturedArtifact]] = {}
        for page in self.selection["feed_pages"]:
            try:
                capture = recorder.load(feed_file(page))
                parsed = parse_feed(capture.path.read_bytes())
            except (OSError, ValueError) as error:
                recorder.gap(feed_file(page), f"feed_unavailable:{type(error).__name__}")
                continue
            for entry in parsed:
                entries.setdefault(entry.code, (entry, capture))
        releases: dict[tuple[str, str], FeedEntry] = {}
        for entry, _ in entries.values():
            kind = hicp_release(entry.title, entry.published.date())
            if kind:
                releases.setdefault((kind[1], kind[0]), entry)
        codes = self.selection.get("codes")
        versions: dict[str, list[Version]] = {}
        for entry, capture in sorted(entries.values(), key=lambda pair: pair[0].published):
            if self.start <= entry.published.date() <= self.end and (codes is None or entry.code in codes):
                versions[entry.code] = self._versions(recorder, entry, capture)
                for version in versions[entry.code]:
                    recorder.record(_release_record(entry, version))
        # The cells every version of every HICP release read prints (None: no table read), and
        # the cells they print of months other than their own: a later print of that month.
        printed = {entry.code: [self._printed(recorder, version, kind, month) for version in versions[entry.code]]
                   for (month, kind), entry in releases.items() if entry.code in versions}
        reprints: dict[tuple[str, str, str, str], list[tuple[Version, str, tuple[float, str]]]] = {}
        for (own, _), entry in releases.items():
            for version, cells in zip(versions.get(entry.code, []), printed.get(entry.code, []), strict=True):
                for key, value in (cells or {}).items():
                    if key[3] != own:
                        reprints.setdefault(key, []).append((version, entry.code, value))
        for month in self.selection.get("hicp", []):
            for kind in ("FLS", "FIN"):
                entry = releases.get((month, kind))
                if entry is not None and (entry.code not in versions or not self.selection.get("documents")):
                    # The rows of a release whose own text is not read would open on the dataset's
                    # word: the selection must read every release of the months it asks for.
                    raise ValueError(f"HICP {month} {kind}: its release {entry.code} is not among "
                                     "the documents this selection reads")
            self._hicp(recorder, month, releases, versions, printed, reprints)
        return recorder.finish(extras={"feed_entries": len(entries)})

    # Documents -----------------------------------------------------------------------------

    def _versions(self, recorder: RunRecorder, entry: FeedEntry, feed: CapturedArtifact) -> list[Version]:
        """The release's text as first published, then any later version, in time order."""
        published = _exact(f"{entry.link}#published")
        first = Version("feed", f"{entry.title}\n\n{entry.summary}", entry.published, published, feed)
        feed_only = [first]
        if entry.corrigendum:
            # Today's feed summary carries the marker; without the page that says when, the
            # marked summary opens at the end of the marker's day.
            feed_only.append(Version(
                f"corrigendum-{entry.corrigendum}",
                f"{entry.title}\n\n(CORRIGENDUM {entry.corrigendum}) {entry.summary}",
                end_of_day(entry.corrigendum, ZONE), _day(f"{entry.link}#corrigendum={entry.corrigendum}"),
                feed))
        if not self.selection.get("documents"):
            return feed_only
        try:
            page = recorder.load(page_file(entry.code))
            release = html_release(page.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            recorder.gap(page_file(entry.code), f"page_unavailable:{type(error).__name__}")
            return feed_only
        if release is not None:
            text = f"{entry.title}\n\n{release.text}"
            if release.corrigendum is None and entry.corrigendum is None:
                return [Version("page", text, entry.published, published, page, tables=release.tables)]
            if entry.corrigendum is None:
                # A Corrigendum box the feed does not date: today's page holds a correction
                # made at an unknown time, so it never opens.
                recorder.gap(page.locator, f"corrigendum_undated:{entry.code}")
                return feed_only
            changed = corrigendum_time(release.corrigendum or "", entry.corrigendum)
            box = f"Corrigendum: {release.corrigendum}\n\n" if release.corrigendum else ""
            later = Version(f"corrigendum-{entry.corrigendum}", f"{entry.title}\n\n{box}{release.text}",
                            changed, _exact(f"{page.url}#corrigendum={changed.isoformat()}"), page,
                            tables=release.tables)
            return [self._copy(recorder, entry, changed, len(PAGE_FORMS)) or first, later]
        try:
            pdf = recorder.load(pdf_file(entry.code))
            text = without_contacts(pdf_text(pdf.path.read_bytes()))
            uploaded = upload_time(pdf.url)
        except (OSError, ValueError) as error:
            recorder.gap(pdf_file(entry.code), f"pdf_unavailable:{type(error).__name__}")
            return feed_only
        if uploaded <= entry.published:
            return [Version("pdf", f"{entry.title}\n\n{text}", entry.published, published, pdf, pdf=text)]
        # Re-uploaded after publication: today's PDF opens at its upload time.
        later = Version("pdf-reupload", f"{entry.title}\n\n{text}", uploaded,
                        AvailabilityEvidence("exact", "direct_public_time", f"{pdf.url}#t"), pdf, pdf=text)
        return [self._copy(recorder, entry, uploaded, 1) or first, later]

    def _copy(self, recorder: RunRecorder, entry: FeedEntry, changed: datetime,
              forms: int) -> Version | None:
        """The Wayback copy that is the release as first published: one of the captures the
        saved CDX listings name (the evidence of what the Archive held), taken after publication
        and before ``changed``; a page without a Corrigendum box yet. None when the Archive has
        none: the feed text is then the first version."""
        try:
            stamps = {row.timestamp for form in range(forms)
                      for row in read_listing(recorder.load(listing_file(entry.code, form)).path)}
        except (OSError, ValueError) as error:
            recorder.gap(listing_file(entry.code, 0), f"wayback_listing_unavailable:{type(error).__name__}")
            return None
        filename = self.selection.get("copies", {}).get(entry.code)
        if filename is None:
            return None
        try:
            copy = recorder.load(filename)
            body = read_copy(recorder.load, filename)
            taken = copy_time(copy.url)
            if f"{taken:%Y%m%d%H%M%S}" not in stamps or not entry.published <= taken < changed:
                raise ValueError(f"taken {taken}: not listed, or outside {entry.published}..{changed}")
            if filename.endswith(".pdf"):
                # The origin's Last-Modified when the Archive took it: the file as published.
                modified = origin_last_modified(recorder.load, filename)
                if modified is None or modified > entry.published:
                    raise ValueError(f"the copy's origin Last-Modified {modified} is not before publication")
                text = without_contacts(pdf_text(body))
                return Version("wayback-pdf", f"{entry.title}\n\n{text}", entry.published,
                               _exact(f"{copy.url}#published={entry.published.isoformat()}"), copy,
                               pdf=text)
            release = html_release(body.decode("utf-8"))
            if release is None or release.corrigendum is not None:
                raise ValueError("not the release as first published")
        except (OSError, ValueError) as error:
            recorder.gap(filename, f"wayback_copy_unusable:{type(error).__name__}")
            return None
        return Version("wayback-page", f"{entry.title}\n\n{release.text}", entry.published,
                       _exact(f"{copy.url}#published={entry.published.isoformat()}"), copy,
                       tables=release.tables)

    # HICP rows ------------------------------------------------------------------------------

    def _hicp(self, recorder: RunRecorder, month: str, releases: dict[tuple[str, str], FeedEntry],
              versions: dict[str, list[Version]], printed: dict[str, list[Printed | None]],
              reprints: dict[tuple[str, str, str, str], list[tuple[Version, str, tuple[float, str]]]]) -> None:
        try:
            capture = recorder.load(hicp_file(month))
            cube = read_jsonstat(capture.path.read_bytes())
        except (OSError, ValueError, KeyError) as error:
            recorder.gap(hicp_file(month), f"hicp_unavailable:{type(error).__name__}", period=month)
            return
        updated = described_updates(cube.description).get(month)
        originals = {item["release"]: item for item in self.selection.get("originals", [])
                     if item["month"] == month}
        if (updated is None) != (not originals):
            # Eurostat announces each overwrite in the description and links the original: a
            # month announced without its original here (or the reverse) must not pass quietly.
            raise ValueError(f"{dataset(month)} {month}: described update {updated}, "
                             f"originals {sorted(originals)}")
        base = re.search(r"\d{4}=100", cube.labels["unit"][index_unit(month)]).group()
        for release in ("FLS", "FIN"):
            entry = releases.get((month, release))
            if entry is None:
                recorder.gap(capture.locator, f"release_not_in_feed:{release}", period=month)
                continue
            common = {"entry": entry, "code": entry.code, "month": month, "release": release,
                      "index_base": base, "capture": capture, "dataset": dataset(month),
                      "labels": cube.labels["geo"]}
            current = {key: row for key, row in _dataset_rows(cube, month, release).items()
                       if key[1] in AGGREGATES}
            if release in originals:
                self._from_original(recorder, common, originals[release], current, updated)
                continue
            later = {key: prints for key, prints in reprints.items() if key[3] == month} if release == "FIN" else {}
            self._proven(recorder, common, current, versions[entry.code], printed[entry.code], later)

    def _from_original(self, recorder: RunRecorder, common: dict[str, Any], item: dict[str, Any],
                       current: dict[tuple[str, str], Row], updated: date) -> None:
        """A month Eurostat overwrote: every first print from its original, and the dataset's row,
        where it differs, from the end of the update day the description states."""
        month, release, entry = common["month"], common["release"], common["entry"]
        try:
            source = recorder.load(original_file(item))
            original = read_original(source.path.read_bytes(), item["format"], month, release)
        except (OSError, ValueError) as error:
            recorder.gap(original_file(item), f"original_unavailable:{type(error).__name__}", period=month)
            return
        overwritten = AvailabilityEvidence(
            "day", "source_declared_time",
            f"{common['capture'].url}#description=updated-on-{updated};original={source.url}",
            source_local_zone=ZONE)
        units = _units(month)
        rows = {(geo, coicop) for geo, coicop, unit in original if unit in units.values()}
        for geo, coicop in sorted(rows | set(current)):
            if coicop not in AGGREGATES:
                continue
            first = {column: original[(geo, coicop, unit)] for column, unit in units.items()
                     if (geo, coicop, unit) in original}
            now = current.get((geo, coicop), {})
            if first:
                recorder.record(_hicp_record(common, geo, coicop, first, "original", entry.published,
                                             release, _exact(f"{entry.link}#published")))
            if _values(first) != _values(now):
                recorder.record(_hicp_record(common, geo, coicop, now, "corrected", end_of_day(updated, ZONE),
                                             f"{release}-corrected-{updated}", overwritten))

    def _printed(self, recorder: RunRecorder, version: Version, kind: str, month: str) -> Printed | None:
        """Every cell one version of an HICP release prints; None when it has no table (the feed's
        text) or its table cannot be read whole (a Gap): an areas table must list exactly the
        countries of its period, so a row lost to the text layer cannot pass unseen."""
        try:
            if version.tables is not None:
                cells = table_cells(version.tables) or None
            elif version.pdf is not None:
                cells = pdf_cells(version.pdf)
            else:
                return None
            countries = {key[0] for key in cells or {} if key[3] == month and key[1] == "CP00"} - {"EA", "EU"}
            # A final always prints its countries (an areas table not read would leave agreement
            # judged on the aggregates alone); a flash prints them in some periods only.
            if (countries or kind == "FIN") and countries != expected_countries(kind, month):
                raise ValueError(f"areas table of {month} lists {sorted(countries ^ expected_countries(kind, month))} "
                                 "against the countries of its period")
            return cells
        except ValueError as error:
            recorder.gap(version.capture.locator, f"release_table_unread:{error}")
        return None

    def _proven(self, recorder: RunRecorder, common: dict[str, Any], current: dict[tuple[str, str], Row],
                versions: list[Version], printed: list[Printed | None],
                later: dict[tuple[str, str, str, str], list[tuple[Version, str, tuple[float, str]]]]) -> None:
        """The rows of one month and release, each opening only on the evidence of a print."""
        entry, month, release = common["entry"], common["month"], common["release"]
        opened: dict[tuple[str, str], Row] = {}
        shown_cells: set[tuple[tuple[str, str], str]] = set()     # (row, column) some print showed

        def emit(key: tuple[str, str], values: Row, proof: str, at: datetime, version: str,
                 evidence: AvailabilityEvidence, code: str) -> None:
            if opened.get(key) != values:
                opened[key] = values
                shown_cells.update((key, column) for column in values)
                recorder.record(_hicp_record({**common, "code": code}, *key, values, proof, at, version,
                                             evidence))

        agreed = False
        for number, (version, cells) in enumerate(zip(versions, printed, strict=True)):
            shown = {key[:3]: value for key, value in (cells or {}).items() if key[3] == month}
            if number == 0:
                # Every HICP title states the euro area's all-items annual rate.
                shown.setdefault(("EA", "CP00", "RCH_A"), (headline_rate(entry.title), ""))
            evidence = _exact(f"{entry.link}#published") if number == 0 else version.evidence
            later_vintage = release == "FIN" and month <= LATER_VINTAGE_FINALS_UNTIL
            # An area printed as not available or confidential (":", "c") is not published by this
            # release: its rows stay closed, and it is left out of the agreement test, so the rest
            # of the month can still be the release's copy.
            absent = {geo for (geo, _, _), (value, _) in shown.items() if value is None}
            published = {key: cell for key, cell in shown.items() if key[0] not in absent}
            # An aggregate that includes an area printed not available (":") was computed with an
            # estimate of it, which the dataset may since have replaced: it opens printed cells
            # only. A confidential area ("c") is in its aggregates with its own data.
            estimated = set().union(*(aggregates_including(geo, month) for (geo, _, _), (value, flags)
                                      in shown.items() if value is None and flags == ":"))
            if cells and not later_vintage and _agrees(published, current):
                # Every cell this version prints is the dataset's: its rows are this release's copy.
                for key, values in current.items():
                    if key[0] not in absent | estimated:
                        emit(key, values, "month_agrees" if number == 0 else "corrected", version.at,
                             release if number == 0 else f"{release}-corrected-{version.at.date()}",
                             evidence, entry.code)
                for key, values in _printed_rows(shown).items():
                    if key[0] in estimated:
                        emit(key, values, "printed", version.at,
                             release if number == 0 else f"{release}-printed-{version.at.date()}",
                             evidence, entry.code)
                absent |= estimated
                agreed = True
                break
            for key, values in _printed_rows(shown).items():
                emit(key, values, "printed" if cells else "title_only", version.at,
                     release if number == 0 else f"{release}-printed-{version.at.date()}", evidence, entry.code)
        # A later release that prints this month ("2.1r") revises what it prints, from its time:
        # every row of a month that did not agree, or an area an agreeing release printed absent
        # and the aggregates that include it.
        revised: dict[tuple[tuple[str, str], datetime], tuple[Version, str, Row]] = {}
        for (geo, coicop, unit, _), prints in later.items():
            for version, code, (value, flags) in prints:
                if value is not None and (not agreed or geo in absent):
                    slot = revised.setdefault(((geo, coicop), version.at), (version, code, {}))
                    slot[2][_COLUMN[unit]] = (value, flags or None)
        for (key, at), (version, code, values) in sorted(revised.items(), key=lambda item: item[0][1]):
            if at > entry.published and any(_value(opened.get(key, {}), column) != cell[0]
                                             for column, cell in values.items()):
                # The revision changes what it reprints; the row's other printed cells stay.
                emit(key, {**opened.get(key, {}), **values}, "revised", at, f"{release}-revised-{at.date()}",
                     version.evidence, code)
        self._unproven(recorder, common, current, opened, shown_cells, printed)
        if not current and printed[0] is None:
            # Only the title is read and the dataset has no cell of this release (the flashes of
            # 2017-01..07): its components wait for the release's own table.
            recorder.gap(common["capture"].locator, f"components_not_in_dataset:{release}", period=month)

    def _unproven(self, recorder: RunRecorder, common: dict[str, Any], current: dict[tuple[str, str], Row],
                  opened: dict[tuple[str, str], Row], shown_cells: set[tuple[tuple[str, str], str]],
                  printed: list[Printed | None]) -> None:
        """Gaps for the dataset's cells no print proves: each printed cell the dataset contradicts,
        and the count of the month's other cells."""
        month, release, locator = common["month"], common["release"], common["capture"].locator
        units = _units(month)
        unproven = 0
        for (geo, coicop), row in sorted(current.items()):
            for column, (value, _) in row.items():
                if _value(opened.get((geo, coicop), {}), column) == value:
                    continue
                unproven += 1
                if ((geo, coicop), column) in shown_cells:
                    recorder.gap(locator, f"dataset_value_undated:{release}:{geo}:{coicop}:{units[column]}={value}",
                                 period=month)
        if unproven:
            reason = "no_table_read" if all(cells is None for cells in printed) else "dataset_cells_unproven"
            recorder.gap(locator, f"{reason}:{release}:{unproven} cells", period=month)


_COLUMN = {"RCH_A": "annual_rate", "RCH_M": "monthly_rate"}


def _agrees(shown: dict[tuple[str, str, str], tuple[float | None, str]], current: dict[tuple[str, str], Row]) -> bool:
    """Every printed cell equals the dataset's, a printed-absent one (":", "c") where it has none."""
    return all(_value(current.get((geo, coicop), {}), _COLUMN[unit]) == value
               for (geo, coicop, unit), (value, _) in shown.items())


def _printed_rows(shown: dict[tuple[str, str, str], tuple[float | None, str]]) -> dict[tuple[str, str], Row]:
    rows: dict[tuple[str, str], Row] = {}
    for (geo, coicop, unit), (value, flags) in shown.items():
        if coicop in AGGREGATES and value is not None:
            rows.setdefault((geo, coicop), {})[_COLUMN[unit]] = (value, flags or None)
    return rows


_EA19 = frozenset({"BE", "DE", "EE", "IE", "EL", "ES", "FR", "IT", "CY", "LV", "LT", "LU", "MT", "NL", "AT",
                   "PT", "SI", "SK", "FI"})
_EU27 = _EA19 | {"BG", "CZ", "DK", "HR", "HU", "PL", "RO", "SE"}
# The fixed compositions in the dataset, by their members.
_COMPOSITIONS = {"EA18": _EA19 - {"LT"}, "EA19": _EA19, "EA20": _EA19 | {"HR"},
                 "EA21": _EA19 | {"HR", "BG"}, "EU27_2020": _EU27, "EU28": _EU27 | {"UK"}}


def _euro_area(month: str) -> frozenset[str]:
    """The euro area's members in ``month``."""
    return _COMPOSITIONS["EA21" if month >= "2026-01" else "EA20" if month >= "2023-01" else "EA19"]


def _eu(month: str) -> frozenset[str]:
    """The EU's members in ``month``: the United Kingdom left on 2020-01-31."""
    return _COMPOSITIONS["EU28" if month < "2020-02" else "EU27_2020"]


def expected_countries(kind: str, month: str) -> set[str]:
    """The countries an areas table of ``month`` lists: a flash, the euro area's members; a final,
    the EU's members and Iceland, Norway and Switzerland."""
    if kind == "FLS":
        return set(_euro_area(month))
    # The finals list the United Kingdom through the Brexit transition: the 2020-11 final
    # (2-17122020-ap) still prints its row, the 2020-12 final no longer does.
    return set(_eu(month)) | ({"UK"} if month <= "2020-11" else set()) | {"IS", "NO", "CH"}


def aggregates_including(geo: str, month: str) -> set[str]:
    """The dataset's aggregates whose ``month`` includes the country ``geo``: the euro area and
    the EU in their composition of the month, the European Economic Area, and the fixed
    compositions that list it."""
    out = {code for code, members in _COMPOSITIONS.items() if geo in members}
    if geo in _euro_area(month):
        out.add("EA")
    if geo in _eu(month):
        out |= {"EU", "EEA"}
    if geo in ("IS", "NO", "LI"):
        out.add("EEA")
    return out


def _units(month: str) -> dict[str, str]:
    """Column -> the dataset unit it holds for ``month``."""
    return {"annual_rate": "RCH_A", "monthly_rate": "RCH_M", "index": index_unit(month)}


def _value(row: Row, column: str) -> float | None:
    return row[column][0] if column in row else None


def _values(row: Row) -> tuple[float | None, ...]:
    return tuple(_value(row, column) for column in COLUMNS)


def _dataset_rows(cube: JsonStat, month: str, release: str) -> dict[tuple[str, str], Row]:
    """{(geo, coicop): row} of one release in the answer; the all-items TOTAL read as CP00."""
    coicop_dimension = "coicop18" if "coicop18" in cube.dimensions else "coicop"
    position = {name: index for index, name in enumerate(cube.dimensions)}
    columns = {unit: column for column, unit in _units(month).items()}
    rows: dict[tuple[str, str], Row] = {}
    for key, cell in cube.cells.items():
        column = columns.get(key[position["unit"]])
        if (column is None or cell[0] is None or key[position["release"]] != release
                or key[position["time"]] != month):
            continue
        coicop = key[position[coicop_dimension]]
        rows.setdefault((key[position["geo"]], "CP00" if coicop == "TOTAL" else coicop), {})[column] = cell
    return rows


def _exact(reference: str) -> AvailabilityEvidence:
    return AvailabilityEvidence("exact", "source_declared_time", reference)


def _day(reference: str) -> AvailabilityEvidence:
    return AvailabilityEvidence("day", "source_declared_time", reference, source_local_zone=ZONE)


def _release_record(entry: FeedEntry, version: Version) -> Record:
    day = entry.published.date()
    kind = hicp_release(entry.title, day)
    return Record(
        record_id=f"{SOURCE_ID}:{entry.code}:{version.kind}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=f"release:{entry.code}", vintage_key=version.kind, native_order=None,
        available_at=version.at, availability=version.evidence, payload_kind="release",
        payload={"release_code": entry.code,
                 "release": kind[0] if kind else gdp_estimate(entry.title, day),
                 "release_day": day.isoformat(), "title": entry.title, "text": version.text,
                 "url": entry.link, "version": version.kind},
        provenance=version.capture.as_provenance(), license_tag=LICENSE_TAG,
    )


def _hicp_record(common: dict[str, Any], geo: str, coicop: str, values: Row, proof: str,
                 at: datetime, version: str, evidence: AvailabilityEvidence) -> Record:
    """One HICP row. ``proof`` says what shows its values: ``original`` (Eurostat's original of an
    overwritten month), ``printed`` (the release's own table), ``title_only``, ``month_agrees``
    (every cell the release prints equals the dataset), ``corrected`` (the dataset at a dated
    correction) or ``revised`` (a later release's print of this month)."""
    month, release = common["month"], common["release"]
    key = f"hicp:{coicop}:{geo}:{month}"
    flags = {column: cell[1] for column, cell in values.items() if cell[1]}
    return Record(
        record_id=f"{SOURCE_ID}:{key}:{version}", source_id=SOURCE_ID, archetype=ARCHETYPE,
        logical_key=key, vintage_key=version, native_order=None, available_at=at,
        availability=evidence, payload_kind="hicp",
        payload={"release_code": common["code"], "release": release,
                 "month": month, "coicop": coicop, "coicop_label": AGGREGATES[coicop], "geo": geo,
                 "geo_label": common["labels"].get(geo, geo),
                 **{column: _value(values, column) for column in COLUMNS},
                 "index_base": common["index_base"], "status": flags or None, "proof": proof,
                 "dataset": common["dataset"], "version": version},
        provenance=common["capture"].as_provenance(), license_tag=LICENSE_TAG,
    )
