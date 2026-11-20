"""CBO budget projections archive: Records from the Wayback copies of each 51118 file (rules in
_cbo/archive.py and README.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worldreset.adapters._cbo.archive import FileVersions
from worldreset.adapters._cbo.workbook import Row
from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun

SOURCE_ID = "cbo-projections-archive-budget"
ARCHETYPE = "numeric_releases"
# v2: workbooks read by their real layouts, the report day from its page, repost notes per
# sentence, late and re-uploaded copies opening later. Raise it whenever a parsing or time rule
# changes.
ADAPTER_VERSION = "cbo-projections-archive-budget-v2"
FAMILY = "51118"


def payload(row: Row) -> dict[str, Any]:
    return {"table": row.table, "table_title": row.table_title, "section": row.section,
            "line": row.label, "unit": row.unit,
            "fiscal_year": int(row.period) if row.period.isdigit() else None, "period": row.period}


class CboProjectionsArchiveBudgetAdapter:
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
