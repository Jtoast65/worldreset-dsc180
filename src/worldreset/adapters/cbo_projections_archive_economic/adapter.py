"""CBO economic projections archive: Records from the first Wayback copy of each 51135 file and the
later copies that changed values (rules in _cbo/archive.py and README.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worldreset.adapters._cbo.archive import FileVersions
from worldreset.adapters._cbo.workbook import Row, economic_rows
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun

SOURCE_ID = "cbo-projections-archive-economic"
ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "cbo-projections-archive-economic-v1"      # raise it whenever a parsing or time rule changes


def payload(row: Row, entry: dict[str, Any]) -> dict[str, Any]:
    return {"frequency": row.table, "section": row.section, "variable": row.label,
            "unit": row.unit, "period": row.period, "value": row.value}


class CboProjectionsArchiveEconomicAdapter:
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
            FileVersions(recorder, SOURCE_ID, ARCHETYPE, economic_rows, payload).run(entry)
        return recorder.finish()
