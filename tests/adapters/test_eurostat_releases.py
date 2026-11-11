"""Eurostat euro-indicator releases and HICP first prints: Records, Available-at and gaps from
small synthetic Raw captures."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import record_capture
from worldreset.adapters.eurostat_releases.adapter import EurostatReleasesAdapter
from worldreset.core.models import Record

CAPTURED = datetime(2026, 11, 11, 0, 0, tzinfo=UTC)
FEED = "https://ec.europa.eu/eurostat/news/euro-indicators?p_p_resource_id=atom&pageNumber=1"
API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_fp?time=2025-12"
PDF_URL = ("https://ec.europa.eu/eurostat/documents/2995521/10662330/2-08122020-AP-EN.pdf/"
           "1795cf84?t=1608192223941")          # uploaded 2020-12-17T08:03:43.941Z


def _entry(code: str, title: str, published: str) -> str:
    return f"""  <entry>
    <title>{title}</title>
    <link rel="alternate" href="https://ec.europa.eu/eurostat/product?code={code}" />
    <id>https://ec.europa.eu/eurostat/product?code={code}</id>
    <published>{published}</published>
    <summary type="html">Summary of {code} ...</summary>
  </entry>
"""


FEED_BODY = ('<?xml version="1.0" encoding="UTF-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom">\n'
             + _entry("2-19012026-ap", "Annual inflation down to 1.9% in the euro area", "2026-01-19T10:00:00Z")
             + _entry("2-07012026-ap", "Euro area annual inflation down to 2.0%", "2026-01-07T10:00:00Z")
             + _entry("2-08122020-ap", "GDP up by 12.5% and employment up by 1.0% in the euro area",
                      "2020-12-08T10:00:00Z")
             + _entry("8-08122020-bp", "A general news release filed with the euro indicators",
                      "2020-12-08T10:00:00Z")
             + "</feed>\n")


def _hicp(values: dict[tuple[str, str, str], float]) -> bytes:
    """A JSON-stat response of prc_hicp_fp for 2025-12: geo EA, two aggregates, three units."""
    dims = [("freq", ["M"]), ("unit", ["I15", "RCH_M", "RCH_A"]), ("coicop", ["CP00", "NRG"]),
            ("release", ["FIN", "FLS"]), ("geo", ["EA"]), ("time", ["2025-12"])]
    sizes = [len(codes) for _, codes in dims]
    flat = {}
    for (release, coicop, unit), value in values.items():
        position = 0
        for (name, codes), size in zip(dims, sizes, strict=True):
            code = {"unit": unit, "coicop": coicop, "release": release}.get(name, codes[0])
            position = position * size + codes.index(code)
        flat[str(position)] = value
    labels = {"CP00": "All-items HICP", "NRG": "Energy", "EA": "Euro area"}
    return json.dumps({
        "id": [name for name, _ in dims], "size": sizes, "value": flat, "status": {},
        "dimension": {name: {"category": {"index": {c: i for i, c in enumerate(codes)},
                                          "label": {c: labels.get(c, c) for c in codes}}}
                      for name, codes in dims}}).encode()


# Real figures: the final release printed 1.9% for December 2025; the dataset holds 2.0, the
# value Eurostat updated on 2026-02-06.
HICP_2025_12 = {("FLS", "CP00", "RCH_A"): 2.0, ("FLS", "CP00", "RCH_M"): 0.2, ("FLS", "CP00", "I15"): 129.56,
                ("FIN", "CP00", "RCH_A"): 2.0, ("FIN", "CP00", "RCH_M"): 0.2, ("FIN", "CP00", "I15"): 129.56,
                ("FLS", "NRG", "RCH_A"): -1.9, ("FIN", "NRG", "RCH_A"): -1.9}


def _pdf(text: str) -> bytes:
    """A one-page PDF with a text layer."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
                b"/Resources << /Font << /F1 5 0 R >> >> >>"),
               b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    body, offsets = b"%PDF-1.4\n", []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    body += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return body


def write_sample(raw_root: Path, hicp: dict[tuple[str, str, str], float] = HICP_2025_12) -> dict[str, Any]:
    record_capture(raw_root, "feed/page-1.xml", FEED, FEED_BODY.encode(), captured_at=CAPTURED)
    record_capture(raw_root, "hicp/prc_hicp_fp-2025-12.json", API, _hicp(hicp), captured_at=CAPTURED)
    record_capture(raw_root, "pdf/2-08122020-AP-EN.pdf", PDF_URL,
                   _pdf("GDP up by 12.5% and employment up by 1.0% in the euro area"),
                   captured_at=CAPTURED)
    return {"feed_pages": ["feed/page-1.xml"], "start_day": "2020-12-01", "end_day": "2026-03-31",
            "hicp": [{"filename": "hicp/prc_hicp_fp-2025-12.json", "month": "2025-12"}],
            "pdfs": [{"code": "2-08122020-ap", "filename": "pdf/2-08122020-AP-EN.pdf"}]}


def _run(tmp_path: Path, **kwargs: Any):
    return EurostatReleasesAdapter(tmp_path, write_sample(tmp_path, **kwargs)).run(run_id="test")


def _visible(records: tuple[Record, ...], key: str, as_of: datetime) -> Record:
    """The latest version of ``key`` visible at ``as_of``, as search shows it."""
    versions = [r for r in records if r.logical_key == key and r.available_at <= as_of]
    return max(versions, key=lambda r: r.available_at)


def test_a_corrected_first_print_opens_as_a_later_version(tmp_path: Path) -> None:
    run = _run(tmp_path)
    key = "hicp:CP00:EA:2025-12"
    versions = sorted((r for r in run.records if r.logical_key == key), key=lambda r: r.available_at)
    # Flash 11:00 Luxembourg 2026-01-07, final 2026-01-19, correction end of 2026-02-06 Luxembourg.
    assert [(r.vintage_key, r.available_at) for r in versions] == [
        ("FLS", datetime(2026, 1, 7, 10, 0, tzinfo=UTC)),
        ("FIN", datetime(2026, 1, 19, 10, 0, tzinfo=UTC)),
        ("FIN-corrected-2026-02-06", datetime(2026, 2, 6, 22, 59, 59, 999999, tzinfo=UTC))]
    assert _visible(run.records, key, datetime(2026, 1, 25, tzinfo=UTC)).payload["annual_rate"] == 1.9
    assert _visible(run.records, key, datetime(2026, 2, 7, tzinfo=UTC)).payload["annual_rate"] == 2.0
    later = versions[-1].payload
    assert (later["release"], later["release_code"]) == ("FIN", "2-19012026-ap")
    assert versions[1].payload["notes"] == ["annual_rate_as_printed_in_title"]
    energy = next(r for r in run.records if r.record_id == "eurostat-releases:hicp:NRG:EA:2025-12:FIN")
    assert (energy.payload["coicop_label"], energy.payload["annual_rate"]) == ("Energy", -1.9)


def test_an_undated_mismatch_keeps_the_printed_value_and_records_a_gap(tmp_path: Path) -> None:
    values = dict(HICP_2025_12)
    values[("FLS", "CP00", "RCH_A")] = 2.1          # the flash title printed 2.0
    run = _run(tmp_path, hicp=values)
    flash = [r for r in run.records if r.logical_key == "hicp:CP00:EA:2025-12" and r.payload["release"] == "FLS"]
    assert [r.payload["annual_rate"] for r in flash] == [2.0]
    assert [g.reason for g in run.gaps] == ["dataset_value_undated:FLS:EA:CP00:annual_rate=2.1"]


def test_documents_and_a_pdf_reuploaded_after_publication(tmp_path: Path) -> None:
    run = _run(tmp_path)
    releases = {r.record_id: r for r in run.records if r.payload_kind == "release"}
    # The general news release filed in the same collection in 2020 is no euro-indicator release.
    assert "eurostat-releases:8-08122020-bp:feed" not in releases
    first = releases["eurostat-releases:2-08122020-ap:feed"]
    reupload = releases["eurostat-releases:2-08122020-ap:pdf-reupload"]
    assert first.available_at == datetime(2020, 12, 8, 10, 0, tzinfo=UTC)
    assert reupload.available_at == datetime(2020, 12, 17, 8, 3, 43, 941000, tzinfo=UTC)
    assert "12.5%" in reupload.payload["text"] and first.payload["release"] == "t+65"
    assert releases["eurostat-releases:2-19012026-ap:feed"].payload["release"] == "FIN"


def test_a_missing_feed_page_is_a_gap(tmp_path: Path) -> None:
    run = EurostatReleasesAdapter(tmp_path, {"feed_pages": ["feed/page-1.xml"], "start_day": "2026-01-01",
                                             "end_day": "2026-01-31"}).run(run_id="t")
    assert [(g.locator, g.reason) for g in run.gaps] == [("feed/page-1.xml", "feed_unavailable:FileNotFoundError")]
    assert not run.records


def sample_records(tmp_path: Path) -> list[Record]:
    """Releases and HICP rows from the synthetic sample."""
    return list(EurostatReleasesAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
