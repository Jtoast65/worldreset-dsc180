"""Capture pinned sample or an explicit wider selection from full Git mirrors."""
import json
from pathlib import Path

from worldreset.adapters._flusight.acquire import acquire_selection

SAMPLE = json.loads((Path(__file__).with_name('sample-selection.json')).read_text())


def acquire(raw_root, selection, *, contact_email=None):
    return acquire_selection(raw_root, selection)
