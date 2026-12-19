"""Map supplied taxpayer details into a provisional ITR-1 profile.

Structural mapping only; this is not an eligibility or legal validation engine.
Missing values remain None.
"""
from typing import Any, Dict, Mapping

ALIASES = {
    "pan": ("pan", "PAN", "taxpayer_pan"),
    "full_name": ("full_name", "name", "taxpayer_name"),
    "date_of_birth": ("date_of_birth", "dob", "DOB"),
    "email": ("email", "email_id"),
    "mobile": ("mobile", "mobile_number", "phone"),
    "address": ("address", "communication_address"),
    "residential_status": ("residential_status", "residency_status"),
    "bank_account": ("bank_account", "bank_details"),
}

def map_taxpayer_profile(data: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(data, Mapping):
        raise TypeError("data must be a mapping")
    profile = {field: None for field in ALIASES}
    source_fields = {}
    for target, candidates in ALIASES.items():
        for candidate in candidates:
            if candidate in data and data[candidate] not in (None, ""):
                profile[target] = data[candidate]
                source_fields[target] = candidate
                break
    missing = [field for field, value in profile.items() if value is None]
    return {"personal_information": profile, "source_fields": source_fields,
            "missing_fields": missing, "review_required": True,
            "mapping_status": "mapped" if not missing else "incomplete"}
