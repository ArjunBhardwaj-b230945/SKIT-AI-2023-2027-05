"""Validate readiness of reviewed TaxSathi data for draft mapping. No tax correctness is asserted."""
import argparse, json
from pathlib import Path

def _value(field):
    return field.get("value") if isinstance(field, dict) else field

def _status(field):
    return str(field.get("status") or field.get("review_status") or "").lower() if isinstance(field, dict) else ""

def validate_handoff(data):
    if not isinstance(data, dict):
        raise TypeError("Input must be a JSON object")
    form16 = data.get("form16") or data.get("form16_data") or {}
    fields = form16.get("fields", {}) if isinstance(form16, dict) else {}
    if not isinstance(fields, dict):
        fields = {}
    required = ("pan", "assessment_year", "gross_salary")
    checks, blockers, review = [], [], []
    for name in required:
        field = fields.get(name)
        value = _value(field)
        present = value is not None and str(value).strip() != ""
        status = _status(field)
        checks.append({"field": name, "present": present, "status": status or ("status_not_supplied" if present else "missing")})
        if not present:
            blockers.append(f"Missing required-for-review field: {name}")
        elif status not in ("verified", "reviewed", "reviewer_verified", "approved"):
            review.append(f"Field requires review or has no verified status: {name}")
    consistency = data.get("consistency_report") or data.get("cross_document_consistency") or {}
    cstatus = str(consistency.get("status") or consistency.get("review_status") or "").lower() if isinstance(consistency, dict) else ""
    if cstatus in ("difference_found", "review_required", "mismatch"):
        review.append(f"Cross-document consistency status requires attention: {cstatus}")
    elif not consistency:
        review.append("Cross-document consistency report was not supplied.")
    warnings = data.get("warnings", [])
    if not isinstance(warnings, list):
        warnings = [str(warnings)]
    review.extend(f"Existing warning: {w}" for w in warnings)
    ready = not blockers
    return {
        "report_type": "tax_data_handoff_readiness",
        "ready_for_draft_mapping": ready,
        "readiness_status": "blocked" if not ready else ("ready_with_review_items" if review else "ready"),
        "required_field_checks": checks, "blockers": blockers, "review_items": review,
        "source_references": data.get("source_references", []),
        "tax_correctness_verified": False,
        "note": "Checks workflow readiness only; does not establish tax correctness or approve filing."
    }

def main():
    p = argparse.ArgumentParser()
    p.add_argument("input_json")
    p.add_argument("-o", "--output", default="tax_data_handoff_report.json")
    a = p.parse_args()
    result = validate_handoff(json.loads(Path(a.input_json).read_text(encoding="utf-8")))
    Path(a.output).write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(result["readiness_status"], "->", a.output)

if __name__ == "__main__":
    main()
