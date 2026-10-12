"""Run one registered Source's Adapter over its Raw captures and publish the run.

    uv run python scripts/publish-source.py --source reddit-submissions \\
        --raw-root data/raw/reddit-submissions --data-root data/store \\
        --run-id reddit-submissions-2026-10-11 --mode fresh

``--mode fresh`` makes the run the Source's whole new Source version; ``--mode merge`` adds it
to the published one and writes only the months it adds or changes. Every other
published Source is carried forward. The selection comes from ``<raw-root>/selection.json``
unless ``--selection`` names another file, as for ``scripts/run-adapter.py``.

Indexes are built before the head moves, for the Retrievers the service will run with
(``WORLDRESET_RETRIEVERS``); news ranked by ``news-hybrid`` needs ``WORLDRESET_EMBEDDER`` or
``WORLDRESET_VECTOR_TABLES``. If anything fails, the head stays where it was. If another
publication moved the head meanwhile, run the command again; if the index build failed, fix
its cause first (start the embedding server, or set ``WORLDRESET_RETRIEVERS``). Prints the
publication report (``worldreset.publication.PublicationReport``) as JSON.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from worldreset import publication
from worldreset.adapters.registry import run_adapter, source_ids
from worldreset.research.retrieval.settings import RetrievalSettings
from worldreset.storage.record_store import RecordStore


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", choices=sorted(source_ids()), required=True)
    parser.add_argument("--raw-root", type=Path, required=True, help="this Source's Raw captures")
    parser.add_argument("--selection", type=Path, help="defaults to <raw-root>/selection.json")
    parser.add_argument("--data-root", type=Path, required=True, help="the store to publish into")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--mode", choices=publication.MODES, required=True)
    args = parser.parse_args()
    # Read the retrieval settings first, so a malformed variable fails before the Adapter runs.
    try:
        settings = RetrievalSettings.from_environment()
    except ValueError as error:
        raise SystemExit(str(error)) from None

    run = run_adapter(args.source, args.raw_root, run_id=args.run_id, selection_file=args.selection)
    try:
        report = publication.publish(RecordStore(args.data_root),
                                     [publication.Change(run, args.mode, args.raw_root)], settings=settings)
    except (publication.PublicationRefused, publication.PublishedHeadMoved) as error:
        raise SystemExit(str(error)) from None
    print(json.dumps(asdict(report), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
