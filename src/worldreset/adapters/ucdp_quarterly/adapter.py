"""UCDP quarterly Adapter with shared evidence/CSV rules."""
from worldreset.adapters._ucdp import adapter as shared

SOURCE_ID = 'ucdp-quarterly'
ARCHETYPE = shared.ARCHETYPE
ADAPTER_VERSION = shared.ADAPTER_VERSION


class UcdpQuarterlyAdapter(shared.UcdpAdapter):
    source_id = SOURCE_ID
    family = 'quarterly'
