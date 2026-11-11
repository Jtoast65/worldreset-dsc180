"""Philadelphia Fed Real-Time Data Set (RTDSM): vintage matrices as Vintages (see README.md).

Each workbook is one variable's vintage matrix: a row per observation (``1947:01`` or
``1947:Q1``), a column per vintage (``PCPI25M12``; ``RUC25Q4`` for the quarterly RUC
vintages). One Record is one variable x observation as one vintage prints it, with the change
computed inside that vintage. Records are compacted by LOCF: an observation is a Record at the
first selected vintage that prints it and again only when a later vintage prints a different
value or change. Every vintage column is rebuilt from the Records (round trip) before the run
finishes. A selection:

    {"variables": ["PCPI"], "first_vintage": "2025-10", "last_vintage": "2025-12",
     "first_observation": "2024:01", "check_files": {"PCPI": "pcpi_first_second_third.xlsx"}}

``first_vintage``/``last_vintage`` bound the vintage months (a quarterly vintage's month is its
middle month); ``first_observation`` (optional) keeps only later observations; ``check_files``
(optional) names the first/second/third files of the diagonal check, which are never served.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path
from typing import Any

from worldreset.adapters.rtdsm import bls_releases
from worldreset.adapters.rtdsm.xlsx import read_sheet
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record
from worldreset.core.time_rules import at_local, end_of_day

SOURCE_ID = "rtdsm"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "rtdsm-v1"          # raise it whenever a parsing or time rule changes
ZONE = "America/New_York"
LICENSE_TAG = "frb-philadelphia:public-data-with-attribution:attribution"
DOC_URL = ("https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/"
           "real-time-data-set-for-macroeconomists")
BLS_PAGES = {"cpi": "https://www.bls.gov/bls/news-release/cpi.htm",
             "empsit": "https://www.bls.gov/bls/news-release/empsit.htm"}
BLS_RELEASE_TIME = time(8, 30)
MISSING = "#N/A"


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
    Variable("ROUTPUT", "routputMvQd.xlsx", "Real GDP (real output)",
             "billions of chained dollars, SAAR", "% change from previous quarter, annual rate",
             False, None),
    Variable("NOUTPUT", "noutputMvQd.xlsx", "Nominal GDP (nominal output)",
             "billions of dollars, SAAR", "% change from previous quarter, annual rate",
             False, None),
)}
# The diagonal check compares the change of each observation in the first vintage that prints
# it with the first-release column of the first/second/third file. The files leave these cells
# empty on purpose after the 2025 shutdown, so the check skips them.
DIAGONAL_MASKED = {"PCPI": {"2025:10", "2025:11"}, "EMPLOY": {"2025:09", "2025:10"},
                   "ROUTPUT": {"2025:Q3", "2025:Q4"}}
_LABEL = re.compile(r"([A-Z]+)(\d{2})([MQ])(\d{1,2})")
_OBS = re.compile(r"(\d{4}):(?:(\d{2})|Q([1-4]))")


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

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id, selection=self.selection,
                               raw_root=self.raw_root, discovery_cursor=self.last)
        extras: dict[str, Any] = {"vintages": {}, "diagonal_check": {}, "not_published": []}
        for var in self.variables:
            try:
                capture = recorder.load(var.file)
                rows = read_sheet(capture.path)
            except (OSError, ValueError, KeyError) as error:
                recorder.gap(var.file, f"capture_unavailable:{type(error).__name__}")
                continue
            try:
                emitted = self._variable(var, rows, capture, recorder, extras)
            except ValueError as error:
                recorder.gap(capture.locator, f"unreadable_matrix:{error}")
                continue
            check = self.selection.get("check_files", {}).get(var.code)
            if check:
                extras["diagonal_check"][var.code] = self._diagonal(var, check, emitted, recorder)
        return recorder.finish(extras=extras)

    # --- one variable ---------------------------------------------------------------------

    def _variable(self, var: Variable, rows: list[list[Any]], capture: Any,
                  recorder: RunRecorder, extras: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """Emit one variable's Records; return each observation's first-print payload."""
        header = rows[0] if rows else []
        if not header or header[0] != "DATE":
            raise ValueError("header does not start with DATE")
        obs = [str(r[0]) for r in rows[1:] if r and r[0] is not None]
        columns = []
        for position, label in enumerate(header[1:], start=1):
            if label is None:
                continue
            columns.append((vintage_month(str(label), var.code), position, str(label)))
        # By the expanded year, then column position; never by the label text.
        columns.sort()
        if len({month for month, _, _ in columns}) != len(columns):
            raise ValueError("two vintages share a month")
        selected = [c for c in columns if self.first <= c[0] <= self.last]
        extras["vintages"][var.code] = [label for _, _, label in selected]
        state: dict[str, tuple[Any, ...]] = {}
        first_print: dict[str, dict[str, Any]] = {}
        keep = [o for o in obs if self.first_obs is None or observation_start(o)
                >= observation_start(self.first_obs)]
        for month, position, label in selected:
            column: dict[str, float] = {}
            holes: list[str] = []
            for row in rows[1:]:
                if not row or row[0] is None:
                    continue
                cell = row[position] if position < len(row) else None
                if isinstance(cell, float):
                    column[str(row[0])] = cell
                elif cell not in (None, MISSING):
                    raise ValueError(f"{label} {row[0]}: unexpected cell {cell!r}")
            printed = [o for o in obs if o in column]
            if not printed:
                recorder.gap(capture.locator, "empty_vintage", vintage_range=(label, label))
                continue
            span = obs[obs.index(printed[0]):obs.index(printed[-1]) + 1]
            holes = [o for o in span if o not in column]       # interior #N/A: not published
            try:
                available, evidence = self._available(var, label, month, printed[-1])
            except KeyError:
                recorder.gap(capture.locator, f"bls_release_unknown:{printed[-1]}",
                             vintage_range=(label, label))
                continue
            computed = changes(var, obs, column)
            target: dict[str, tuple[Any, ...]] = {}
            for o in keep:
                if o in column:
                    target[o] = ("value", column[o], *computed[o])
                elif o in holes:
                    target[o] = ("missing", None, None, None)
            for o in state.keys() - target.keys():
                raise ValueError(f"{label}: {o} printed earlier but no longer in the vintage")
            for o in keep:
                if o not in target or state.get(o) == target[o]:
                    continue
                record = self._record(var, o, label, month, target[o], available, evidence,
                                      capture, revision=o in state)
                recorder.record(record)
                if target[o][0] == "missing":
                    extras["not_published"].append(record.record_id)
                first_print.setdefault(o, {**record.payload, "_column": dict(column)})
                state[o] = target[o]
            if state != target:          # round trip: the Records rebuild this vintage
                raise ValueError(f"{label}: round trip failed")
        return first_print

    def _available(self, var: Variable, label: str, month: str, newest: str
                   ) -> tuple[Any, AvailabilityEvidence]:
        if var.bls:
            ref = newest.replace(":", "-")
            table = bls_releases.CPI if var.bls == "cpi" else bls_releases.EMPSIT
            day = date.fromisoformat(table[ref])
            return at_local(day, BLS_RELEASE_TIME, ZONE), AvailabilityEvidence(
                "exact", "source_declared_time",
                f"{BLS_PAGES[var.bls]}#{ref};rule=bls-first-release-08:30-America/New_York;"
                f"vintage={label};newest_observation={newest}")
        year, mon = (int(x) for x in month.split("-"))
        return end_of_day(date(year, mon, 15), ZONE), AvailabilityEvidence(
            "day", "source_declared_time",
            f"{DOC_URL}#vintage={label};rule=end-of-15th-of-vintage-month-America/New_York",
            source_local_zone=ZONE)

    def _record(self, var: Variable, obs: str, label: str, month: str, cell: tuple[Any, ...],
                available: Any, evidence: AvailabilityEvidence, capture: Any, *,
                revision: bool) -> Record:
        kind, value, change, yoy = cell
        key = f"{var.code}:{obs}"
        flag = "not_published" if kind == "missing" else ("revision" if revision else None)
        return Record(
            record_id=f"{SOURCE_ID}:{key}:{label}", source_id=SOURCE_ID, archetype=ARCHETYPE,
            logical_key=key, vintage_key=label, native_order=month,
            available_at=available, availability=evidence,
            payload_kind="observation",
            payload={"variable": var.code, "variable_label": var.label, "observation": obs,
                     "vintage": label, "vintage_month": month, "value": value, "unit": var.unit,
                     "change": change, "change_label": var.change, "change_yoy": yoy,
                     "kind": kind, "flag": flag},
            provenance=capture.as_provenance(), license_tag=LICENSE_TAG,
            observed_at=at_local(observation_start(obs), time(0, 0), ZONE),
        )

    # --- diagonal check -------------------------------------------------------------------

    def _diagonal(self, var: Variable, filename: str, first_print: dict[str, dict[str, Any]],
                  recorder: RunRecorder) -> dict[str, Any]:
        """Compare each observation's change in the first vintage that prints it as its newest
        point with the file's first-release column. Never served."""
        try:
            capture = recorder.load(filename)
            rows = read_sheet(capture.path, "DATA")
        except (OSError, ValueError, KeyError, StopIteration) as error:
            recorder.gap(filename, f"check_file_unavailable:{type(error).__name__}")
            return {}
        first = {str(r[0]): r[1] for r in rows if len(r) > 1 and isinstance(r[1], float)}
        masked = DIAGONAL_MASKED.get(var.code, set())
        checked = matched = excluded = 0
        mismatches = []
        for o, payload in first_print.items():
            column = payload["_column"]
            if payload["kind"] != "value" or o != max(column, key=observation_start):
                continue
            if o in masked:
                excluded += 1
                continue
            if o not in first:
                continue
            ordered = sorted(column, key=observation_start)
            prev = column[ordered[ordered.index(o) - 1]]
            value = column[o]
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
