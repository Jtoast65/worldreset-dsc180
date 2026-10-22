"""FluSight hub Source Adapter."""

from worldreset.adapters._flusight import adapter as shared

ARCHETYPE = shared.ARCHETYPE
ADAPTER_VERSION = shared.ADAPTER_VERSION
SOURCE_ID = "cdc-flusight-archives-hub"


class CdcFlusightArchivesHubAdapter(shared.FluSightAdapter):
    source_id = "cdc-flusight-archives-hub"
    family = "hub"
