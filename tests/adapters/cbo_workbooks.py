"""Synthetic CBO workbooks and Wayback copies for the two CBO projections archive Sources' tests."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from pathlib import Path

import openpyxl

from worldreset.adapters._cbo.wayback import copy_url, headers_file
from worldreset.adapters.capture import record_capture

UPDATE_2019 = "An Update to the Budget and Economic Outlook: 2019 to 2029"
OUTLOOK_2017 = "The Budget and Economic Outlook: 2017 to 2027"


def budget_book(*, report: str = UPDATE_2019, note: str | None = None, deficit_2020: float = -892.0,
                debt_label: str = "Debt Held by the Public", extra_line: bool = False) -> bytes:
    book = openpyxl.Workbook()
    contents = book.active
    contents.title = "Contents"
    contents.append([f"Supplemental data for {report}"])
    contents.append(["Table 1-1. CBO's Baseline Budget Projections, by Category"])
    if note:
        contents.append([note])
    sheet = book.create_sheet("Table 1-1")
    sheet.append(["Table 1-1."])
    sheet.append(["Table 1-1. CBO's Baseline Budget Projections, by Category"])
    sheet.append(["In billions of dollars"])
    sheet.append([None, "Actual, 2018", 2019, 2020, 2021, 2022, "Total, 2020-2024"])
    sheet.append(["Revenues"])
    sheet.append(["  Individual income taxes", 1684.0, 1715.0, 1813.0, 1882.0, 1975.0, 9876.0])
    sheet.append(["Deficit (-) or Surplus", -779.0, -960.0, deficit_2020, -1053.0, -1093.0, -5300.0])
    sheet.append([debt_label, 15750.0, 16762.0, 17839.0, 18978.0, 20171.0, None])
    if extra_line:
        sheet.append(["Memorandum: Gross domestic product", 20500.0, 21300.0, 22100.0, 22900.0, 23800.0, None])
    sheet.append(["As a percentage of gross domestic product"])
    sheet.append(["Deficit (-) or Surplus", -3.8, -4.5, -4.0, -4.6, -4.6, None])
    sheet.append(["Source: Congressional Budget Office."])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def economic_book(*, report: str = OUTLOOK_2017) -> bytes:
    book = openpyxl.Workbook()
    contents = book.active
    contents.title = "Contents"
    contents.append([f"Economic projections for {report}"])
    quarterly = book.create_sheet("1. Quarterly")
    quarterly.append(["Table 1. CBO's Economic Projections, by Calendar Quarter"])
    quarterly.append([None, None, "Units", 2017, None, None, None, 2018])
    quarterly.append([None, None, None, "Q1", "Q2", "Q3", "Q4", "Q1"])
    quarterly.append(["Output"])
    quarterly.append([None, "Real GDP", "Percentage change, annual rate", 2.2, 2.4, 2.1, 2.0, 1.9])
    quarterly.append(["Labor"])
    quarterly.append([None, "Unemployment Rate, Civilian, 16 Years or Older", "Percent", 4.7, 4.6, 4.5, 4.4, 4.4])
    annual = book.create_sheet("2. Calendar Year")
    annual.append(["Table 2. CBO's Economic Projections, by Calendar Year"])
    annual.append([None, None, "Units", 2016, 2017, 2018, 2019, 2020])
    annual.append(["Prices"])
    annual.append([None, "Consumer Price Index, All Urban Consumers (CPI-U)", "Percentage change", 1.3, 2.4, 2.4, 2.4, 2.4])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def save_copy(raw_root: Path, url: str, stamp: str, name: str, data: bytes,
              last_modified: str = "Wed, 21 Aug 2019 14:00:00 GMT") -> str:
    """A Wayback copy as ``acquire`` saves it: body and response headers, both Raw captures."""
    filename = f"wayback/{stamp}/{name}"
    at = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    record_capture(raw_root, filename, copy_url(stamp, url), data, captured_at=at,
                   content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    headers = {"x-archive-orig-last-modified": last_modified}
    record_capture(raw_root, headers_file(filename), copy_url(stamp, url), json.dumps(headers).encode(),
                   captured_at=at, content_type="application/json")
    return filename
