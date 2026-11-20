"""Philadelphia Fed Real-Time Data Set (RTDSM): vintage matrices as Vintages (see README.md).

Each workbook is one variable's vintage matrix: a row per observation (``1947:01`` or
``1947:Q1``), a column per vintage (``PCPI25M12``; ``RUC25Q4`` for the quarterly RUC
vintages). One Record is one variable x observation as one vintage prints it, with the change
computed inside that vintage. Records are compacted by LOCF: an observation is a Record at the
first selected vintage that prints it and again only when a later vintage prints a different
value or change. Every vintage column is rebuilt from the Records (round trip) before the run
finishes. A selection:

    {"variables": ["PCPI"], "first_vintage": "2025-10", "last_vintage": "2025-12",
     "first_observation": "2024:01", "check_files": {"PCPI": "pcpi_first_second_third.xlsx"},
     "bls_pages": {"cpi": "wayback/20261101113853/cpi.htm"}}

``first_vintage``/``last_vintage`` bound the vintage months (a quarterly vintage's month is its
middle month); ``first_observation`` (optional) keeps only later observations; ``check_files``
(optional) names the first/second/third files of the diagonal check, which are never served;
``bls_pages`` (written by ``acquire.py``) names the Wayback copy of BLS's release archive page of
each program a selected BLS variable is gated by.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import CapturedArtifact
from worldreset.adapters.rtdsm.bls_releases import MONTHS, ReleaseArchive, read_archive
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.adapters.sas_workbook import read_sheet
from worldreset.adapters.wayback import read_copy
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "rtdsm"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "rtdsm-v2"          # raise it whenever a parsing or time rule changes
ZONE = "America/New_York"
LICENSE_TAG = "frb-philadelphia:public-data-with-attribution:attribution"
# The Philadelphia Fed's NIPA documentation dates a GDP vintage "in the middle of the month,
# before BEA releases its next report at the end of that month" (section III).
NIPA_DOC_URL = ("https://www.philadelphiafed.org/-/media/FRBP/Assets/Surveys-And-Data/"
                "real-time-data/data-files/documentation/gen_doc_NIPA.pdf")
BLS_PAGES = {"cpi": "https://www.bls.gov/bls/news-release/cpi.htm",
             "empsit": "https://www.bls.gov/bls/news-release/empsit.htm"}
BLS_RELEASE_TIME = time(8, 30)
# The GDP vintage months whose content was compared with BEA's GDP releases (2026-11-13): each
# vintage's newest quarter and the observations it changes, against the releases made by its 15th.
# The 15th rule holds for each, except the months in BEA_LATE. Outside this range a vintage held
# for a late release (a shutdown) would open early, so the Adapter refuses GDP months there.
GDP_CHECKED = ("2016-11", "2026-11")
# GDP vintage months the Philadelphia Fed held past the 15th for a late BEA release, each with
# that release's page, whose embargo line gives the time. The 2019 shutdown delayed BEA's 2018:Q4
# "initial" estimate to 2019-02-28 08:30 EST, and the February 2019 vintages already print it.
BEA_LATE = {"2019-02": ("https://www.bea.gov/news/2019/"
                        "initial-gross-domestic-product-4th-quarter-and-annual-2018")}
MISSING = "#N/A"
_EMBARGO = re.compile(r"EMBARGOED UNTIL RELEASE AT (\d{1,2}):(\d{2}) A\.M\. E[SD]T, "
                      rf"[A-Za-z]+, ({'|'.join(MONTHS)}) (\d{{1,2}}), (\d{{4}})")


@dataclass(frozen=True)
class Variable:
    code: str
    file: str
    label: str
    unit: str
    change: str | None          # what ``change`` holds, None when the variable has none
    yoy: bool                   # whether ``change_yoy`` (12-month % change) is computed
    bls: str | None             # BLS release program gating the vintage, None for BEA series


VARIABLES = {v.code: v for v in (
    Variable("PCPI", "pcpiMvMd.xlsx", "CPI-U, all items (consumer price index, headline inflation)",
             "index 1982-84=100, SA", "% change from previous month", True, "cpi"),
    Variable("PCPIX", "pcpixMvMd.xlsx", "Core CPI-U, all items less food and energy (core inflation)",
             "index 1982-84=100, SA", "% change from previous month", True, "cpi"),
    Variable("EMPLOY", "employMvMd.xlsx", "Nonfarm payroll employment (jobs)",
             "thousands, SA", "change from previous month, thousands", False, "empsit"),
    Variable("RUC", "rucQvMd.xlsx", "Unemployment rate, civilian",
             "percent, SA", None, False, "empsit"),
    # The base year is filled in from the Record's own vintage (``unit``).
    Variable("ROUTPUT", "routputMvQd.xlsx", "Real GDP (real output)",
             "billions of chained {base} dollars, SAAR",
             "% change from previous quarter, annual rate", False, None),
    Variable("NOUTPUT", "noutputMvQd.xlsx", "Nominal GDP (nominal output)",
             "billions of dollars, SAAR", "% change from previous quarter, annual rate",
             False, None),
)}
# Real GDP's chained-dollar base year, by the first vintage month that uses it. BEA re-bases at its
# comprehensive updates and every level of the vintage moves (about +5.5% at 18M8, +8% at 23M10,
# seen on the workbook). A Record names only its own vintage's base year: the months of later
# re-basings were not public when it opened.
CHAINED_BASE = (("2013-08", 2009), ("2018-08", 2012), ("2023-10", 2017))
# The diagonal check compares the change of each observation in the first vintage that prints
# it with the first-release column of the first/second/third file. The files leave these cells
# empty on purpose after the 2025 shutdown, so the check skips them.
DIAGONAL_MASKED = {"PCPI": {"2025:10", "2025:11"}, "EMPLOY": {"2025:09", "2025:10"},
                   "ROUTPUT": {"2025:Q3", "2025:Q4"}}
_LABEL = re.compile(r"([A-Z]+)(\d{2})([MQ])(\d{1,2})")
_OBS = re.compile(r"(\d{4}):(?:(\d{2})|Q([1-4]))")


def bea_file(url: str) -> str:
    """The Raw capture name of a BEA release page in ``BEA_LATE``."""
    return f"bea/{url.rsplit('/', 1)[1]}.html"


def unit(var: Variable, month: str) -> str:
    """The unit a vintage of ``var`` prints its values in. Real GDP's base year is the one in use
    in that vintage month (GDP_CHECKED keeps months before the table out)."""
    if var.code != "ROUTPUT":
        return var.unit
    return var.unit.format(base=max(entry for entry in CHAINED_BASE if entry[0] <= month)[1])


def vintage_month(label: str, code: str) -> str:
    """``PCPI25M12`` -> ``2025-12``; ``RUC25Q4`` -> ``2025-11`` (the middle month). Two-digit
    years from 60 are 19yy. An unknown label raises (fail closed)."""
    match = _LABEL.fullmatch(label)
    if not match or match.group(1) != code:
        raise ValueError(f"unrecognised vintage label {label!r}")
    yy, kind, n = int(match.group(2)), match.group(3), int(match.group(4))
    year = 1900 + yy if yy >= 60 else 2000 + yy
    month = n if kind == "M" else 3 * n - 1
    if not 1 <= month <= 12:
        raise ValueError(f"unrecognised vintage label {label!r}")
    return f"{year:04d}-{month:02d}"


def observation_start(obs: str) -> date:
    match = _OBS.fullmatch(obs)
    if not match:
        raise ValueError(f"unrecognised observation {obs!r}")
    month = int(match.group(2)) if match.group(2) else 3 * int(match.group(3)) - 2
    return date(int(match.group(1)), month, 1)


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def changes(var: Variable, obs: list[str], column: dict[str, float]
            ) -> dict[str, tuple[float | None, float | None]]:
    """(change, change_yoy) of every printed observation, inside one vintage only."""
    out: dict[str, tuple[float | None, float | None]] = {}
    quarterly = bool(obs) and "Q" in obs[0]
    for i, o in enumerate(obs):
        if o not in column:
            continue
        value = column[o]
        prev = column.get(obs[i - 1]) if i else None
        change = yoy = None
        if var.change and prev is not None:
            if var.code == "EMPLOY":
                change = value - prev
            elif quarterly:
                change = ((value / prev) ** 4 - 1) * 100
            else:
                change = (value / prev - 1) * 100
        if var.yoy and i >= 12 and column.get(obs[i - 12]) is not None:
            yoy = (value / column[obs[i - 12]] - 1) * 100
        out[o] = (_rounded(change), _rounded(yoy))
    return out


class RtdsmAdapter:
    """Read the selected variables' vintage matrices and emit LOCF-compacted Vintages."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)
        self.variables = [VARIABLES[code] for code in self.selection["variables"]]
        self.first = self.selection["first_vintage"]
        self.last = self.selection["last_vintage"]
        self.first_obs = self.selection.get("first_observation")
        if self.last < self.first:
            raise ValueError("last_vintage is before first_vintage")
        low, high = GDP_CHECKED
        if any(v.bls is None for v in self.variables) and not low <= self.first <= self.last <= high:
            raise ValueError(
                f"ROUTPUT/NOUTPUT vintage months {self.first}..{self.last} reach outside {low}..{high},"
                " the range compared with BEA's GDP release days. Before selecting them, check each "
                "vintage's newest quarter and changes against BEA's releases up to its 15th, add any "
                "vintage held for a later release to BEA_LATE, and widen GDP_CHECKED.")

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.last)
        extras: dict[str, Any] = {"vintages": {}, "diagonal_check": {}, "not_published": []}
        archives = {program: self._bls_archive(program, recorder)
                    for program in dict.fromkeys(v.bls for v in self.variables if v.bls)}
        for var in self.variables:
            archive = archives[var.bls] if var.bls else None
            if var.bls and archive is None:
                continue                    # its BLS page is missing: that Gap covers it
            # Only a missing capture is a Gap; a workbook that does not read as a vintage matrix
            # raises, so a run never ships part of a variable.
            try:
                capture = recorder.load(var.file)
            except FileNotFoundError:
                recorder.gap(var.file, "capture_unavailable")
                continue
            firsts = self._variable(var, read_sheet(capture.path), capture, archive, recorder,
                                    extras)
            check = self.selection.get("check_files", {}).get(var.code)
            if check:
                extras["diagonal_check"][var.code] = self._diagonal(var, check, firsts, recorder)
        return recorder.finish(extras=extras)

    def _bls_archive(self, program: str, recorder: RunRecorder) -> ReleaseArchive | None:
        """The release days on the selection's copy of ``program``'s archive page; None after
        a Gap when the copy (or its saved headers) was not captured."""
        filename = self.selection["bls_pages"][program]
        try:
            copy = recorder.load(filename)
            # read_copy loads the copy and its headers by name; hand it the copy just loaded.
            page = read_copy(lambda name: copy if name == filename else recorder.load(name),
                             filename)
        except FileNotFoundError:
            recorder.gap(filename, "capture_unavailable")
            return None
        return read_archive(page.decode("utf-8"), program, copy.url)

    # --- one variable ---------------------------------------------------------------------

    def _variable(self, var: Variable, rows: list[list[Any]], capture: CapturedArtifact,
                  archive: ReleaseArchive | None, recorder: RunRecorder,
                  extras: dict[str, Any]) -> dict[str, tuple[float, float | None]]:
        """Emit one variable's Records. Return, for the diagonal check, each observation that a
        selected vintage prints for the first time as its newest point: its value and the value
        of the observation before it in that vintage."""
        header = rows[0] if rows else []
        if not header or header[0] != "DATE":
            raise ValueError(f"{var.file}: header does not start with DATE")
        body = [row for row in rows[1:] if row and row[0] is not None]
        obs = [str(row[0]) for row in body]
        # By the expanded year, then column position; never by the label text.
        columns = sorted((vintage_month(str(label), var.code), position, str(label))
                         for position, label in enumerate(header[1:], start=1) if label is not None)
        if len({month for month, _, _ in columns}) != len(columns):
            raise ValueError(f"{var.file}: two vintages share a month")
        extras["vintages"][var.code] = [label for month, _, label in columns
                                        if self.first <= month <= self.last]
        keep = [o for o in obs if self.first_obs is None
                or observation_start(o) >= observation_start(self.first_obs)]
        explained = _explained(body, obs, columns) if archive is not None else None
        state: dict[str, tuple[Any, ...]] = {}
        firsts: dict[str, tuple[float, float | None]] = {}
        for i, (month, position, label) in enumerate(columns):
            if not self.first <= month <= self.last:
                continue
            column = _column(body, position, label)
            printed = [o for o in obs if o in column]
            if not printed:
                recorder.gap(capture.locator, "empty_vintage", vintage_range=(label, label))
                continue
            newest = printed[-1]
            if explained is not None and not explained[i]:
                recorder.gap(capture.locator, f"revision_without_new_month:{newest}",
                             vintage_range=(label, label))
                continue
            gate = self._gate(var, label, month, newest, archive, capture, recorder)
            if gate is None:
                continue
            available, evidence = gate
            span = set(obs[obs.index(printed[0]):obs.index(newest) + 1])
            computed = changes(var, obs, column)
            # The unit is part of what a vintage prints: a re-basing re-issues every value.
            printed_in = unit(var, month)
            target: dict[str, tuple[Any, ...]] = {}
            for o in keep:
                if o in column:
                    target[o] = ("value", column[o], *computed[o], printed_in)
                elif o in span:                     # interior #N/A: not published
                    target[o] = ("missing", None, None, None, printed_in)
            for o in state.keys() - target.keys():
                raise ValueError(f"{label}: {o} printed earlier but no longer in the vintage")
            for o in keep:
                if o not in target or state.get(o) == target[o]:
                    continue
                kind = target[o][0]
                record = self._record(var, o, label, month, target[o], state.get(o), available,
                                      _cited(evidence, archive, o, kind), capture)
                recorder.record(record)
                if kind == "missing":
                    extras["not_published"].append(record.record_id)
                state[o] = target[o]
            if state != target:          # round trip: the Records rebuild this vintage
                raise ValueError(f"{label}: round trip failed")
            # The diagonal check takes the newest point only where the matrix column before this
            # one (selected or not) does not print it: the first selected vintage's newest point
            # may be an older print.
            index = obs.index(newest)
            row, previous = body[index], columns[i - 1][1] if i else None
            seen = previous is not None and previous < len(row) and isinstance(row[previous], float)
            if newest in target and not seen:
                firsts[newest] = (column[newest], column.get(obs[index - 1]))
        return firsts

    def _gate(self, var: Variable, label: str, month: str, newest: str,
              archive: ReleaseArchive | None, capture: CapturedArtifact, recorder: RunRecorder
              ) -> tuple[datetime, AvailabilityEvidence] | None:
        """When a vintage opens and the evidence; None after a Gap."""
        if archive is not None:
            reference = newest.replace(":", "-")
            day = archive.first_release.get(reference)
            if day is None:
                recorder.gap(capture.locator, f"bls_release_unknown:{newest}",
                             vintage_range=(label, label))
                return None
            return at_local(day, BLS_RELEASE_TIME, ZONE), AvailabilityEvidence(
                "exact", "source_declared_time",
                f"{archive.url}#{reference};first_release={day};"
                f"rule=bls-first-release-08:30-America/New_York;vintage={label};"
                f"newest_observation={newest}")
        if month in BEA_LATE:
            return self._bea_release(BEA_LATE[month], label, recorder)
        year, number = (int(x) for x in month.split("-"))
        return end_of_day(date(year, number, 15), ZONE), AvailabilityEvidence(
            "day", "source_declared_time",
            f"{NIPA_DOC_URL}#vintage={label};rule=end-of-15th-of-vintage-month-America/New_York",
            source_local_zone=ZONE)

    def _bea_release(self, url: str, label: str, recorder: RunRecorder
                     ) -> tuple[datetime, AvailabilityEvidence] | None:
        """A GDP vintage held for a late BEA release opens at the embargo time its page states."""
        try:
            page = recorder.load(bea_file(url))
        except FileNotFoundError:
            recorder.gap(bea_file(url), "capture_unavailable", vintage_range=(label, label))
            return None
        embargo = _EMBARGO.search(page.path.read_text(encoding="utf-8"))
        if embargo is None:
            raise ValueError(f"{page.locator}: no embargo line")
        day = date(int(embargo[5]), MONTHS.index(embargo[3]) + 1, int(embargo[4]))
        return at_local(day, time(int(embargo[1]), int(embargo[2])), ZONE), AvailabilityEvidence(
            "exact", "source_declared_time",
            f"{page.url}#{embargo[0]};vintage={label};rule=vintage-held-for-bea-release")

    def _record(self, var: Variable, obs: str, label: str, month: str, cell: tuple[Any, ...],
                prior: tuple[Any, ...] | None, available: datetime,
                evidence: AvailabilityEvidence, capture: CapturedArtifact) -> Record:
        kind, value, change, yoy, printed_in = cell
        key = f"{var.code}:{obs}"
        # A later version whose value is unchanged only recomputes the change (the observation
        # before it was revised): no flag.
        flag = ("not_published" if kind == "missing"
                else "revision" if prior is not None and prior[1] != value else None)
        return Record(
            record_id=f"{SOURCE_ID}:{key}:{label}", source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=key, vintage_key=label, native_order=month,
            available_at=available, availability=evidence,
            payload_kind="observation",
            payload={"variable": var.code, "variable_label": var.label, "observation": obs,
                     "vintage": label, "vintage_month": month, "value": value,
                     "unit": printed_in,
                     "change": change, "change_label": var.change, "change_yoy": yoy,
                     "kind": kind, "flag": flag},
            provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
            observed_at=at_local(observation_start(obs), time(0, 0), ZONE),
        )

    # --- diagonal check -------------------------------------------------------------------

    def _diagonal(self, var: Variable, filename: str,
                  firsts: dict[str, tuple[float, float | None]], recorder: RunRecorder
                  ) -> dict[str, Any]:
        """Compare each observation's change in the first vintage that prints it as its newest
        point with the file's first-release column. Never served."""
        try:
            capture = recorder.load(filename)
        except FileNotFoundError:
            recorder.gap(filename, "check_file_unavailable")
            return {}
        rows = read_sheet(capture.path, "DATA")
        first = {str(r[0]): r[1] for r in rows if len(r) > 1 and isinstance(r[1], float)}
        masked = DIAGONAL_MASKED.get(var.code, set())
        checked = matched = excluded = 0
        mismatches = []
        for o, (value, prev) in firsts.items():
            if o in masked:
                excluded += 1
                continue
            if o not in first or prev is None:
                continue
            if var.code == "EMPLOY":
                ours, tol = value - prev, 1.0
            elif "Q" in o:
                ours, tol = ((value / prev) ** 4 - 1) * 100, 0.01
            else:
                ours, tol = ((value / prev) ** 12 - 1) * 100, 0.01
            checked += 1
            if abs(ours - first[o]) < tol:
                matched += 1
            else:
                mismatches.append(o)
        return {"checked": checked, "matched": matched, "excluded_masked": excluded,
                "mismatches": mismatches}


def _column(body: list[list[Any]], position: int, label: str) -> dict[str, float]:
    """The values one vintage prints, by observation; ``#N/A`` and empty cells are left out."""
    column: dict[str, float] = {}
    for row in body:
        cell = row[position] if position < len(row) else None
        if isinstance(cell, float):
            column[str(row[0])] = cell
        elif cell not in (None, MISSING):
            raise ValueError(f"{label} {row[0]}: unexpected cell {cell!r}")
    return column


def _explained(body: list[list[Any]], obs: list[str], columns: list[tuple[str, int, str]]
               ) -> list[bool]:
    """For each vintage of a BLS variable, whether the release of its newest month can be the
    first release of everything it prints.

    BLS publishes revisions with the release of a new month, so a vintage is explained when it
    equals the last explained vintage or prints a newer month than it: everything it adds or
    changes came with that newer month's release, and what it keeps came earlier. A vintage that
    changes values without a newer month holds a release the gate cannot date; it is not
    explained, and neither is any later vintage until one prints a newer month, however many
    vintages carry the change in between. The walk covers the whole matrix, so a selection that
    starts inside such a run is caught too. (PCPI25M11, which adds no month after October 2025
    CPI was not collected, equals PCPI25M10 and is explained.)
    """
    flags: list[bool] = []
    last: tuple[dict[str, float], date] | None = None
    for _, position, label in columns:
        column = _column(body, position, label)
        printed = [o for o in obs if o in column]
        if not printed:                         # an empty vintage explains nothing (its own Gap)
            flags.append(True)
            continue
        newest = observation_start(printed[-1])
        explained = last is None or column == last[0] or newest > last[1]
        if explained:
            last = (column, newest)
        flags.append(explained)
    return flags


def _cited(evidence: AvailabilityEvidence, archive: ReleaseArchive | None, obs: str,
           kind: str) -> AvailabilityEvidence:
    """A hole's Record also cites BLS's line saying the month was not published, when the
    archive page has one."""
    if archive is None or kind != "missing":
        return evidence
    line = archive.not_published.get(obs.replace(":", "-"))
    if line is None:
        return evidence
    return replace(evidence, reference=f"{evidence.reference};not_published={line}")
