"""Run the loopback news-read API with the configured RecordStore root.

The retrieval settings (``WORLDRESET_RETRIEVERS``, ``WORLDRESET_EMBEDDER``,
``WORLDRESET_EMBEDDING_MODEL``, ``WORLDRESET_VECTOR_TABLES``) are read here, once, before the
app is built; a malformed value stops the start.
"""

import os
from pathlib import Path

import uvicorn

from worldreset.api.app import create_app
from worldreset.research.retrieval import RetrievalSettings
from worldreset.storage.record_store import RecordStore


def main() -> None:
    data_root = os.environ.get("WORLDRESET_DATA_ROOT")
    api_key = os.environ.get("WORLDRESET_API_KEY")
    if not data_root or not api_key:
        raise SystemExit("Set WORLDRESET_DATA_ROOT and WORLDRESET_API_KEY before starting the API.")
    settings = RetrievalSettings.from_environment()
    app = create_app(RecordStore(Path(data_root)), api_key=api_key, settings=settings)
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("WORLDRESET_PORT", "18780")))


if __name__ == "__main__":
    main()
