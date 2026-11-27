"""Fixture Source (tests only): storm advisories (plain text) and their graphics (images).

Advisories are text Records; graphics are image Records with no text, whose
``payload["attachment"]`` names the Raw capture publication copies the PNG bytes from
(``PayloadShape.images``). A correction replaces the advisory it corrects, and a filter on
``corrected`` shows the versions it names. ``storm_name`` matches any part of the name;
``storm_id``, ``advisory_number`` and ``advisory_type`` take upper- and lower-case formats.
``adapter.py`` turns a small Raw-capture sample (``sample.py``) into those Records. See
``tests/fixture_sources``.
"""

from __future__ import annotations

from datetime import UTC, datetime

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str:
    p = record.payload
    # The storm name is the one this advisory itself uses, not a later name.
    storm = f"{p['storm_name']} ({p.get('storm_id')})" if p.get("storm_name") else p.get("storm_id")
    if record.payload_kind == "image":
        return f"{storm} {p.get('graphic_type', 'graphic')} graphic, advisory {p.get('advisory_number')}"
    text = (f"{storm} {p.get('advisory_type', '')} advisory "
            f"{p.get('advisory_number')}{' (corrected)' if p.get('corrected') else ''}")
    if p.get("declared_issued_at"):
        issued = datetime.fromisoformat(p["declared_issued_at"]).astimezone(UTC)
        text += f", issued {issued:%Y-%m-%d %H:%M}Z"
    return text


SPEC = SourceSpec(
    source_id="fixture-image-advisory",
    adapter="FixtureImageAdvisoryAdapter",
    catalog={
        "name": "Fixture storm advisories and graphics (tests only)",
        "topics": ["fixture", "advisory", "cyclone", "image"],
        "purpose": "Storm advisories (text) and forecast graphics (images).",
        "fields": {"storm_id": field("string", "Storm identifier, e.g. AL012024", fmt="upper"),
                   "storm_name": field("string", "Storm name as the advisory gives it (any part, any case)",
                                       match="contains"),
                   "advisory_number": field("string", "Advisory number, e.g. 1 or 1A", fmt="upper"),
                   "advisory_type": field("string", "Advisory kind, e.g. public", fmt="lower"),
                   "corrected": field("boolean", "Whether the advisory text is a correction"),
                   "graphic_type": field("string", "Graphic product")},
        "time_semantics": "Advisories at their issue time; a graphic 15 minutes after its advisory.",
        "versions": "replace", "version_fields": ["corrected"], "form": "documents",
        "vertical": "documents",
    },
    title=title,
    # Advisories are plain text; graphics are image Records with no text.
    shape=PayloadShape("text", body_field="text", url_fields=("provenance.url",), images=True),
)
