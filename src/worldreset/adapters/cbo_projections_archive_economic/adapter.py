"""CBO economic projections archive: Records from the Wayback copies of each 51135 file (rules in
_cbo/archive.py and README.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worldreset.adapters._cbo.archive import FileVersions
from worldreset.adapters._cbo.workbook import DATA_SHEETS, Row
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun

SOURCE_ID = "cbo-projections-archive-economic"
ARCHETYPE = "numeric_releases"
# v2: workbooks read by their real layouts (growth and %-of-GDP rows, report tables), the report
# day from its page, repost notes per sentence, late and re-uploaded copies opening later. Raise
# it whenever a parsing or time rule changes.
ADAPTER_VERSION = "cbo-projections-archive-economic-v3"
FAMILY = "51135"


def payload(row: Row) -> dict[str, Any]:
    return {"table": row.table, "table_title": row.table_title, "frequency": frequency(row),
            "section": row.section, "variable": row.label, "unit": row.unit, "period": row.period}


def frequency(row: Row) -> str:
    """A data sheet's own frequency; in a report table, quarterly for a quarter, else the years
    its title names (fiscal in "by Fiscal Year", calendar otherwise)."""
    if "Q" in row.period:
        return "quarterly"
    if row.table in DATA_SHEETS:
        return row.table
    return "fiscal year" if "fiscal year" in row.table_title.lower() else "calendar year"


class CboProjectionsArchiveEconomicAdapter:
    """Read the files a selection names (_cbo/archive.py) and emit Records and Gaps."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        for entry in self.selection["files"]:
            FileVersions(recorder, SOURCE_ID, ARCHETYPE, FAMILY, payload).run(entry, self.selection["reports"])
        return recorder.finish()
