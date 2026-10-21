"""UCDP monthly Adapter with shared evidence/CSV rules."""
from worldreset.adapters._ucdp import adapter as shared

SOURCE_ID = 'ucdp-monthly'
ARCHETYPE = shared.ARCHETYPE
ADAPTER_VERSION = shared.ADAPTER_VERSION


class UcdpMonthlyAdapter(shared.UcdpAdapter):
    source_id = SOURCE_ID
    family = 'monthly'
