"""Create a concise manual-review report from provisional draft sections."""
from typing import Any, Dict, List


def build_review_report(draft: Dict[str, Any]) -> Dict[str, Any]:
    pending: List[str] = []
    for section_name in ("personal_information", "income_details"):
        section = draft.get(section_name, {}) if isinstance(draft, dict) else {}
        if not isinstance(section, dict):
            pending.append(f"Check {section_name} section structure.")
            continue
        for key, item in section.items():
            if isinstance(item, dict) and (item.get("value") is None or item.get("review_required", True)):
                pending.append(f"Review {section_name}.{key}.")
    checklist = draft.get("review_checklist", []) if isinstance(draft, dict) else []
    if not checklist:
        pending.append("Add/complete the manual review checklist.")
    return {
        "report_type": "provisional_itr_draft_review",
        "pending_items": pending,
        "pending_count": len(pending),
        "overall_status": "manual_review_pending" if pending else "ready_for_manual_review_signoff",
        "final_signoff": False,
    }
