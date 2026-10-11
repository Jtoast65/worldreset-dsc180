"""The research Tools' view of every registered Source.

Each Source declares its own catalog entry in ``worldreset/adapters/<package>/__init__.py``
(the keys are documented in ``worldreset/adapters/spec.py``). This module adds the Record
attributes every Source can be filtered on and collects the entries into ``SOURCES``.
"""

from __future__ import annotations

from typing import Any

from worldreset.adapters.registry import specs
from worldreset.adapters.spec import field

# Record attributes usable as filters on every Source.
COMMON_FIELDS = {
    "logical_key": field("string", "One business object shared by its versions"),
    "vintage_key": field("string", "Source-native version identity"),
    "payload_kind": field("string", "Typed payload representation"),
}
RECORD_ATTRIBUTES = frozenset(COMMON_FIELDS)

SOURCES: dict[str, dict[str, Any]] = {source_id: dict(spec.catalog)
                                      for source_id, spec in specs().items()}


def fields_for(source_id: str) -> dict[str, dict[str, Any]]:
    """All filter names accepted for one Source."""
    return COMMON_FIELDS | SOURCES[source_id]["fields"]
