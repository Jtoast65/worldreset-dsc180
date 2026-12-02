"""Census Advance Monthly Retail Trade Survey (MARTS) reports (see README.md).

One Record per report x kind of business x reference month x adjustment, from Table 1 (sales in
millions of dollars) and Table 2 (percent changes, on the adjusted months it covers). Each later
report reprints a month, so each report is a version of it. A selection:

    {"first_report": "2016-12", "last_report": "2026-07",
     "reports": {"2020-04": {"pdf": "reports/adv2004.pdf", "twin": "reports/rs2004.xls",
                             "copy": "wayback/<served>/marts_current-20200515.pdf" | null,
                             "archive_listing": "wayback-listings/adv2004.json" | null}},
     "listing": "listing/historic_releases-<day>.html",
     "folder": "listing/marts-folder-<day>.html",
     "release_dates": "listing/MARTSreleasedates-<day>.xlsx"}
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.census_eits.report import (
    FLAGS,
    Pdf,
    Twin,
    disagreement,
    month_add,
    print_tokens,
    read_pdf,
    read_twin,
    release_days,
    same_numbers,
    value,
)
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.wayback import read_copy, read_listing
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "census-eits"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "census-eits-v1"      # raise it whenever a parsing or time rule changes
ZONE = "America/New_York"
LICENSE_TAG = "us-census:us-government-public-domain:cite-census-bureau"
UNIT = "millions of dollars"
# The schedule lists one release day per report, in order: the report of December 2016 came out
# on 2017-01-13, and each later report on the next day the schedule lists (two in April 2019 and
# April 2026, none in January 2019 and October 2025, after the shutdowns).
ANCHOR = ("2016-12", date(2017, 1, 13))
# Table 1's ten month columns: not adjusted, then adjusted; months back from the report month.
MONTH_COLUMNS = [(False, 0), (False, -1), (False, -2), (False, -12), (False, -13),
                 (True, 0), (True, -1), (True, -2), (True, -12), (True, -13)]


def months(first: str, last: str) -> list[str]:
    out, current = [], first
    while current <= last:
        out.append(current)
        current = month_add(current, 1)
    return out


def scheduled_days(days: set[date], reports: list[str]) -> dict[str, date]:
    """Each report's release day by the schedule (see ``ANCHOR``)."""
    month, day = ANCHOR
    ordered = sorted(d for d in days if d >= day)
    out = {}
    for report in reports:
        index = len(months(month, report)) - 1
        if report < month or index >= len(ordered):
            raise ValueError(f"no scheduled release day for {report}")
        out[report] = ordered[index]
    return out


class CensusEitsAdapter:
    """Read each report's PDF, twin and release-day copy; emit its Records or Gaps."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.reports = months(self.selection["first_report"], self.selection["last_report"])

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.reports[-1])
        try:
            recorder.load(self.selection["listing"])
            recorder.load(self.selection["folder"])
            schedule = recorder.load(self.selection["release_dates"])
            days = scheduled_days(release_days(schedule.path), self.reports)
        except (OSError, ValueError, KeyError) as error:
            # Without the schedule no release day can be checked: nothing is emitted.
            recorder.gap(self.selection.get("release_dates"),
                         f"release_dates_unavailable:{type(error).__name__}")
            return recorder.finish()
        recorder.window({report: end_of_day(days[report], ZONE) for report in self.reports})
        listed = self.selection.get("reports", {})
        for report in self.reports:
            files = listed.get(report)
            if files is None:
                recorder.gap(None, f"report_not_captured:{report}", period=report)
                continue
            self._report(recorder, report, days[report], files)
        return recorder.finish(extras={"reports": len(self.reports)})

    def _report(self, recorder: RunRecorder, report: str, day: date, files: dict[str, Any]) -> None:
        try:
            pdf_capture = recorder.load(files["pdf"])
            twin = read_twin(recorder.load(files["twin"]).path, report)
            archive = read_pdf(pdf_capture.path.read_bytes())
        except (OSError, ValueError, KeyError) as error:
            recorder.gap(files.get("pdf"), f"report_unreadable:{type(error).__name__}:{error}"[:200],
                         period=report)
            return
        problem = self._check(archive, report, day) or disagreement(twin, archive)
        if problem:
            recorder.gap(files["pdf"], f"report_not_confirmed:{problem}", period=report)
            return
        first, first_capture = archive, pdf_capture
        if files.get("copy"):
            try:
                copy_capture = recorder.load(files["copy"])
                copy = read_pdf(read_copy(recorder.load, files["copy"]))
            except (OSError, ValueError) as error:
                recorder.gap(files["copy"], f"release_day_copy_unreadable:{type(error).__name__}",
                             period=report)
                return
            if self._check(copy, report, day):
                recorder.gap(files["copy"], "release_day_copy_not_of_this_report", period=report)
                return
            if not same_numbers(copy, archive):
                # The archive's numbers were not the release day's: a version, from the archive
                # file's first capture; the copy is the first print when it reads in the twin's
                # layout, else the first print is a Gap.
                self._archive_version(recorder, report, day, twin, archive, pdf_capture, files)
                if print_tokens(twin, copy) is None:
                    recorder.gap(files["copy"], "first_print:release_day_copy_not_read_in_layout",
                                 period=report)
                    return
                first, first_capture = copy, copy_capture
        opens = at_local(day, first.release_time, ZONE)
        evidence = AvailabilityEvidence(
            "exact", "source_declared_time",
            f"{first_capture.url}#release={day.isoformat()}T{first.release_time:%H:%M};"
            f"schedule=MARTSreleasedates.xlsx;sha256={first_capture.sha256}")
        self._emit(recorder, report, self._records(report, day, twin, first, "first_print", opens,
                                                   evidence, first_capture), files["pdf"])

    @staticmethod
    def _emit(recorder: RunRecorder, report: str, records: list[Record] | str,
              locator: str) -> None:
        """Record a print's Records, all or none."""
        if isinstance(records, str):
            recorder.gap(locator, records, period=report)
            return
        for record in records:
            recorder.record(record)

    @staticmethod
    def _check(pdf: Pdf, report: str, day: date) -> str | None:
        """The PDF must name the report month, and print the schedule's release day."""
        if pdf.report != report:
            return f"title_month:{pdf.report}"
        if pdf.release_day != day:
            return f"release_day:{pdf.release_day.isoformat()}!=schedule:{day.isoformat()}"
        return None

    def _archive_version(self, recorder: RunRecorder, report: str, day: date, twin: Twin,
                         archive: Pdf, capture: CapturedArtifact, files: dict[str, Any]) -> None:
        """The archive PDF prints other numbers than its release-day copy: they are a version,
        open from the archive file's first Wayback capture."""
        try:
            rows = read_listing(recorder.load(files["archive_listing"]).path)
            first = next(row for row in rows if row.statuscode == "200")
        except (OSError, ValueError, KeyError, TypeError, StopIteration):
            recorder.gap(files["pdf"], "archive_version:no_first_capture", period=report)
            return
        opens = first.time
        evidence = AvailabilityEvidence(
            "exact", "exact_payload_capture",
            f"{files['archive_listing']}#first_capture={first.timestamp};digest={first.digest};"
            f"sha256={capture.sha256}")
        self._emit(recorder, report, self._records(report, day, twin, archive, "archive_revised",
                                                   opens, evidence, capture), files["pdf"])

    @staticmethod
    def _records(report: str, day: date, twin: Twin, pdf: Pdf, print_: str, opens: datetime,
                 evidence: AvailabilityEvidence, capture: CapturedArtifact) -> list[Record] | str:
        """The print's Records, or the reason (a Gap) when they cannot all be read."""
        read = print_tokens(twin, pdf)
        if read is None:
            return f"{print_}:not_read_in_layout"
        table1, table2 = read
        changes = {row.naics: tokens for row, tokens in zip(twin.table2, table2, strict=True)}
        if set(changes) - {row.naics for row in twin.table1}:
            return f"{print_}:table2_row_not_in_table1"
        out = []
        for row, tokens in zip(twin.table1, table1, strict=True):
            change = changes.get(row.naics)
            for column, (adjusted, back) in enumerate(MONTH_COLUMNS):
                token = tokens[2 + column]
                month = month_add(report, back)
                flag = twin.flags[column]
                payload: dict[str, Any] = {
                    "report": report, "release_day": day.isoformat(), "naics": row.naics,
                    "naics_code": row.code, "line": row.line, "reference_month": month,
                    "adjusted": adjusted,
                    "adjustment": "seasonally adjusted" if adjusted else "not adjusted",
                    "sales": value(token), "printed": token,
                    "mark": token if value(token) is None else None,
                    "estimate": FLAGS.get(flag or ""), "print": print_, "unit": UNIT,
                    "pct_change_prior_month": None, "pct_change_year_ago": None}
                if adjusted and change is not None and back in (0, -1):
                    at = 0 if back == 0 else 2
                    payload["pct_change_prior_month"] = value(change[at])
                    payload["pct_change_year_ago"] = value(change[at + 1])
                    if back == 0:
                        payload["pct_change_3_months_prior_period"] = value(change[4])
                        payload["pct_change_3_months_year_ago"] = value(change[5])
                if not adjusted and back == 0:
                    payload["months_to_date"] = twin.total_months
                    payload["sales_to_date"] = value(tokens[0])
                    payload["pct_change_to_date_year_ago"] = value(tokens[1])
                key = f"{row.naics}:{month}:{'sa' if adjusted else 'nsa'}"
                vintage = report if print_ == "first_print" else f"{report}:{print_}"
                out.append(Record(
                    record_id=f"{SOURCE_ID}:{key}:{vintage}", source_id=SOURCE_ID,
                    archetype=ARCHETYPE, logical_key=key, vintage_key=vintage, native_order=None,
                    available_at=opens, availability=evidence, payload_kind="retail_sales",
                    payload=payload, provenance=capture.as_provenance(), license_tag=LICENSE_TAG))
        return out
