"""Synthetic forecast captures: no network or contributor identities."""

from datetime import UTC, datetime
from pathlib import Path

from worldreset.adapters.capture import record_capture


def write_sample(raw_root: Path, family: str):
    header = (
        "reference_date,target,horizon,target_end_date,location,output_type,output_type_id,value\n"
        if family == "hub"
        else "forecast_date,target,target_end_date,location,type,quantile,value\n"
    )
    row = (
        "2023-10-07,wk inc flu hosp,1,2023-10-14,01,quantile,0.5,{}\n"
        if family == "hub"
        else "2023-01-02,1 wk ahead inc flu hosp,2023-01-07,01,quantile,0.5,{}\n"
    )
    versions = []
    for i, value in enumerate([10, 12]):
        body = (header + row.format(value)).encode()
        name = f"v{i}.csv"
        cap = record_capture(
            raw_root,
            name,
            f"https://example.org/{name}",
            body,
            captured_at=datetime(2026, 9, i + 1, tzinfo=UTC),
        )
        versions.append(
            {
                "filename": name,
                "model": "Example-model",
                "product": "hospitalizations",
                "repo": "synthetic",
                "path": "model-output/Example-model/a.csv",
                "commit": str(i + 1) * 40,
                "blob": str(i + 1) * 40,
                "order": i,
                "forecast_key": "2023-10-07" if family == "hub" else "2023-01-02",
                "sha256": cap.sha256,
                "license_tag": "flusight:unresolved",
                "availability": {"kind": "capture"},
            }
        )
    return {
        "start_day": "2017-01-01",
        "end_day": "2026-08-31",
        "versions": versions,
        "gaps": [{"locator": "absent.csv", "reason": "missing_file"}],
    }
