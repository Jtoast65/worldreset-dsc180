"""Offline NNDSS schema, release evidence and visibility regressions."""

import io
import json
import re
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, NumberObject, StreamObject

from worldreset.adapters.cdc_nndss_weekly.acquire import acquire
from worldreset.adapters.cdc_nndss_weekly.adapter import CdcNndssWeeklyAdapter
from worldreset.adapters.cdc_nndss_weekly.evidence import stacks_day, stacks_listing
from worldreset.adapters.cdc_nndss_weekly.io import Fetcher
from worldreset.adapters.cdc_nndss_weekly.parser import (
    ParseError,
    area,
    crosswalk,
    disease,
    parse_row,
    week_end,
)
from worldreset.adapters.cdc_nndss_weekly.selection import LONG


def metadata(dataset="abcd-1234", year=2018):
    fields = {
        "mmwr_year": "MMWR Year",
        "mmwr_week": "MMWR Week",
        "reporting_area": "Reporting Area",
        "cases": "Malaria, Current week",
        "cases_flag": "Malaria, Current week, flag",
        "maximum": "Malaria, Previous 52 weeks Max†",
        "total": f"Malaria, Cum {year}†",
        "previous": f"Malaria, Cum {year - 1}†",
    }
    if dataset == LONG:
        fields = {
            "year": "Current MMWR Year",
            "week": "MMWR WEEK",
            "states": "Reporting Area",
            "label": "Label",
            "m1": "Current week",
            "m2": "Previous 52 week Max",
            "m3": "Cumulative YTD Current MMWR Year",
            "m4": "Cumulative YTD Previous MMWR Year",
            **{f"m{i}_flag": f"Flag {i}" for i in range(1, 5)},
        }
    return {
        "id": dataset,
        "name": "NNDSS - Table 1. Malaria",
        "description": "Cases are presented as published each week.",
        "owner": {"displayName": "do-not-retain"},
        "columns": [{"fieldName": k, "name": v} for k, v in fields.items()],
    }


def data_row(year, week, count="2", dataset=LONG):
    if dataset == LONG:
        return {
            "year": str(year),
            "week": str(week),
            "states": "US RESIDENTS",
            "label": "Malaria",
            "m1": count,
            "m2": "10",
            "m3": "20",
            "m4": "15",
            "m2_flag": "-",
        }
    return {
        "mmwr_year": str(year),
        "mmwr_week": str(week),
        "reporting_area": "US RESIDENTS",
        "cases": count,
        "maximum": "10",
        "total": "20",
        "previous": "15",
    }


def pdf_bytes(text, created="D:20250109212115Z"):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    chunks = ["BT /F1 10 Tf 12 TL 40 750 Td"]
    for line in text.splitlines():
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        chunks.append(f"({escaped}) Tj T*")
    chunks.append("ET")
    stream = StreamObject()
    stream._data = "\n".join(chunks).encode()
    stream[NameObject("/Length")] = NumberObject(len(stream._data))
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.add_metadata({"/CreationDate": created})
    result = io.BytesIO()
    writer.write(result)
    return result.getvalue()


def release(year, week, day, identifier, **extras):
    return {"year": year, "week": week, "day": day, "id": str(identifier), **extras}


def report_title(p):
    return f"Malaria: (Week {p['week']:02d}) Weekly cases of notifiable diseases, week ending {week_end(p['year'], p['week']).strftime('%B %d, %Y')}"


def run_fake(root, selection, rows, proofs, metas=None, overrides=None):
    calls = []
    metas = metas or {
        id: metadata(id, int(next(iter(items))["mmwr_year"]) if id != LONG else 2025)
        for id, items in rows.items()
    }

    def respond(request):
        url = str(request.url)
        calls.append(url)
        if overrides:
            response = overrides(request)
            if response is not None:
                return response
        path = request.url.path
        if "/api/catalog/" in path:
            entries = [
                {
                    "resource": {"id": id, "name": m["name"]},
                    "classification": {"domain_tags": ["2018"]},
                }
                for id, m in metas.items()
                if id != LONG
            ]
            return httpx.Response(200, json={"results": entries, "resultSetSize": len(entries)})
        if "/api/views/" in path:
            return httpx.Response(200, json=metas[path.split("/")[-1].removesuffix(".json")])
        if "/resource/" in path:
            dataset = path.split("/")[-1].removesuffix(".json")
            q = request.url.params
            year = int(re.search(r"(?:mmwr_)?year='(\d+)'", q["$where"])[1])
            weeks = [
                int(w)
                for w in re.search(r"(?:mmwr_)?week in \(([^)]+)\)", q["$where"])[1]
                .replace("'", "")
                .split(",")
            ]
            items = [
                r
                for r in rows.get(dataset, [])
                if int(r.get("year", r.get("mmwr_year"))) == year
                and int(r.get("week", r.get("mmwr_week"))) in weeks
            ]
            start = int(q["$offset"])
            limit = int(q["$limit"])
            return httpx.Response(200, json=items[start : start + limit])
        if path == "/cbrowse":
            q = request.url.params
            y, w = int(q["volume[]"]), int(q["issue[]"])
            links = "".join(
                f'<a href="/view/cdc/{p["id"]}">{report_title(p)}</a>'
                for p in proofs
                if (p["year"], p["week"]) == (y, w)
            )
            return httpx.Response(
                200, text='<span class="showing-results-span">results</span>' + links
            )
        if "/mmwr/" in path:
            w = int(re.search(r"mm66(\d+)md", path)[1])
            p = next(p for p in proofs if p["year"] == 2017 and p["week"] == w)
            return httpx.Response(
                200,
                text=f'<meta property="article:published_time" content="{p["day"]}T12:00:00-05:00">{report_title(p)}',
            )
        identifier = path.split("/")[3]
        p = next(p for p in proofs if p["id"] == identifier)
        page_url = f"https://stacks.cdc.gov/view/cdc/{identifier}"
        if path.endswith(".pdf"):
            text = (
                report_title(p)
                + "\nReporting Area\nMalaria\nCurrent week Previous 52 weeks Max\nU.S. Residents 2 10 20 15"
            )
            return httpx.Response(
                200, content=pdf_bytes(text, p.get("created", "D:20250109212115Z"))
            )
        values = {
            "citation_title": report_title(p),
            "citation_publication_date": p["day"],
            "citation_fulltext_html_url": page_url,
            "citation_pdf_url": f"{page_url}/cdc_{identifier}_DS1.pdf",
        }
        return httpx.Response(
            200, text="".join(f'<meta name="{k}" content="{v}">' for k, v in values.items())
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        acquire(root, selection, client=client, sleep=lambda _: None)
    return CdcNndssWeeklyAdapter(root, selection).run(run_id="test"), calls


def write_sample(raw_root):
    selection = {
        "start": "2017-01-01",
        "end": "2025-01-31",
        "tables": [
            {"id": "abcd-2017", "year": 2017, "weeks": [9, 10]},
            {"id": "abcd-2018", "year": 2018, "weeks": [1]},
            {"id": LONG, "year": 2025, "weeks": [1]},
        ],
        "releases": [
            "https://stacks.cdc.gov/view/cdc/910018",
            "https://stacks.cdc.gov/view/cdc/910025",
        ],
    }
    rows = {
        "abcd-2017": [data_row(2017, w, dataset="abcd-2017") for w in [9, 10]],
        "abcd-2018": [data_row(2018, 1, dataset="abcd-2018")],
        LONG: [data_row(2025, 1)],
    }
    proofs = [
        release(2017, 9, "2017-03-10", 910017),
        release(2017, 10, "2017-03-16", 910117),
        release(2018, 1, "2018-01-12", 910018),
        release(2025, 1, "2025-01-04", 910025),
    ]
    run_fake(raw_root, selection, rows, proofs)
    return selection


def sample_records(tmp_path):
    return list(
        CdcNndssWeeklyAdapter(tmp_path, write_sample(tmp_path)).run(run_id="sample").records
    )


def test_exact_times_all_routes_and_dst(tmp_path):
    records = sample_records(tmp_path)
    assert sorted(r.available_at.isoformat() for r in records) == [
        "2017-03-11T04:59:59.999999+00:00",
        "2017-03-17T03:59:59.999999+00:00",
        "2018-01-13T04:59:59.999999+00:00",
        "2025-01-11T04:59:59.999999+00:00",
    ]
    assert {r.availability.precision for r in records} == {"day"}
    assert {r.availability.basis for r in records} == {"source_declared_time"}


@pytest.mark.parametrize("year", [2017, 2018, 2019, 2020, 2021])
def test_each_wide_year_crosswalk(year):
    m = crosswalk(metadata(year=year), year)
    payload, reason = next(parse_row(data_row(year, 1, dataset="abcd-1234"), m, "abcd-1234"))
    assert reason is None
    assert [
        payload[k] for k in ["current_week", "cumulative_ytd", "prior_year_ytd", "maximum_52_weeks"]
    ] == [2, 20, 15, 10]
    assert payload["provisional"] is True


def test_national_table_does_not_mislabel_annual_total_as_prior_ytd():
    m = metadata(year=2017)
    m["columns"] = [
        {"fieldName": k, "name": v}
        for k, v in {
            "mmwr_year": "MMWR year",
            "mmwr_week": "MMWR week",
            "disease": "Disease",
            "current_week": "Current week",
            "cum_2017": "Cum 2017",
            "prior": "Total cases reported 2016",
        }.items()
    ]
    result = next(
        parse_row(
            {
                "mmwr_year": "2017",
                "mmwr_week": "1",
                "disease": "Measles***",
                "current_week": "2",
                "cum_2017": "2",
                "prior": "99",
            },
            crosswalk(m, 2017),
            "abcd-1234",
        )
    )[0]
    assert result["disease"] == "measles" and result["area"] == "UNITED STATES"
    assert result["prior_year_ytd"] is None and result["flags"]["prior_year_ytd"] == "not_in_schema"


@pytest.mark.parametrize("flag", ["U", "N", "NN", "NP", "NC", "NA", "-"])
def test_flags_remain_missing_not_zero(flag):
    r = data_row(2025, 1)
    r.pop("m1")
    r["m1_flag"] = flag
    payload, reason = next(parse_row(r, crosswalk(metadata(LONG), 2025), LONG))
    assert reason is None and payload["current_week"] is None
    assert payload["flags"]["current_week"] == flag


def test_label_crosswalk_preserves_subtypes():
    assert disease("Measles§, Idigenousis") == disease("Measles, Indigenous")
    assert disease("Measles") != disease("Measles, Imported")
    assert area("US RESIDENTS") == area("U.S. Residents")
    assert area("UNITED STATES") != area("US RESIDENTS")


def test_mmwr_weeks_are_not_iso():
    assert week_end(2020, 53).isoformat() == "2021-01-02"
    assert week_end(2025, 1).isoformat() == "2025-01-04"
    with pytest.raises(ParseError):
        week_end(2021, 53)


def test_full_shaped_acquisition_to_records_resume_and_late_order(tmp_path):
    selection = {"start": "2025-01-01", "end": "2025-03-31"}
    rows = {LONG: [data_row(2025, 1), data_row(2025, 2, "3")]}
    proofs = [
        release(2025, 1, "2025-01-04", 910001, created="D:20250224090000Z"),
        release(2025, 2, "2025-01-11", 910002, created="D:20250116212115Z"),
    ]
    run, calls = run_fake(tmp_path, selection, rows, proofs)
    assert len(run.records) == 2
    dates = {r.payload["mmwr_week"]: r.available_at.isoformat() for r in run.records}
    assert dates == {1: "2025-02-26T04:59:59.999999+00:00", 2: "2025-01-18T04:59:59.999999+00:00"}
    assert run.complete_coverage_frontier is None
    assert all(g.time_range for g in run.gaps)
    again, calls = run_fake(tmp_path, selection, rows, proofs)
    assert calls == [] and again.records == run.records


def test_full_historical_catalog_route(tmp_path):
    selection = {"start": "2018-01-01", "end": "2018-01-31"}
    rows = {"abcd-1234": [data_row(2018, 1, dataset="abcd-1234")]}
    run, calls = run_fake(tmp_path, selection, rows, [release(2018, 1, "2018-01-12", 910018)])
    assert len(run.records) == 1
    assert any("/api/catalog/" in url for url in calls)
    assert "do-not-retain" not in "".join(p.read_text() for p in tmp_path.rglob("*.json"))


def test_bad_row_does_not_drop_other_rows_and_duplicate_collapses(tmp_path):
    selection = {"start": "2025-01-01", "end": "2025-01-31"}
    a = data_row(2025, 1)
    b = {**a, "states": "CALIFORNIA", "m1": "#VALUE!"}
    run, _ = run_fake(
        tmp_path, selection, {LONG: [a, a, b]}, [release(2025, 1, "2025-01-04", 910025)]
    )
    assert len(run.records) == 1
    assert "invalid_count" in {g.reason for g in run.gaps}
    assert run.manifest.counts.duplicate_copies == 1


def test_missing_publication_evidence_is_gap(tmp_path):
    selection = {"start": "2025-01-01", "end": "2025-01-31"}
    run, _ = run_fake(tmp_path, selection, {LONG: [data_row(2025, 1)]}, [])
    assert not run.records
    assert "publication_evidence_unrecovered" in {g.reason for g in run.gaps}


def test_tampered_data_not_parsed(tmp_path, monkeypatch):
    import worldreset.adapters.cdc_nndss_weekly.adapter as module

    selection = write_sample(tmp_path)
    for sidecar in tmp_path.rglob("*.capture.json"):
        info = json.loads(sidecar.read_text())
        if "/resource/" in info["url"] and "#response" not in info["url"]:
            body = Path(str(sidecar).removesuffix(".capture.json"))
            body.write_bytes(body.read_bytes() + b" ")
    monkeypatch.setattr(module, "parse_row", lambda *a: pytest.fail("unverified bytes parsed"))
    run = CdcNndssWeeklyAdapter(tmp_path, selection).run(run_id="tampered")
    assert not run.records
    assert "invalid_or_missing_data" in {g.reason for g in run.gaps}


def test_visibility_microsecond_before_each_route(tmp_path):
    from worldreset import publication
    from worldreset.storage.record_store import RecordStore

    root = tmp_path / "raw"
    run = CdcNndssWeeklyAdapter(root, write_sample(root)).run(run_id="visible")
    store = RecordStore(tmp_path / "store")
    publication.publish(store, [publication.Change(run, "fresh")])
    for r in run.records:
        assert (
            store.get(record_id=r.record_id, as_of=r.available_at - timedelta(microseconds=1))
            is None
        )
        assert store.get(record_id=r.record_id, as_of=r.available_at) == r


def test_pacing_and_transient_retry(tmp_path):
    statuses = iter([429, 503, 200])
    waits = []
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(next(statuses), content=b"ok"))
    ) as client:
        f = Fetcher(tmp_path, client, waits.append)
        f.fetch("https://data.cdc.gov/test")
        f.fetch("https://data.cdc.gov/test")
    assert waits == [2, 1, 4, 1, 1]


def test_stacks_pagination_link_and_wrong_host():
    body = b'<span class="showing-results-span">1 - 100 / 101</span><a id="nextPage" href="/cbrowse?start=100">Next</a>'
    assert (
        stacks_listing(body, "https://stacks.cdc.gov/cbrowse")[1]
        == "https://stacks.cdc.gov/cbrowse?start=100"
    )
    with pytest.raises(ParseError):
        stacks_listing(
            body.replace(b"/cbrowse?start=100", b"https://elsewhere.example/cbrowse"),
            "https://stacks.cdc.gov/cbrowse",
        )


def test_pdf_creation_day_uses_new_york_and_requires_timezone():
    p = release(2025, 1, "2025-01-04", 910025)
    url = "https://stacks.cdc.gov/view/cdc/910025"
    html = f'<meta name="citation_title" content="{report_title(p)}"><meta name="citation_fulltext_html_url" content="{url}"><meta name="citation_pdf_url" content="{url}/cdc_910025_DS1.pdf">'.encode()
    result = stacks_day(html, pdf_bytes(report_title(p), "D:20250110013000Z"), url, 2025, 1)
    assert result[0].isoformat() == "2025-01-10"  # Jan 9 locally, plus one day.
    with pytest.raises(ParseError, match="missing_or_ambiguous_pdf_creation_date"):
        stacks_day(html, pdf_bytes(report_title(p), "D:20250110013000"), url, 2025, 1)


def test_integral_decimal_counts_and_nonintegral_rejection():
    m = crosswalk(metadata(LONG), 2025)
    for value in ["2", "2.0", "2.000"]:
        payload, reason = next(parse_row(data_row(2025, 1, value), m, LONG))
        assert reason is None and payload["current_week"] == 2
    assert next(parse_row(data_row(2025, 1, "2.5"), m, LONG))[1] == "invalid_count"


def test_2017_review_or_migration_date_cannot_substitute():
    from worldreset.adapters.cdc_nndss_weekly.evidence import mmwr_day

    body = b'<meta property="cdc:first_published" content="May 10, 2018"><meta property="cdc:last_updated" content="January 19, 2017">Weekly cases week ending January 14, 2017 (2nd week)'
    with pytest.raises(ParseError, match="missing_or_conflicting_publication_metadata"):
        mmwr_day(body, 2017, 2)


def test_conflicting_duplicate_does_not_select_one_arbitrarily(tmp_path):
    selection = {"start": "2025-01-01", "end": "2025-01-31"}
    run, _ = run_fake(
        tmp_path,
        selection,
        {LONG: [data_row(2025, 1), data_row(2025, 1, "3")]},
        [release(2025, 1, "2025-01-04", 910025)],
    )
    assert not run.records
    assert "conflicting_native_identity" in {g.reason for g in run.gaps}


def test_known_rewrite_is_not_backdated(tmp_path):
    selection = {
        "start": "2019-12-20",
        "end": "2020-01-31",
        "tables": [{"id": "abcd-2019", "year": 2019, "weeks": [52]}],
        "releases": ["https://stacks.cdc.gov/view/cdc/910019"],
    }
    m = metadata("abcd-2019", 2019)
    for column in m["columns"]:
        column["name"] = column["name"].replace("Malaria", "Measles, Imported")
    run, _ = run_fake(
        tmp_path,
        selection,
        {"abcd-2019": [data_row(2019, 52, dataset="abcd-2019")]},
        [release(2019, 52, "2020-01-03", 910019)],
        metas={"abcd-2019": m},
    )
    assert not run.records
    assert "known_revised_week_unrecovered" in {g.reason for g in run.gaps}


def test_wrong_week_and_implausible_publication_rejected():
    from worldreset.adapters.cdc_nndss_weekly.evidence import stacks_day

    p = release(2024, 49, "2024-12-07", 910024)
    url = "https://stacks.cdc.gov/view/cdc/910024"
    fields = {
        "citation_title": report_title(p),
        "citation_fulltext_html_url": url,
        "citation_pdf_url": f"{url}/cdc_910024_DS1.pdf",
        "citation_publication_date": p["day"],
    }
    body = "".join(f'<meta name="{k}" content="{v}">' for k, v in fields.items()).encode()
    with pytest.raises(ParseError, match="implausible_publication_day"):
        stacks_day(body, pdf_bytes(report_title(p)), url, 2024, 49)
    with pytest.raises(ParseError, match="release_week_mismatch"):
        stacks_day(body, pdf_bytes(report_title(p)), url, 2024, 48)


def test_data_pagination_retained_full_shaped(tmp_path, monkeypatch):
    import worldreset.adapters.cdc_nndss_weekly.acquire as acq
    import worldreset.adapters.cdc_nndss_weekly.adapter as adapt
    import worldreset.adapters.cdc_nndss_weekly.selection as sel

    for module in [acq, adapt, sel]:
        monkeypatch.setattr(module, "PAGE_SIZE", 1)
    selection = {"start": "2025-01-01", "end": "2025-01-31"}
    rows = {LONG: [data_row(2025, 1), {**data_row(2025, 1), "states": "CALIFORNIA"}]}
    run, calls = run_fake(tmp_path, selection, rows, [release(2025, 1, "2025-01-04", 910025)])
    assert len(run.records) == 2
    assert len([url for url in calls if "/resource/" in url]) == 3
    assert any("%24offset=2" in url for url in calls)


def test_real_sample_values_dates_and_duplicate():
    root = Path(__file__).resolve().parents[2] / "samples/cdc-nndss-weekly"
    run = CdcNndssWeeklyAdapter(root, json.loads((root / "selection.json").read_text())).run(
        run_id="real"
    )
    assert len(run.records) == 13
    assert run.manifest.counts.duplicate_copies == 4
    selected = {(r.payload["year"], r.payload["disease"]): r for r in run.records}
    assert selected[2024, "pertussis"].payload["current_week"] == 533
    r = selected[2025, "measles, indigenous"]
    assert r.payload["maximum_52_weeks"] == 36 and r.payload["prior_year_ytd"] == 2
    assert r.payload["current_week"] is None and r.payload["flags"]["current_week"] == "-"
    assert r.available_at.isoformat() == "2025-01-11T04:59:59.999999+00:00"
    assert not any(r.payload["year"] == 2017 for r in run.records)
    assert "known_revised_week_unrecovered" in {g.reason for g in run.gaps}


def test_publication_heading_does_not_mix_distinct_disease_subtypes():
    from worldreset.adapters.cdc_nndss_weekly.evidence import covers

    text = "Reporting Area\nHepatitis B acute Hepatitis C chronic\nU.S. Residents 1 2"
    assert not covers("hepatitis b chronic", "Weekly cases", text)
    assert covers("hepatitis b acute", "Weekly cases", text)
    assert covers(
        "measles, indigenous",
        "Weekly cases",
        "Reporting Area\nMalaria Measles Imported Indigenous\nU.S. Residents 1 2",
    )
