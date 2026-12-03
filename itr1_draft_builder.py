"""Assemble mapped values into a provisional ITR-1 draft and review checklist."""
def _set_path(target, dotted_path, value):
    parts = dotted_path.split(".")
    current = target
    for part in parts[:-1]:
        current = current.setdefault(part, {})
    current[parts[-1]] = value

def build_itr1_draft(mapped_data):
    if not isinstance(mapped_data, dict):
        raise TypeError("mapped_data must be a dictionary")
    mapped_fields = mapped_data.get("mapped_fields", {})
    if not isinstance(mapped_fields, dict):
        raise ValueError("mapped_fields must be a dictionary")
    form = {"form": "ITR-1", "draft_status": "draft_not_filed",
            "assessment_year": mapped_data.get("assessment_year"),
            "personal_information": {}, "income_from_salary": {}, "taxes_paid": {}}
    for path, record in mapped_fields.items():
        if not isinstance(record, dict) or "value" not in record:
            raise ValueError(f"Invalid mapped field record for {path}")
        _set_path(form, path, record)
    missing = list(mapped_data.get("missing_fields", []))
    review = list(mapped_data.get("fields_requiring_review", []))
    checklist = ([{"item": f"Provide missing value: {name}", "status": "pending"} for name in missing] +
                 [{"item": f"Review extracted value: {name}", "status": "pending"} for name in review])
    if not checklist:
        checklist.append({"item": "Review all mapped values and supporting documents", "status": "pending"})
    return {"draft_type": "provisional_itr1_draft", "form": form, "review_checklist": checklist,
            "missing_fields": missing, "fields_requiring_review": review,
            "tax_calculation_performed": False, "tax_correctness_verified": False,
            "filing_performed": False,
            "next_step": "Complete manual review and separately verify ITR-1 eligibility before tax calculation or filing."}
