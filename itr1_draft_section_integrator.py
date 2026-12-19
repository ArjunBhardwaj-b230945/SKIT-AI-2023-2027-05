"""Integrate mapped data sections into a provisional draft section bundle."""
from copy import deepcopy
from typing import Any, Dict, Mapping

SECTION_NAMES = ("personal_information", "salary_schedule", "deductions", "tax_paid", "other_information")

def integrate_draft_sections(*, taxpayer_profile=None, salary_schedule=None,
                              deductions=None, tax_paid=None, other_information=None) -> Dict[str, Any]:
    supplied = {"personal_information": taxpayer_profile, "salary_schedule": salary_schedule,
                "deductions": deductions, "tax_paid": tax_paid,
                "other_information": other_information}
    sections: Dict[str, Any] = {}
    missing_sections = []
    for name in SECTION_NAMES:
        value = supplied[name]
        if value is None:
            sections[name] = {}
            missing_sections.append(name)
        elif isinstance(value, Mapping):
            sections[name] = deepcopy(dict(value))
        else:
            raise TypeError(f"{name} must be a mapping or None")
    return {"sections": sections, "missing_sections": missing_sections,
            "integration_status": "incomplete" if missing_sections else "sections_integrated",
            "review_required": True, "draft_type": "provisional_itr1",
            "is_final_return": False}
