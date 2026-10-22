"""FluSight historical Source Adapter."""

from worldreset.adapters._flusight import adapter as shared

ARCHETYPE = shared.ARCHETYPE
ADAPTER_VERSION = shared.ADAPTER_VERSION
SOURCE_ID = "cdc-flusight-archives-historical"


class CdcFlusightArchivesHistoricalAdapter(shared.FluSightAdapter):
    source_id = "cdc-flusight-archives-historical"
    family = "historical"
