"""Run one Source's Adapter over retained Raw captures and report its Adapter-run Manifest.

Nothing is published: use this while developing an Adapter to see its Records, gaps and
coverage before staging, then publish with ``scripts/publish-source.py``, which takes the same
``--source``, ``--raw-root`` and ``--selection``. It prints a summary of the Adapter-run Manifest,
the same Manifest the Record store keeps when the run is staged (``--manifest-out`` writes all of
it), with the number of Raw captures it lists (0 means the Adapter loaded none through
``RunRecorder.load``). For a documents-form Source it warns on stderr when Records other than
images lack the payload field ``SPEC.shape`` reads as their body: they have no text to search or
read. The selection comes from ``<raw-root>/selection.json`` unless ``--selection`` names another
file. What we may do with its output, and what binds that use, is in DATA-LICENSES.md.

    uv run python scripts/run-adapter.py --source reddit-submissions --raw-root data/raw/reddit-submissions
    uv run python scripts/run-adapter.py --source reddit-comment-bundles \\
        --raw-root data/raw/reddit-comment-bundles --records 3 --manifest-out /tmp/bundles-run.json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from worldreset.adapters.registry import load_adapter, source_ids, spec


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", choices=sorted(source_ids()), required=True)
    parser.add_argument("--raw-root", type=Path, required=True, help="this Source's Raw captures")
    parser.add_argument("--selection", type=Path, help="defaults to <raw-root>/selection.json")
    parser.add_argument("--run-id", default="dry-run")
    parser.add_argument("--records", type=int, default=0, help="also print the first N Records")
    parser.add_argument("--manifest-out", type=Path, help="write the Adapter-run Manifest here as JSON")
    args = parser.parse_args()

    adapter = load_adapter(args.source, args.raw_root, args.selection)
    run = adapter.run(run_id=args.run_id)
    manifest = run.manifest.as_json()
    if args.manifest_out:
        args.manifest_out.parent.mkdir(parents=True, exist_ok=True)
        args.manifest_out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    # Everything but the long lists (Gaps, Raw captures, selection, extras) on one line, and
    # how many Raw captures the Manifest lists.
    print(json.dumps({**{key: manifest[key] for key in
                         ("source_id", "adapter_version", "counts", "first_available_at",
                          "last_available_at", "complete_coverage_frontier", "discovery_cursor",
                          "license_tags")},
                      "raw_captures_listed": len(manifest["raw_captures"])}))
    declared = spec(args.source)
    if declared.catalog["form"] == "documents":
        # A body under another key than SPEC.shape names is no text at all; images
        # have no body by design.
        body = declared.shape.body_field
        texts = [record for record in run.records if record.payload_kind != "image"]
        without = [record.record_id for record in texts if not record.payload.get(body)]
        if without:
            print(f"warning: {len(without)} of {len(texts)} Records have no {body!r} in their payload, the "
                  f"body_field SPEC.shape reads as text, so search and read find no text in them "
                  f"(e.g. {without[0]}); expected only for Records without text of their own, such as "
                  "links", file=sys.stderr)
    for record in run.records[:args.records]:
        print(json.dumps(asdict(record), ensure_ascii=False, default=str)[:2000])


if __name__ == "__main__":
    main()
