"""Attach source provenance and review flags to supplied draft fields."""
from typing import Any, Dict, Mapping

def build_field_provenance(field_sources: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    if not isinstance(field_sources, Mapping):
        raise TypeError("field_sources must be a mapping")
    records = {}
    for field_name, details in field_sources.items():
        if not isinstance(details, Mapping):
            raise TypeError(f"provenance for {field_name} must be a mapping")
        records[field_name] = {
            "source_document": details.get("source_document"),
            "source_field": details.get("source_field"),
            "source_status": details.get("source_status", "unverified"),
            "review_required": details.get("source_status") != "verified",
        }
    return {"fields": records,
            "review_required": any(item["review_required"] for item in records.values()),
            "note": "Provenance records support traceability; they do not verify tax correctness."}
