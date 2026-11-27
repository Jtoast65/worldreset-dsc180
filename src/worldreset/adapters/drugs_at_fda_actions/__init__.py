"""Drugs@FDA actions: FDA's actions on CDER drug applications (see README.md)."""

from __future__ import annotations

from worldreset.adapters.spec import PayloadShape, SourceSpec, field
from worldreset.core.models import Record


def title(record: Record) -> str | None:
    """"ANDA 205885 ORIG-1: AP 2019-03-29, TADALAFIL (WATSON LABS INC)"."""
    p = record.payload
    if not {"appl_type", "appl_no", "submission_type", "submission_no", "status", "status_date"} <= p.keys():
        return None                                                     # a tombstone has none of them
    who = ", ".join(part for part in (p.get("drug_name"), f"({p['sponsor']})" if p.get("sponsor") else "") if part)
    label = f"{p['appl_type']} {p['appl_no']} {p['submission_type']}-{p['submission_no']}".strip()
    return f"{label}: {p['status']} {p['status_date']}" + (f", {who}" if who else "")


SPEC = SourceSpec(
    source_id="drugs-at-fda-actions",
    adapter="DrugsAtFdaActionsAdapter",
    catalog={
        "name": "Drugs@FDA: FDA actions on drug applications",
        "topics": ["FDA approval", "drug approval", "tentative approval", "new molecular entity",
                   "generic drug approval", "orphan drug", "NDA", "ANDA", "CDER", "Drugs@FDA",
                   "novel drug approvals", "sponsor"],
        "purpose": "FDA's actions on CDER drug applications, one row per submission (an original "
                   "application or a supplement): its status (AP approval, TA tentative approval), "
                   "the action date, the sponsor, drug name and active ingredient, the submission "
                   "class and review priority, the orphan flag and the action types, each as FDA "
                   "listed it when it acted. CDER drugs only: vaccines and cell or gene therapies "
                   "(Comirnaty, Zolgensma) are regulated by CBER and are not in Drugs@FDA. A "
                   "status or date that FDA later changed is a new version; filter on status to "
                   "find a tentative approval after it became an approval.",
        "fields": {
            "appl_no": field("string", "Application number, six digits as FDA prints it (205885)"),
            "appl_type": field("string", "NDA, ANDA or BLA", fmt="upper"),
            "submission_type": field("string", "ORIG (original application) or SUPPL (supplement)",
                                     fmt="upper"),
            "submission_no": field("integer", "Submission number within the application and type"),
            "status": field("string", "AP (approved), TA (tentative approval) or another status FDA "
                                      "prints", fmt="upper"),
            "status_date": field("string", "The date of the action, YYYY-MM-DD", fmt="date"),
            "sponsor": field("string", "The applicant as FDA lists it for the first copy made after "
                                       "the action", match="contains"),
            "drug_name": field("string", "Brand or generic name; several products give each distinct "
                                         "name, joined by '; '", match="contains"),
            "active_ingredient": field("string", "Active ingredient; several give each distinct one, "
                                                 "joined by '; '", match="contains"),
            "submission_class": field("string", "FDA's class of the submission, e.g. Type 1 - New "
                                                "Molecular Entity", match="contains"),
            "review_priority": field("string", "STANDARD, PRIORITY or another value FDA prints",
                                     fmt="upper"),
            "orphan": field("boolean", "True when FDA marks the submission as an orphan drug (a "
                                       "rare-disease designation); null when the zip has no such table"),
        },
        "time_semantics": "A row is visible from the end of the fifth business day after its action "
                          "date, New York time, or from the first copy of FDA's file that has it "
                          "when a copy made after that day still lacked it.",
        "versions": "replace", "version_fields": ["status"], "form": "table",
        "vertical": "records",
        # One group is one submission: its versions share the key, whatever their status or date.
        "naming": {"key": ["appl_no", "submission_type", "submission_no"],
                   "label": "{drug_name} {appl_type} {appl_no} {submission_type}-{submission_no} "
                            "({active_ingredient}, {sponsor})"},
        "table": {"columns": [("application", "appl_no"), ("type", "appl_type"),
                              ("submission", "submission_type"), ("no.", "submission_no"),
                              ("status", "status"), ("date", "status_date"), ("sponsor", "sponsor"),
                              ("drug", "drug_name"), ("ingredient", "active_ingredient"),
                              ("class", "submission_class"), ("priority", "review_priority"),
                              ("orphan", "orphan"), ("action types", "action_types")],
                  "constants": [], "order": ["status_date", "appl_no", "submission_type", "submission_no"]},
    },
    title=title,
    shape=PayloadShape("values", url_fields=("provenance.url",)),
)