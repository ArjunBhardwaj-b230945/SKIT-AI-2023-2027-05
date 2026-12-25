"""Structural validation for provisional ITR-1 generation inputs."""
from typing import Any, Mapping

def validate_generation_input(payload: Mapping[str, Any]):
    if not isinstance(payload, Mapping): raise TypeError("payload must be a mapping")
    errors=[]
    for key in ("assessment_year","financial_year"):
        if payload.get(key) in (None, ""):
            errors.append({"field":key,"code":"REQUIRED_FIELD","message":f"{key} is required"})
    taxpayer=payload.get("taxpayer")
    financial=payload.get("financial_data")
    if not isinstance(taxpayer,Mapping):
        errors.append({"field":"taxpayer","code":"INVALID_OBJECT","message":"taxpayer must be an object"}); taxpayer={}
    if not isinstance(financial,Mapping):
        errors.append({"field":"financial_data","code":"INVALID_OBJECT","message":"financial_data must be an object"}); financial={}
    if taxpayer.get("pan") in (None,""):
        errors.append({"field":"taxpayer.pan","code":"REQUIRED_FIELD","message":"PAN is not supplied"})
    for key in ("gross_salary","taxable_salary","salary_tds"):
        if key not in financial or financial[key] is None:
            errors.append({"field":f"financial_data.{key}","code":"MISSING_VALUE","message":f"{key} is not supplied"})
    return {"valid_structure":not errors,"status":"ready_for_mapping" if not errors else "needs_input",
            "errors":errors,"review_required":True,
            "note":"Structural checks only; this does not validate tax correctness or ITR eligibility."}
