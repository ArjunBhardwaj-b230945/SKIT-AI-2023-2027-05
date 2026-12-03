"""Map reviewed tax data into a provisional ITR-1-oriented structure; no tax calculation or filing."""
def _value(field):
    return field.get("value") if isinstance(field, dict) else field

def _status(field):
    return str(field.get("status") or field.get("review_status") or "not_supplied") if isinstance(field, dict) else ("not_supplied" if field is None else "status_not_supplied")

def _source(field):
    return (field.get("source") or field.get("source_reference") or field.get("evidence")) if isinstance(field, dict) else None

def map_tax_data_to_itr1(tax_data):
    if not isinstance(tax_data, dict):
        raise TypeError("tax_data must be a dictionary")
    form16 = tax_data.get("form16") or tax_data.get("form16_data") or {}
    fields = form16.get("fields", {}) if isinstance(form16, dict) else {}
    if not isinstance(fields, dict):
        fields = {}
    mapping = {
        "pan": "personal_information.pan",
        "assessment_year": "personal_information.assessment_year",
        "financial_year": "personal_information.financial_year",
        "gross_salary": "income_from_salary.gross_salary",
        "taxable_salary": "income_from_salary.taxable_salary",
        "salary_tds": "taxes_paid.salary_tds",
    }
    mapped, missing, review = {}, [], []
    for source_name, target_path in mapping.items():
        field = fields.get(source_name)
        value, status = _value(field), _status(field)
        needs_review = status.lower() not in ("verified", "reviewed", "reviewer_verified", "approved")
        mapped[target_path] = {"value": value, "source_status": status, "source_reference": _source(field), "requires_manual_review": needs_review}
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(source_name)
        elif needs_review:
            review.append(source_name)
    return {
        "draft_type": "provisional_itr1_data_mapping", "draft_status": "draft_not_filed",
        "assessment_year": _value(fields.get("assessment_year")), "mapped_fields": mapped,
        "missing_fields": missing, "fields_requiring_review": review,
        "source_references": tax_data.get("source_references", []),
        "tax_calculation_performed": False, "tax_correctness_verified": False, "filing_performed": False,
        "limitations": ["Initial mapping only; not a complete statutory ITR-1 form.",
          "No tax, deduction, rebate, refund, or regime calculations are performed.",
          "Missing values remain null and are not replaced with zero.",
          "ITR-1 eligibility must be checked separately.",
          "Mapped values require user review."]
    }
