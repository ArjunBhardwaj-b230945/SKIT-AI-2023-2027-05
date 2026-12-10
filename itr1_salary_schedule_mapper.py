"""Map reviewed salary components into a provisional ITR-1 salary schedule.

This is a draft-preparation helper, not tax advice or a tax calculator.
Unverified values are retained with review flags; missing values stay None.
"""
from typing import Any, Dict, Optional

ALIASES = {
    "basic_salary": ("basic_salary", "basic pay", "basic"),
    " hra": ("hra", "house rent allowance"),
    "special_allowance": ("special_allowance", "special allowance"),
    "other_allowances": ("other_allowances", "other allowances", "allowances"),
    "perquisites": ("perquisites", "value of perquisites"),
    "profits_in_lieu": ("profits_in_lieu", "profits in lieu of salary"),
    "salary_tds": ("salary_tds", "tds_on_salary", "tds u/s 192"),
}


def _find(source: Dict[str, Any], aliases) -> Optional[Any]:
    normalized = {str(k).strip().lower(): v for k, v in source.items()}
    for alias in aliases:
        key = alias.strip().lower()
        if key in normalized:
            return normalized[key]
    return None


def map_salary_schedule(reviewed_form16: Dict[str, Any]) -> Dict[str, Any]:
    """Return a provisional salary schedule with per-field review metadata."""
    schedule = {}
    for field, aliases in ALIASES.items():
        value = _find(reviewed_form16, aliases)
        if field == " hra":
            field = "hra"
        schedule[field] = {
            "value": value,
            "source": "Form 16",
            "status": "provided_for_review" if value is not None else "missing",
            "review_required": True,
        }
    return {
        "schedule_name": "Salary",
        "schedule_status": "provisional",
        "fields": schedule,
        "notice": "Verify exemptions, taxable treatment and source figures before use.",
    }
