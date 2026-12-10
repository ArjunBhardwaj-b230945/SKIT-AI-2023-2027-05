"""Structural checks for a provisional ITR-1 draft; no eligibility/tax validation."""
from typing import Any, Dict, List


def validate_draft_sections(draft: Dict[str, Any]) -> Dict[str, Any]:
    issues: List[str] = []
    if not isinstance(draft, dict):
        return {"status": "needs_review", "issues": ["Draft must be a dictionary."], "review_required": True}
    if not draft.get("personal_information"):
        issues.append("Personal information section is missing or empty.")
    if not draft.get("income_details"):
        issues.append("Income details section is missing or empty.")
    if not draft.get("review_checklist"):
        issues.append("Review checklist is missing.")
    for section_name in ("personal_information", "income_details"):
        section = draft.get(section_name)
        if isinstance(section, dict):
            for key, value in section.items():
                if isinstance(value, dict) and "value" in value:
                    amount = value["value"]
                    if isinstance(amount, (int, float)) and amount < 0:
                        issues.append(f"Negative value requires review: {section_name}.{key}.")
                    if value.get("review_required") is not True:
                        issues.append(f"Review flag not set: {section_name}.{key}.")
    return {
        "status": "structure_ready_for_manual_review" if not issues else "needs_review",
        "issues": issues,
        "review_required": True,
        "scope_note": "Structural checks only; does not establish ITR-1 eligibility or tax correctness.",
    }
