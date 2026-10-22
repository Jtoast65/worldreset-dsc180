"""Parse byte-preserved forecast files; public time requires separate evidence."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from datetime import UTC, datetime
from pathlib import Path

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AvailabilityEvidence, Record

ARCHETYPE = "numeric_releases"
ADAPTER_VERSION = "flusight-v1"
MISSING = {"", "NA", "N/A", "null", "None"}


def normalise(row, version):
    """Map bin, old quantile and Hubverse CSV layouts without altering native values."""
    r = {k.strip().lower(): v.strip() for k, v in row.items()}
    if "reference_date" in r:
        schema = "hubverse"
        required = {
            "reference_date",
            "target",
            "horizon",
            "target_end_date",
            "location",
            "output_type",
            "output_type_id",
            "value",
        }
        issued, kind, output = r["reference_date"], r["output_type"], r["output_type_id"]
    elif "forecast_date" in r:
        schema = "quantile"
        required = {
            "forecast_date",
            "target",
            "target_end_date",
            "location",
            "type",
            "quantile",
            "value",
        }
        issued, kind, output = r["forecast_date"], r["type"], r["quantile"]
    else:
        schema = "bins"
        required = {
            "location",
            "target",
            "type",
            "unit",
            "bin_start_incl",
            "bin_end_notincl",
            "value",
        }
        # Native legacy files lack an issue-date column. A filename is an identity label only.
        issued, kind, output = version["forecast_key"], r.get("type", ""), ""
    if not required <= r.keys():
        raise ValueError("unknown_schema")
    value = float(r["value"])
    if not math.isfinite(value):
        raise ValueError("nonfinite_value")
    kind = kind.lower()
    if kind not in {"point", "bin", "quantile", "pmf", "sample", "mean", "median", "category"}:
        raise ValueError("unknown_output_type")
    quantile = float(output) if kind == "quantile" else None
    if quantile is not None and not 0 <= quantile <= 1:
        raise ValueError("invalid_quantile")
    horizon = int(r["horizon"]) if schema == "hubverse" and r["horizon"] not in MISSING else None
    return {
        "model": version["model"],
        "product": version["product"],
        "issue_date": issued,
        "location": r["location"],
        "target": r["target"],
        "target_end_date": r.get("target_end_date"),
        "horizon": horizon,
        "output_type": kind,
        "output_type_id": output,
        "quantile": quantile,
        "bin_start": r.get("bin_start_incl"),
        "bin_end": r.get("bin_end_notincl"),
        "unit": r.get("unit"),
        "value": value,
        "schema": schema,
        "native_row": row,
    }


def identity(payload, version):
    keys = [
        "model",
        "product",
        "issue_date",
        "location",
        "target",
        "target_end_date",
        "horizon",
        "output_type",
        "output_type_id",
        "bin_start",
        "bin_end",
        "unit",
    ]
    native = [version["repo"], *(payload[k] for k in keys)]
    return hashlib.sha256(json.dumps(native, separators=(",", ":")).encode()).hexdigest()


def availability(version, capture, recorder):
    rule = version.get("availability", {"kind": "capture"})
    if rule["kind"] == "capture":
        return capture.captured_at, AvailabilityEvidence(
            "exact", "exact_payload_capture", capture.url
        )
    if rule["kind"] == "github_verified":
        proof = recorder.load(rule["filename"])
        data = json.loads(proof.path.read_text())
        verification = data["commit"]["verification"]
        # GitHub web-flow signed commits: require both the forge signer and verified signature.
        if (
            data["sha"] != version["commit"]
            or not verification["verified"]
            or verification["reason"] != "valid"
            or data["commit"]["committer"]["name"] != "GitHub"
            or "BEGIN PGP SIGNATURE" not in (verification.get("signature") or "")
        ):
            raise ValueError("untrusted_commit_time")
        time = datetime.fromisoformat(data["commit"]["committer"]["date"])
        if time.tzinfo is None:
            raise ValueError("naive_commit_time")
        time = time.astimezone(UTC)
        return time, AvailabilityEvidence("exact", "direct_public_time", proof.url)
    raise ValueError("unsupported_availability_evidence")


class FluSightAdapter:
    """One row per numeric forecast, changed file bytes retained as distinct Vintages."""

    source_id = ""
    family = ""

    def __init__(self, raw_root: Path, selection):
        self.raw_root, self.selection = Path(raw_root), dict(selection)

    def run(self, *, run_id):
        rec = RunRecorder(
            self.source_id,
            ADAPTER_VERSION,
            run_id=run_id,
            selection=self.selection,
            raw_root=self.raw_root,
        )
        for gap in self.selection.get("gaps", []):
            rec.gap(
                gap.get("locator"),
                gap["reason"],
                time_range=tuple(gap["time_range"]) if gap.get("time_range") else None,
            )
        seen = set()
        last_blob = {}
        for version in sorted(self.selection.get("versions", []), key=lambda v: v["order"]):
            filename = version["filename"]
            try:
                cap = rec.load(filename)
                if cap.sha256 != version["sha256"]:
                    raise ValueError("selection_digest_mismatch")
                for name in version.get("license_files", []):
                    rec.load(name)
                when, evidence = availability(version, cap, rec)
                if not filename.endswith(".csv"):
                    raise ValueError("unsupported_file_format")
                reader = csv.DictReader(
                    io.StringIO(cap.path.read_bytes().decode("utf-8-sig"), newline="")
                )
                if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
                    raise ValueError("invalid_header")
                rows = []
                for line, row in enumerate(reader, 2):
                    if None in row or any(v is None for v in row.values()):
                        raise ValueError("malformed_csv")
                    payload = normalise(row, version)
                    rows.append((line, payload, identity(payload, version)))
                # Conflicting duplicates invalidate the entire file; do not choose by row order.
                unique = {}
                for line, payload, key in rows:
                    if key in unique and unique[key][1] != payload:
                        raise ValueError("conflicting_forecast_rows")
                    unique.setdefault(key, (line, payload))
                lineage = (
                    version["repo"],
                    version["model"],
                    version["product"],
                    version["forecast_key"],
                )
                if last_blob.get(lineage) == version["blob"]:
                    continue
                last_blob[lineage] = version["blob"]
                for key, (line, payload) in unique.items():
                    vintage = version["commit"] + ":" + version["blob"]
                    marker = (key, vintage)
                    if marker in seen:
                        continue
                    seen.add(marker)
                    payload["commit"] = version["commit"]
                    payload["license_status"] = version.get("license_tag", "flusight:unresolved")
                    provenance = {
                        **cap.as_provenance(),
                        "repo": version["repo"],
                        "path": version["path"],
                        "commit": version["commit"],
                        "blob": version["blob"],
                        "row": line,
                        "committer_time": version.get("committer_time"),
                        "license_files": version.get("license_files", []),
                    }
                    rec.record(
                        Record(
                            f"{self.source_id}:{key}:{vintage}",
                            self.source_id,
                            ARCHETYPE,
                            key,
                            vintage,
                            version["order"],
                            when,
                            evidence,
                            "forecast",
                            payload,
                            provenance,
                            payload["license_status"],
                        )
                    )
                if not rows:
                    rec.gap(filename, "empty_forecast_file")
            except (OSError, ValueError, KeyError, TypeError, csv.Error) as exc:
                rec.gap(filename, "invalid_or_missing_capture:" + str(exc))
        return rec.finish(
            extras={
                "family": self.family,
                "coverage": "selected files only",
                "historical_time_warning": "Unwitnessed Git times use capture fallback.",
            }
        )
