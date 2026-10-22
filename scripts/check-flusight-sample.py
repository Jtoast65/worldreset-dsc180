"""Check the published mini world's real forecast first prints and later Vintages."""

import argparse
import json
from pathlib import Path

from worldreset.adapters._flusight.verify import check_vintages
from worldreset.adapters.registry import run_adapter
from worldreset.research.retrieval.settings import RetrievalSettings
from worldreset.research.service import ResearchService
from worldreset.storage.record_store import RecordStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    settings = RetrievalSettings(retrievers={"forecast-news": "exact-bm25"})
    service = ResearchService(RecordStore(args.data_root), settings=settings)
    report = []
    for family in ["historical", "hub"]:
        source = "cdc-flusight-archives-" + family
        run = run_adapter(source, Path("samples") / source, run_id="verify")
        report.append(check_vintages(service, run))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
