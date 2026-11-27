"""Create the package, Source card and test file for a new Source.

    uv run python scripts/new-source.py treasury-rates --name "Treasury daily par yield curve" \\
        --archetype numeric_releases

The id is the Sources sheet's id, or ``<row id>-<product>`` when the row is split into several
Sources. ``--archetype`` is the row's "Data type" in snake_case (``ARCHETYPES`` below). This
writes ``src/worldreset/adapters/<package>/`` (``__init__.py``, ``adapter.py``, ``acquire.py``,
``README.md``) and ``tests/adapters/test_<package>.py``. The registry finds the package on its
own; no other file changes.
The generated test fails until the Adapter emits Records: start there. Its ``sample_records``
also feed the Source package contract (``tests/adapters/test_registry.py``), which checks that
they read as ``SPEC.shape`` declares and hold each filter field in its declared type.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from worldreset.adapters.spec import CARD_SECTIONS

ROOT = Path(__file__).resolve().parents[1]

# The Sources sheet's "Data type" column, one Archetype each. The question banks are the
# maintainers' and never served to agents, so they are not offered here.
ARCHETYPES = {
    "text_documents": "Text documents",
    "numeric_releases": "Numeric releases (revised over time)",
    "event_tables": "Event / record tables",
    "market_prices": "Market prices",
    "prediction_market_prices": "Prediction-market prices",
    "web_page_snapshots": "Web page snapshots",
    "pdf_spreadsheet_releases": "PDF / spreadsheet releases",
    "weather_geo_data": "Weather & geo data",
}
# The vertical a new Source of each Archetype usually joins (catalog "vertical"); the generated
# SPEC says to check it against the row, since a vertical is an evidence role, not a data form.
ARCHETYPE_VERTICALS = {
    "text_documents": "documents", "numeric_releases": "statistics", "event_tables": "records",
    "market_prices": "markets", "prediction_market_prices": "forecasts",
    "web_page_snapshots": "documents", "pdf_spreadsheet_releases": "statistics",
    "weather_geo_data": "statistics",
}

INIT = '''"""{name} (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field  # noqa: F401  (for fields)
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """A short label naming the item and, when known, its content period, form and version, e.g.
    "r/worldnews submission 1vonwpc: <title>". Returning None uses the shape's title_field or the
    Record's logical key. Indexes are rebuilt when this function, or any worldreset code it
    reaches, changes."""
    return None


SPEC = SourceSpec(
    source_id="{source_id}",
    adapter="{adapter_class}",
    # What the research Tools tell agents about this Source; keys in adapters/spec.py.
    catalog={{
        "name": "{name}",
        "topics": [],
        "purpose": "What an agent finds here, in one sentence.",
        "fields": {{}},
        "time_semantics": "When a Record becomes visible, in one sentence.",
        "versions": None,
        # "table" when the sheet's "Index & retrieval" names a table or price lookup, else
        # "documents" (README, Adding a Source).
        "form": "documents",
        # The kind of evidence the Records are, which decides the block a search shows them in:
        # news, reference, discussion, documents, statistics, records, markets or forecasts.
        # Records of several kinds add "vertical_of": {{"<payload_kind>": "<vertical>"}}.
        "vertical": "{vertical}",
    }},
    title=title,
    # How the payloads read as text (adapters/spec.py lists the handlers): "html",
    # "wikitext", "text" or "section" reading body_field, or "values" (no body) for a table-form
    # Source; url_fields say where the public URL is ("provenance.url" is the capture's URL);
    # title_field names the document's own title (a headline), if it has one.
    shape=PayloadShape("text", body_field="text", url_fields=("provenance.url",)),
    # retriever="exact-bm25" is the default; worldreset/research/retrieval/ lists the others.
)
'''

ADAPTER = '''"""{name} Adapter: turn retained Raw captures into Records (see README.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worldreset.adapters.run_recorder import RunRecorder
from worldreset.core.models import AdapterRun, AvailabilityEvidence, Record  # noqa: F401
from worldreset.core.time_rules import end_of_day  # noqa: F401  (the example in run)

SOURCE_ID = "{source_id}"
ARCHETYPE = "{archetype}"
ADAPTER_VERSION = "{source_id}-v1"      # raise it whenever a parsing or time rule changes


class {adapter_class}:
    """Read the Raw captures a selection names and emit Records with explicit gaps."""

    def __init__(self, raw_root: Path, selection: dict[str, Any]) -> None:
        self.raw_root = Path(raw_root)
        self.selection = dict(selection)

    def run(self, *, run_id: str) -> AdapterRun:
        # The recorder writes the Adapter-run Manifest (adapters/run_recorder.py): the checksum
        # of every Raw capture loaded through it, counts, coverage window and license tags.
        # Pass expected_records= when the selection names each Record. When it is a range of
        # days, declare them: recorder.window({{d.isoformat(): end_of_day(d, zone) for d in days}}).
        recorder = RunRecorder(SOURCE_ID, ADAPTER_VERSION, run_id=run_id,
                               selection=self.selection, raw_root=self.raw_root)
        # 1. capture = recorder.load(filename) for every Raw capture the selection names; a
        #    missing or changed capture raises: catch it, call recorder.gap(filename, "reason")
        #    and go on.
        # 2. Parse each into a Record and pass it to recorder.record(). available_at is the
        #    evidence-backed instant its information became public (CONTEXT.md,
        #    core/time_rules.py), never your download time; AvailabilityEvidence records how
        #    precise that evidence is and where it is. core/models.py defines both, and
        #    adapters/forecast_news/adapter.py is a real Adapter. A release known to the day:
        #
        #      recorder.record(Record(
        #          # "<source id>:<native id>:<version>": the same in every run, one per version
        #          record_id=f"{{SOURCE_ID}}:{{native_id}}:{{version}}",
        #          source_id=SOURCE_ID, archetype=ARCHETYPE,
        #          logical_key=native_id, vintage_key=version, native_order=None,
        #          available_at=end_of_day(day, "America/New_York"),
        #          availability=AvailabilityEvidence(
        #              "day",                   # precision: "exact", "day" or "month"
        #              "source_declared_time",  # basis: the Source states the time or day;
        #                                       # "direct_public_time": the item's own public
        #                                       # timestamp; "exact_payload_capture": a capture
        #                                       # of these bytes, the last resort
        #              f"{{capture.url}}#release_date={{day}}",   # where the evidence is
        #              "America/New_York"),     # source_local_zone: needed for "day" and "month"
        #          payload_kind="release", payload={{"text": text}},
        #          provenance=capture.as_provenance(),
        #          license_tag="<provider>:<license or terms>:<what the terms ask of its use>"))
        #
        # 3. Record a Gap for everything missing (recorder.raw_only_row for a row you read but
        #    cannot use); never fill, interpolate or backdate. Copies of one native item that
        #    may disagree go through recorder.native_copies(). In a windowed run, name each
        #    Gap's day: recorder.gap(filename, "missing_file", period=day.isoformat()). A Gap
        #    without a period (or a time_range) falls before the whole window, so the run
        #    states no complete-coverage frontier.
        # 4. Return recorder.finish(), on early returns too.
        raise NotImplementedError("parse the Raw captures into Records")
        return recorder.finish()
'''

ACQUIRE = '''"""Capture {name}'s Raw captures for a selection and write its selection.json."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from worldreset.adapters.capture import capture_url, contact_headers, write_selection  # noqa: F401

# The selection of the small sample in samples/{source_id}/: what scripts/acquire-samples.py
# captures by default. The full backfill runs acquire() with a selection for 2017-01..2026-08,
# so put the time range in the selection (for example "start_day" and "end_day").
SAMPLE: dict[str, Any] = {{}}


def acquire(raw_root: Path, selection: Mapping[str, Any], *,
            contact_email: str | None = None) -> dict[str, Any]:
    """Fetch the exact upstream files ``selection`` names, whatever its time range, with
    capture_url(raw_root, filename, url), then write_selection(raw_root, selection) and return
    it. Use contact_headers(contact_email) when the provider asks for a contact-bearing
    User-Agent."""
    raise NotImplementedError("capture the files the selection names, then write_selection(raw_root, selection)")
'''

# The card's placeholder sentences: the first line under its title, then one per section. The
# Source card contract (tests/adapters/test_registry.py) fails while any of them is left.
CARD_INTRO = "What the provider publishes and what one Record is."
CARD_HINTS = {
    "Records": "Payload kinds and what each holds; what logical_key, vintage_key and native_order "
               "mean here.",
    "Available-at": "The rule per payload kind, its precision and basis, the public evidence for "
                    "it and what you checked. Say what is never used as the gate.",
    "Selection and Raw captures": "The selection keys the Adapter reads, the files it expects "
                                  "under raw_root, and how to obtain them (acquire.py, if any).",
    "License and use": "The license tag, the provider's terms with their URL, what we may do with "
                       "the data internally and what binds that use; add the row to "
                       "DATA-LICENSES.md.",
    "Gaps and limits": "Gap reasons the Adapter emits, limits of the sample, unverified points.",
}

TEST = '''"""{name}: Records, Available-at and gaps from small synthetic Raw captures."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worldreset.adapters.{package}.adapter import {adapter_class}
from worldreset.core.models import Record


def write_sample(raw_root: Path) -> dict[str, Any]:
    """Write a tiny synthetic Raw capture with record_capture() (adapters/capture.py) and return
    the selection that reads it. tests/adapters/test_registry.py runs the Adapter over it to
    check the Adapter-run Manifest."""
    raise NotImplementedError("write the sample's Raw captures and return its selection")


def test_records_carry_evidence_backed_available_at(tmp_path: Path) -> None:
    # Run the Adapter over the sample and assert each Record's exact available_at. Add cases
    # for a revision, a missing file (a Gap) and a time-zone or day boundary.
    run = {adapter_class}(tmp_path, write_sample(tmp_path)).run(run_id="test")
    assert run.records


def sample_records(tmp_path: Path) -> list[Record]:
    """Records the Adapter emits from the sample, which should hold one of each payload kind:
    tests/adapters/test_registry.py checks that they read as SPEC.shape declares and that each
    filter field holds the type its catalog entry declares."""
    return list({adapter_class}(tmp_path, write_sample(tmp_path)).run(run_id="sample").records)
'''


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source_id", help="the Sources sheet id (or <row id>-<product>), e.g. treasury-rates")
    parser.add_argument("--name", required=True, help="human name of the Source")
    parser.add_argument("--archetype", required=True, choices=sorted(ARCHETYPES),
                        help="the Sources sheet's Data type: " + "; ".join(
                            f"{key} = {label}" for key, label in ARCHETYPES.items()))
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", args.source_id):
        raise SystemExit("source_id must be lower-case words joined by hyphens, e.g. bls-cpi")
    package = args.source_id.replace("-", "_")
    adapter_class = "".join(part.capitalize() for part in package.split("_")) + "Adapter"
    values = {"source_id": args.source_id, "name": args.name, "archetype": args.archetype,
              "package": package, "adapter_class": adapter_class,
              "vertical": ARCHETYPE_VERTICALS[args.archetype]}
    directory = args.root / "src" / "worldreset" / "adapters" / package
    test_file = args.root / "tests" / "adapters" / f"test_{package}.py"
    if directory.exists() or test_file.exists():
        raise SystemExit(f"{directory} or {test_file} already exists")
    card = [f"# {args.name} (`{args.source_id}`)", "",
            f"{CARD_INTRO} Archetype `{args.archetype}`.", ""]
    for section in CARD_SECTIONS:
        card += [f"## {section}", "", CARD_HINTS[section], ""]
    directory.mkdir(parents=True)
    (directory / "__init__.py").write_text(INIT.format(**values))
    (directory / "adapter.py").write_text(ADAPTER.format(**values))
    (directory / "acquire.py").write_text(ACQUIRE.format(**values))
    (directory / "README.md").write_text("\n".join(card))
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text(TEST.format(**values))
    for path in sorted([*directory.iterdir(), test_file]):
        print(f"created {path.relative_to(args.root)}")
    print(f"next: uv run pytest tests/adapters/test_{package}.py  (fails until the Adapter works)")
    print("then follow README.md, Adding a Source: acquire.py and its SAMPLE, the sample in samples/, "
          "SPEC, the Source card, and uv run pytest -q")


if __name__ == "__main__":
    main()
