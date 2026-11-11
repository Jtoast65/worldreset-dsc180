"""ECB monetary policy decisions: each press release and its key interest rates (see README.md).

``acquire.py`` reads the ECB publications database (foedb) and writes the releases inside the
selected days into the selection, one entry per release as the listing gives it:

    {"start_day": "2024-09-01", "end_day": "2024-09-30",
     "listing": {"url": ".../publications.en/<version>/<hash>", "sha256": "..."},
     "releases": [{"id": 41140, "pub_timestamp": 1726143300, "type": 92,
                   "title": "Monetary policy decisions",
                   "path": "/press/pr/date/2024/html/ecb.mp240912~67cb23badb.en.html",
                   "filename": "pages/ecb.mp240912~67cb23badb.en.html"}]}

Which releases are Records is decided here, never in ``acquire.py``:

- a type-92 release titled "Monetary policy decisions" is a scheduled decision: a
  ``press_release`` Record and one ``key_rates`` row (MRO, MLF, DFR, the change in basis points
  as printed, the effective date), both open at 13:45 Europe/Berlin on the decision day up to
  2022-06-09 and at 14:15 from 2022-07-21;
- the four releases in ``DOCUMENT_ONLY`` are ``press_release`` Records only and open at their
  own ``pub_timestamp``;
- any other listed release (collateral, liquidity lines, strategy) is a raw-only row, no Record.

A page that is missing or unreadable is a Gap; a decision whose rate sentences do not give all
three rates keeps its document and its ``key_rates`` row is a Gap (fail closed).
"""

from __future__ import annotations

import html
import re
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "ecb-decisions"
ARCHETYPE = "text_documents"
ADAPTER_VERSION = "ecb-decisions-v2"   # raise it whenever a parsing or time rule changes
ZONE = "Europe/Berlin"
LICENSE_TAG = "ecb:free-use-cite-source:reproduce-accurately-cite-ecb-state-changes"
BASE_URL = "https://www.ecb.europa.eu"
DECISION_TYPE = 92
DECISION_TITLE = "monetary policy decisions"
# The release time of a scheduled decision: 13:45 CET up to the meeting of 2022-06-09, 14:15
# from the meeting of 2022-07-21 (ECB press release of 2022-06-27). No meeting fell between.
LAST_1345 = date(2022, 6, 9)
FIRST_1415 = date(2022, 7, 21)
EARLY, LATE = time(13, 45), time(14, 15)
# Releases that are documents only, keyed by the page name before "~": scheduled or not, and
# why. They open at their own pub_timestamp and restate no key rates.
DOCUMENT_ONLY = {
    "ecb.pr200318_1": (False, "PEPP, announced after the evening teleconference of 2020-03-18"),
    "ecb.pr200430": (True, "TLTRO III recalibration, a follow-up to the meeting of 2020-04-30"),
    "ecb.pr200430_1": (True, "PELTRO, a follow-up to the meeting of 2020-04-30"),
    "ecb.pr220615": (False, "statement after the ad hoc meeting of 2022-06-15 (filed as type 1)"),
}
_DAY_IN_NAME = re.compile(r"(?:mp|pr)(\d{2})(\d{2})(\d{2})")
RATES = (("mro", "main refinancing"), ("mlf", "marginal lending"), ("dfr", "deposit facility"))
RATE_LABELS = {"mro": "Main refinancing operations rate (MRO)",
               "mlf": "Marginal lending facility rate (MLF)",
               "dfr": "Deposit facility rate (DFR)"}
_PERCENT = re.compile(r"(-?\d+\.\d+) ?(?:%|per cent)")
# A sentence that sets or keeps a key rate ...
_RATE_VERB = re.compile(r"\b(?:will (?:be|remain)|remains? unchanged|unchanged at)\b")
# ... and the sentences that only mention one (spreads, tiers, TLTRO pricing, averages).
_NOT_A_RATE_SENTENCE = re.compile(r"spread|average|TLTRO|targeted|tier|below|above|corridor|minimum",
                                  re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.;])\s+(?=[A-Z(])")
_CHANGE = re.compile(r"\b(rais|increas|lower|decreas|reduc|cut)\w*\b[^.]{0,200}?\bby (\d+) basis points")
_EFFECTIVE = re.compile(r"effect from (\d{1,2} [A-Z][a-z]+ \d{4})")


def decision_day(page_name: str) -> date:
    """The meeting day from the page name: ``ecb.mp240912~...`` or ``pr170119...``."""
    found = _DAY_IN_NAME.search(page_name)
    if not found:
        raise ValueError(f"no decision day in {page_name}")
    year, month, day = (int(part) for part in found.groups())
    return date(2000 + year, month, day)


def decision_time(day: date) -> datetime:
    """When a scheduled decision's release opens."""
    if LAST_1345 < day < FIRST_1415:
        raise ValueError(f"no scheduled decision expected on {day}")
    return at_local(day, EARLY if day <= LAST_1345 else LATE, ZONE)


def page_text(markup: str) -> str:
    """The release's text: the page's <main>, tags and scripts removed, up to the contact block."""
    found = re.search(r"<main.*?</main>", markup, re.DOTALL)
    if not found:
        raise ValueError("page has no <main>")
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", found.group(0), flags=re.DOTALL)
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", body))).strip()
    text = text.split(" CONTACT European Central Bank")[0]
    if len(text) < 200:
        raise ValueError("page text too short")
    return text


def key_rates(text: str) -> dict[str, Any]:
    """The three key rates as printed, the change in basis points and the effective date.

    Rates come from the sentences that set or keep them, names matched to percentages in the
    order they appear, so a "respectively" sentence for two rates after one for the third
    (2019-09-12, 2024-09-12) reads like a single sentence for all three. A sentence naming
    rates and percentages in different numbers fails closed.
    """
    rates: dict[str, str] = {}
    effective = None
    for sentence in _SENTENCE.split(text):
        if not _RATE_VERB.search(sentence) or _NOT_A_RATE_SENTENCE.search(sentence):
            continue
        plain = re.sub(r"by \d+ basis points", "", sentence)
        percents = _PERCENT.findall(plain)
        names = sorted((match.start(), key) for key, words in RATES
                       for match in [re.search(words, plain)] if match)
        if not percents or not names:
            continue
        if len(names) != len(percents):
            raise ValueError(f"rate sentence not recognised: {sentence[:120]}")
        for (_, key), value in zip(names, percents, strict=True):
            rates.setdefault(key, value)
        found = _EFFECTIVE.search(sentence)
        effective = effective or (found.group(1) if found else None)
        if len(rates) == len(RATES):
            break
    if len(rates) != len(RATES):
        raise ValueError(f"rates not stated: found {sorted(rates)}")
    change = None
    for sentence in _SENTENCE.split(text):
        found = _CHANGE.search(sentence)
        # A decision ("decided to", "will be"), never guidance on a later meeting ("intends to").
        if (found and "spread" not in sentence and re.search(r"decided|will be", sentence)
                and not re.search(r"intend|expect|anticipat", sentence)):
            change = int(found.group(2)) * (1 if found.group(1) in ("rais", "increas") else -1)
            break
    if change is None:
        if not re.search(r"\bunchanged\b", text):
            raise ValueError("neither a change in basis points nor 'unchanged' is printed")
        change = 0
    if effective is None and change:
        found = _EFFECTIVE.search(text)
        effective = found.group(1) if found else None
    return {**rates, "change_bp": change,
            "effective_date": (datetime.strptime(effective + " +0000", "%d %B %Y %z").date().isoformat()
                               if effective else None)}


class EcbDecisionsAdapter:
    """One ``press_release`` per decision or document-only release, one ``key_rates`` row per
    scheduled decision."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.start = date.fromisoformat(self.selection["start_day"])
        self.end = date.fromisoformat(self.selection["end_day"])
        if self.end < self.start:
            raise ValueError("end_day is before start_day")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.end.isoformat())
        # A selection of whole days states a complete-coverage frontier; one naming only some
        # days (the sample's "days") states none.
        self.only = set(self.selection.get("days") or [])
        if not self.only:
            days = [self.start + timedelta(n) for n in range((self.end - self.start).days + 1)]
            recorder.window({day.isoformat(): end_of_day(day, ZONE) for day in days})
        for release in self.selection.get("releases", []):
            self._release(recorder, release)
        return recorder.finish()

    def _release(self, recorder: RunRecorder, release: dict[str, Any]) -> None:
        name = Path(release["path"]).name
        stem = name.split("~")[0].removesuffix(".en.html")
        try:
            day = decision_day(name)
        except ValueError:
            recorder.raw_only_row(release["path"], "no_decision_day_in_name")
            return
        if not self.start <= day <= self.end or (self.only and day.isoformat() not in self.only):
            return
        period = day.isoformat() if not self.only else None
        title = str(release.get("title") or "").strip()
        scheduled_decision = (release.get("type") == DECISION_TYPE
                              and title.lower() == DECISION_TITLE)
        if not scheduled_decision and stem not in DOCUMENT_ONLY:
            recorder.raw_only_row(release["path"], "not_a_decision_release", period=period)
            return
        try:
            capture = recorder.load(release["filename"])
            text = page_text(capture.path.read_bytes().decode("utf-8"))
        except (OSError, ValueError, KeyError, UnicodeDecodeError) as error:
            recorder.gap(release.get("filename"), f"page_unavailable:{type(error).__name__}",
                         period=period)
            return
        url = BASE_URL + release["path"]
        published = datetime.fromtimestamp(int(release["pub_timestamp"]), UTC)
        if scheduled_decision:
            scheduled, note = True, None
            opens = decision_time(day)
            rule = (f"rule=decision-day-{(EARLY if day <= LAST_1345 else LATE).strftime('%H:%M')}"
                    f"-{ZONE}")
            basis = "source_declared_time"
        else:
            scheduled, note = DOCUMENT_ONLY[stem]
            opens = published
            rule = f"rule=foedb-pub_timestamp={published.isoformat()}"
            basis = "direct_public_time"
        evidence = AvailabilityEvidence("exact", basis, f"{url}#{rule};sha256={capture.sha256}")
        common = {"source_id": SOURCE_ID, "archetype": ARCHETYPE, "native_order": None,
                  "available_at": opens, "availability": evidence,
                  "provenance": capture.as_provenance(), "license_tag": LICENSE_TAG}
        key = stem.removeprefix("ecb.")
        recorder.record(Record(
            record_id=f"{SOURCE_ID}:{key}", logical_key=key, vintage_key="published",
            payload_kind="press_release",
            payload={"decision_day": period, "scheduled": scheduled, "release": key,
                     "title": title, "rates_decision": scheduled_decision, "note": note,
                     "text": text}, **common))
        if not scheduled_decision:
            return
        try:
            rates = key_rates(text)
        except ValueError as error:
            recorder.gap(release["filename"], f"key_rates_not_recognised:{error}", period=period)
            return
        recorder.record(Record(
            record_id=f"{SOURCE_ID}:{key}:key_rates", logical_key=f"{key}:key_rates",
            vintage_key="published", payload_kind="key_rates",
            payload={"decision_day": period, "scheduled": True, "release": key, **rates,
                     "unit": "% per annum; change in basis points",
                     "label": "ECB key interest rates as announced: MRO = main refinancing "
                              "operations, MLF = marginal lending facility, DFR = deposit facility"},
            **common))
