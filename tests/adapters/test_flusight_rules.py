"""Leak prevention and native layout rules, including conflicting duplicates."""

import hashlib
from datetime import UTC, datetime

import pytest
from flusight_helpers import write_sample

from worldreset.adapters._flusight.adapter import normalise
from worldreset.adapters.capture import record_capture
from worldreset.adapters.cdc_flusight_archives_hub.adapter import CdcFlusightArchivesHubAdapter


def test_legacy_bins_keep_units_and_no_invented_publication_date():
    row = {
        "Location": "US National",
        "Target": "Season peak week",
        "Type": "Bin",
        "Unit": "week",
        "Bin_start_incl": "52",
        "Bin_end_notincl": "1",
        "Value": "0.2",
    }
    p = normalise(row, {"model": "model", "product": "ili", "forecast_key": "EW01-2017"})
    assert p["unit"] == "week" and p["bin_start"] == "52" and p["bin_end"] == "1"
    assert p["issue_date"] == "EW01-2017" and p["native_row"] == row


@pytest.mark.parametrize("value", ["NaN", "inf", "-inf"])
def test_nonfinite_values_fail(value):
    row = {
        "forecast_date": "2022-01-01",
        "target": "1 wk",
        "target_end_date": "2022-01-08",
        "location": "01",
        "type": "quantile",
        "quantile": "0.5",
        "value": value,
    }
    with pytest.raises(ValueError, match="nonfinite"):
        normalise(row, {"model": "m", "product": "hospitalizations"})


def test_invalid_quantile_is_not_silently_repaired():
    row = {
        "forecast_date": "2022-01-01",
        "target": "1 wk",
        "target_end_date": "2022-01-08",
        "location": "01",
        "type": "quantile",
        "quantile": "1.5",
        "value": "10",
    }
    with pytest.raises(ValueError, match="quantile"):
        normalise(row, {"model": "m", "product": "hospitalizations"})


def test_unsigned_claim_is_gap(tmp_path):
    sel = write_sample(tmp_path, "hub")
    record_capture(
        tmp_path,
        "proof.json",
        "https://example.org/proof",
        b'{"sha":"1111111111111111111111111111111111111111","commit":{"verification":{"verified":false}}}',
        captured_at=datetime(2026, 9, 1, tzinfo=UTC),
    )
    sel["versions"] = sel["versions"][:1]
    sel["versions"][0]["availability"] = {"kind": "github_verified", "filename": "proof.json"}
    run = CdcFlusightArchivesHubAdapter(tmp_path, sel).run(run_id="unsigned")
    assert not run.records and any("untrusted_commit_time" in g.reason for g in run.gaps)


def test_conflicting_native_rows_are_a_gap(tmp_path):
    sel = write_sample(tmp_path, "hub")
    data = (tmp_path / "v0.csv").read_bytes()
    data += data.splitlines(keepends=True)[1].replace(b",10\n", b",99\n")
    cap = record_capture(
        tmp_path,
        "conflict.csv",
        "https://example.org/conflict",
        data,
        captured_at=datetime(2026, 9, 1, tzinfo=UTC),
    )
    v = sel["versions"][0]
    v.update(filename="conflict.csv", sha256=hashlib.sha256(data).hexdigest())
    sel["versions"] = [v]
    run = CdcFlusightArchivesHubAdapter(tmp_path, sel).run(run_id="conflict")
    assert not run.records and any("conflicting_forecast_rows" in g.reason for g in run.gaps)
    assert cap.size > 0


def test_renamed_copy_has_same_identity(tmp_path):
    sel = write_sample(tmp_path, "hub")
    copy = dict(sel["versions"][0], path="renamed.csv")
    sel["versions"] = [sel["versions"][0], copy]
    run = CdcFlusightArchivesHubAdapter(tmp_path, sel).run(run_id="rename")
    assert len(run.records) == 1


def test_seasonal_category_and_missing_horizon_are_valid():
    row = {'reference_date':'2025-01-04','target':'peak inc flu hosp','horizon':'NA',
           'target_end_date':'NA','location':'01','output_type':'category',
           'output_type_id':'increase','value':'0.3'}
    p = normalise(row, {'model':'m','product':'hospitalizations'})
    assert p['horizon'] is None and p['output_type_id'] == 'increase'


def test_pure_rename_does_not_add_a_vintage_but_reversion_does(tmp_path):
    sel = write_sample(tmp_path,'hub')
    first,later = sel['versions']
    rename = dict(first, commit='3'*40,order=1,path='renamed.csv')
    later['order'] = 2
    reverted = dict(first,commit='4'*40,order=3,path='renamed.csv')
    sel['versions'] = [first,rename,later,reverted]
    run = CdcFlusightArchivesHubAdapter(tmp_path,sel).run(run_id='revert')
    assert [r.payload['value'] for r in run.records] == [10,12,10]
