"""CBO budget projections archive: Records from the first Wayback copy of each 51118 file and the
later copies that changed values (rules in _cbo/archive.py and README.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worldreset.adapters._cbo.archive import FileVersions
from worldreset.adapters._cbo.workbook import Row, budget_rows
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun

SOURCE_ID = "cbo-projections-archive-budget"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "cbo-projections-archive-budget-v1"      # raise it whenever a parsing or time rule changes


def payload(row: Row, entry: dict[str, Any]) -> dict[str, Any]:
    year = int(row.period) if row.period.isdigit() else None
    return {"table": row.table, "table_title": row.table_title, "section": row.section,
            "line": row.label, "unit": row.unit, "fiscal_year": year, "period": row.period,
            "value": row.value}


class CboProjectionsArchiveBudgetAdapter:
    """Read the copies a selection names (_cbo/archive.py) and emit Records and Gaps."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        if self.selection.get("data_page"):
            try:
                recorder.load(self.selection["data_page"])
            except (FileNotFoundError, ValueError, KeyError):
                recorder.gap(self.selection["data_page"], "missing_data_page_copy")
        for entry in self.selection["files"]:
            FileVersions(recorder, SOURCE_ID, ARCHETYPE, budget_rows, payload).run(entry)
        return recorder.finish()
