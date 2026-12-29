from datetime import datetime, timezone
import json
import re
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from controllers.pdf_generator import generate_itr_draft_pdf
from controllers.tax_computation import compute_new_regime, compute_old_regime
from models.itr_pipeline import DocumentUploadModel, ITRPipelineSessionModel
from schemas.itr_pipeline import (
    CBDTValidationRequest,
    DocumentUploadCreate,
    ITRPipelineGenerateRequest,
    ITRPipelineResumeRequest,
)
from schemas.tax_computation import (
    ChapterVIADeductionsInput,
    OtherSourcesIncomeInput,
    SalaryIncomeInput,
    TaxesPaidInput,
    TaxComputationRequest,
)

PAN_PATTERN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
IFSC_PATTERN = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
MAX_PIPELINE_LOOPS = 3


# ==============================================================================
# DOCUMENT UPLOAD & PARSED DATA PERSISTENCE
# ==============================================================================

def serialize_document(doc: DocumentUploadModel) -> dict[str, Any]:
    """Serialize a DocumentUploadModel instance to a dictionary."""
    return {
        "id": doc.id,
        "user_id": doc.user_id,
        "document_type": doc.document_type,
        "file_name": doc.file_name,
        "assessment_year": doc.assessment_year,
        "financial_year": doc.financial_year,
        "extracted_pan": doc.extracted_pan,
        "employer_tan": doc.employer_tan,
        "gross_amount": doc.gross_amount,
        "tds_amount": doc.tds_amount,
        "parse_status": doc.parse_status,
        "parsed_payload": doc.get_parsed_dict(),
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
    }


def store_parsed_document(
    db: Session,
    user_id: int,
    payload: DocumentUploadCreate,
) -> dict[str, Any]:
    """Persist an extracted tax document (Form 16 / 26AS / AIS) to the database."""
    now = datetime.now(timezone.utc)
    doc = DocumentUploadModel(
        user_id=user_id,
        document_type=payload.document_type,
        file_name=payload.file_name.strip(),
        assessment_year=payload.assessment_year.strip(),
        financial_year=payload.financial_year.strip(),
        extracted_pan=payload.extracted_pan.strip().upper() if payload.extracted_pan else None,
        employer_tan=payload.employer_tan.strip().upper() if payload.employer_tan else None,
        gross_amount=float(payload.gross_amount),
        tds_amount=float(payload.tds_amount),
        parse_status="parsed",
        parsed_payload=json.dumps(payload.parsed_payload) if payload.parsed_payload is not None else None,
        created_at=now,
        updated_at=now,
    )

    db.add(doc)
    db.commit()
    db.refresh(doc)
    return serialize_document(doc)


def list_user_documents(
    db: Session,
    user_id: int,
    document_type: str | None = None,
) -> dict[str, Any]:
    """List parsed documents uploaded by the authenticated user."""
    query = select(DocumentUploadModel).where(DocumentUploadModel.user_id == user_id)
    if document_type:
        query = query.where(DocumentUploadModel.document_type == document_type.strip().lower())

    docs = db.scalars(query.order_by(desc(DocumentUploadModel.created_at))).all()
    return {
        "total": len(docs),
        "documents": [serialize_document(d) for d in docs],
    }


def get_user_document(
    db: Session,
    doc_id: int,
    user_id: int,
) -> dict[str, Any]:
    """Fetch a single stored document, enforcing user ownership."""
    doc = db.get(DocumentUploadModel, doc_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document with ID {doc_id} not found",
        )
    if doc.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this document",
        )
    return serialize_document(doc)


def delete_user_document(
    db: Session,
    doc_id: int,
    user_id: int,
) -> dict[str, Any]:
    """Remove a stored document record."""
    doc = db.get(DocumentUploadModel, doc_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document with ID {doc_id} not found",
        )
    if doc.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to delete this document",
        )
    db.delete(doc)
    db.commit()
    return {"message": "Document deleted successfully", "id": doc_id}


# ==============================================================================
# CBDT ITR-1 VALIDATION RULES ENGINE
# ==============================================================================

def validate_cbdt_rules(req: CBDTValidationRequest) -> dict[str, Any]:
    """
    Validate taxpayer and computation fields against deterministic CBDT ITR-1 rules.
    Separates Category A blocking errors ('error') from advisory checks ('warning').
    """
    flags: list[dict[str, str]] = []

    clean_pan = req.pan.strip().upper()
    if not PAN_PATTERN.match(clean_pan):
        flags.append({
            "stage": "itr_validation",
            "field": "part_a.pan",
            "issue": f"Invalid PAN format '{req.pan}'. Expected 10-character pattern AAAAA9999A.",
            "severity": "error",
        })

    clean_ifsc = req.bank_ifsc.strip().upper()
    if not IFSC_PATTERN.match(clean_ifsc):
        flags.append({
            "stage": "itr_validation",
            "field": "part_d.bank_ifsc",
            "issue": f"Invalid bank IFSC code '{req.bank_ifsc}'. Expected 11-character format like HDFC0001234.",
            "severity": "error",
        })

    if len(req.bank_account_number.strip()) < 6:
        flags.append({
            "stage": "itr_validation",
            "field": "part_d.bank_account_number",
            "issue": "Bank account number must contain at least 6 characters for refund credit.",
            "severity": "error",
        })

    if req.aadhaar_number is not None:
        digits_only = re.sub(r"\D", "", req.aadhaar_number)
        if len(digits_only) not in (4, 12):
            flags.append({
                "stage": "itr_validation",
                "field": "part_a.aadhaar_number",
                "issue": "Aadhaar must be either full 12 digits or masked last 4 digits.",
                "severity": "error",
            })

    # ITR-1 (Sahaj) statutory eligibility ceiling: ₹50,00,000
    if req.gross_total_income > 5000000.0:
        flags.append({
            "stage": "itr_validation",
            "field": "part_b.gross_total_income",
            "issue": "Total income exceeds ₹50,00,000 limit for ITR-1 (Sahaj). Taxpayer must file ITR-2.",
            "severity": "error",
        })

    if req.tds_claimed > req.tds_in_26as + 10.0:
        flags.append({
            "stage": "itr_validation",
            "field": "schedule_tds.tds_claimed",
            "issue": (
                f"TDS claimed (₹{req.tds_claimed:,.2f}) exceeds Form 26AS credit "
                f"(₹{req.tds_in_26as:,.2f})."
            ),
            "severity": "warning",
        })

    if req.regime == "old":
        if req.deduction_80c > 150000.0:
            flags.append({
                "stage": "itr_validation",
                "field": "part_c.section_80c",
                "issue": "Section 80C deduction exceeds statutory cap of ₹1,50,000 and will be capped.",
                "severity": "warning",
            })
        if req.deduction_80ccd_1b > 50000.0:
            flags.append({
                "stage": "itr_validation",
                "field": "part_c.section_80ccd_1b",
                "issue": "Section 80CCD(1B) NPS deduction exceeds statutory cap of ₹50,000.",
                "severity": "warning",
            })
    elif req.total_deductions_via > 0:
        flags.append({
            "stage": "itr_validation",
            "field": "part_c.chapter_via",
            "issue": "Chapter VI-A deductions (80C/80D) are ignored under the New Tax Regime (115BAC).",
            "severity": "info",
        })

    blocking_count = sum(1 for f in flags if f["severity"] == "error")
    warning_count = sum(1 for f in flags if f["severity"] == "warning")
    is_valid = blocking_count == 0

    summary = (
        "All CBDT Category A validation checks passed. Eligible to generate ITR-1."
        if is_valid
        else f"CBDT validation failed with {blocking_count} blocking error(s). Please correct highlighted fields."
    )

    return {
        "valid": is_valid,
        "category_a_blocking_count": blocking_count,
        "warning_count": warning_count,
        "flags": flags,
        "summary": summary,
    }


# ==============================================================================
# ITR GENERATION PIPELINE ORCHESTRATION (CROSS-VALIDATION -> TAX -> MAP -> CBDT)
# ==============================================================================

def _execute_itr_workflow(
    payload: ITRPipelineGenerateRequest,
    thread_id: str,
    loop_count: int,
) -> dict[str, Any]:
    """
    Run deterministic stages of the ITR generation pipeline:
    1. Cross-validate Form 16 list vs Form 26AS & User PAN (interrupt on mismatch).
    2. Compute tax according to user's selected regime.
    3. Map fields to ITR-1 Part A / B / C / D structure.
    4. Run CBDT rules check (interrupt on Category A blocking errors if within max_loops).
    """
    user_pan = payload.user_input.pan.strip().upper()
    f26_pan = payload.form26as.pan.strip().upper()

    # Stage 1: Cross-validation (PAN match across Form 16, Form 26AS, User Input)
    for idx, f16 in enumerate(payload.form16_list):
        f16_pan = f16.employee_pan.strip().upper()
        if f16_pan != f26_pan or f16_pan != user_pan:
            msg = (
                f"PAN Mismatch Detected (Form 16 #{idx + 1}: {f16_pan}, "
                f"Form 26AS: {f26_pan}, Profile: {user_pan}). "
                f"Please upload/provide corrected PAN details to resume."
            )
            return {
                "thread_id": thread_id,
                "status": "interrupted",
                "interrupted": True,
                "interrupt_node": "cross_validation",
                "interrupt_message": msg,
                "draft_itr1": None,
                "flags": [{
                    "stage": "reconciliation",
                    "field": "form16.employee_pan",
                    "issue": msg,
                    "severity": "error",
                }],
                "blocking_errors": [{
                    "stage": "reconciliation",
                    "field": "form16.employee_pan",
                    "issue": msg,
                    "severity": "error",
                }],
                "errors": [msg],
                "cbdt_error_summary": msg,
                "loop_count": loop_count,
            }

    # Aggregate multi-employer Form 16 totals
    total_gross_salary = sum(f.gross_salary for f in payload.form16_list)
    total_hra_exempt = sum(f.hra_exempt_10_13a for f in payload.form16_list)
    total_prof_tax = sum(f.professional_tax_16_iii for f in payload.form16_list)
    total_80c = sum(f.deduction_80c for f in payload.form16_list)
    total_80ccd1b = sum(f.deduction_80ccd_1b for f in payload.form16_list)
    total_80d = sum(f.deduction_80d for f in payload.form16_list)
    total_f16_tds = sum(f.tds_deducted for f in payload.form16_list)

    comp_req = TaxComputationRequest(
        assessment_year=payload.user_input.assessment_year,
        financial_year=payload.user_input.financial_year,
        salary=SalaryIncomeInput(
            gross_salary=total_gross_salary,
            hra_received=total_hra_exempt,
            actual_rent_paid=total_hra_exempt,
            professional_tax=total_prof_tax,
        ),
        other_sources=OtherSourcesIncomeInput(
            other_income=payload.user_input.other_income,
        ),
        deductions=ChapterVIADeductionsInput(
            section_80c=total_80c,
            section_80ccd_1b=total_80ccd1b,
            section_80d_self_family=total_80d,
        ),
        taxes_paid=TaxesPaidInput(
            tds_salary=payload.form26as.total_tds_deposited,
            advance_tax=payload.form26as.advance_tax_paid,
            self_assessment_tax=payload.form26as.self_assessment_tax_paid,
        ),
    )

    regime_res = (
        compute_new_regime(comp_req)
        if payload.user_input.regime == "new"
        else compute_old_regime(comp_req)
    )

    # Stage 2: ITR-1 Field Mapper (Part A, Part B, Part C, Part D)
    draft_itr1 = {
        "form": "ITR-1 (Sahaj)",
        "assessment_year": payload.user_input.assessment_year,
        "part_a_general": {
            "full_name": payload.user_input.full_name,
            "pan": user_pan,
            "date_of_birth": payload.user_input.date_of_birth,
            "regime_opted": payload.user_input.regime,
        },
        "part_b_gross_total_income": {
            "b1_gross_salary": round(total_gross_salary, 2),
            "b2_allowances_exempt_10": round(regime_res.hra_exemption, 2),
            "b4_standard_deduction_16_ia": regime_res.standard_deduction,
            "b5_income_other_sources": round(payload.user_input.other_income, 2),
            "b_gross_total_income": regime_res.gross_total_income,
        },
        "part_c_deductions_and_taxable_income": {
            "c1_section_80c": round(total_80c, 2) if payload.user_input.regime == "old" else 0.0,
            "c2_section_80ccd_1b": round(total_80ccd1b, 2) if payload.user_input.regime == "old" else 0.0,
            "c3_section_80d": round(total_80d, 2) if payload.user_input.regime == "old" else 0.0,
            "c19_total_deductions": regime_res.total_deductions_chapter_via,
            "c20_total_taxable_income": regime_res.net_taxable_income,
        },
        "part_d_tax_computation": {
            "d1_tax_on_total_income": regime_res.gross_tax_liability,
            "d2_rebate_87a": regime_res.rebate_87a,
            "d3_marginal_relief": regime_res.marginal_relief,
            "d4_health_education_cess": regime_res.health_and_education_cess,
            "d5_total_tax_payable": regime_res.total_tax_payable,
            "d10_total_taxes_paid": regime_res.total_taxes_paid,
            "d13_refund_due": regime_res.balance_payable_or_refund if regime_res.is_refund else 0.0,
            "d14_balance_tax_payable": 0.0 if regime_res.is_refund else regime_res.balance_payable_or_refund,
            "bank_account_number": payload.user_input.bank_account_number,
            "bank_ifsc": payload.user_input.bank_ifsc.strip().upper(),
        },
    }

    # Stage 3: CBDT Validation
    cbdt_req = CBDTValidationRequest(
        pan=user_pan,
        aadhaar_number=payload.user_input.aadhaar_number,
        bank_account_number=payload.user_input.bank_account_number,
        bank_ifsc=payload.user_input.bank_ifsc,
        gross_total_income=regime_res.gross_total_income,
        total_deductions_via=total_80c + total_80ccd1b + total_80d,
        deduction_80c=total_80c,
        deduction_80ccd_1b=total_80ccd1b,
        deduction_80d=total_80d,
        regime=payload.user_input.regime,
        tds_claimed=total_f16_tds,
        tds_in_26as=payload.form26as.total_tds_deposited,
    )
    cbdt_result = validate_cbdt_rules(cbdt_req)
    flags = cbdt_result["flags"]
    blocking = [f for f in flags if f["severity"] == "error"]

    if blocking:
        summary_msg = "; ".join(f["issue"] for f in blocking)
        if loop_count < MAX_PIPELINE_LOOPS:
            return {
                "thread_id": thread_id,
                "status": "interrupted",
                "interrupted": True,
                "interrupt_node": "cbdt_validation",
                "interrupt_message": summary_msg,
                "draft_itr1": draft_itr1,
                "flags": flags,
                "blocking_errors": blocking,
                "errors": [summary_msg],
                "cbdt_error_summary": summary_msg,
                "loop_count": loop_count,
            }
        return {
            "thread_id": thread_id,
            "status": "incomplete",
            "interrupted": False,
            "interrupt_node": None,
            "interrupt_message": None,
            "draft_itr1": draft_itr1,
            "flags": flags,
            "blocking_errors": blocking,
            "errors": [summary_msg],
            "cbdt_error_summary": summary_msg,
            "loop_count": loop_count,
        }

    return {
        "thread_id": thread_id,
        "status": "complete",
        "interrupted": False,
        "interrupt_node": None,
        "interrupt_message": None,
        "draft_itr1": draft_itr1,
        "flags": flags,
        "blocking_errors": [],
        "errors": [],
        "cbdt_error_summary": None,
        "loop_count": loop_count,
    }


def run_itr_pipeline_session(
    db: Session,
    user_id: int,
    payload: ITRPipelineGenerateRequest,
) -> dict[str, Any]:
    """Start a stateful ITR generation pipeline run and persist its session to PostgreSQL."""
    thread_id = payload.thread_id or str(uuid.uuid4())
    result = _execute_itr_workflow(payload, thread_id=thread_id, loop_count=0)

    now = datetime.now(timezone.utc)
    session_row = ITRPipelineSessionModel(
        thread_id=thread_id,
        user_id=user_id,
        status=result["status"],
        interrupted=result["interrupted"],
        interrupt_node=result["interrupt_node"],
        interrupt_message=result["interrupt_message"],
        loop_count=result["loop_count"],
        input_payload=payload.model_dump_json(),
        draft_itr_payload=json.dumps(result["draft_itr1"]) if result["draft_itr1"] else None,
        validation_flags=json.dumps(result["flags"]),
        created_at=now,
        updated_at=now,
    )
    db.add(session_row)
    db.commit()
    return result


def resume_itr_pipeline_session(
    db: Session,
    user_id: int,
    payload: ITRPipelineResumeRequest,
) -> dict[str, Any]:
    """Resume an interrupted ITR pipeline session with user-corrected documents or fields."""
    session_row = db.scalar(
        select(ITRPipelineSessionModel).where(
            ITRPipelineSessionModel.thread_id == payload.thread_id,
            ITRPipelineSessionModel.user_id == user_id,
        )
    )
    if not session_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"ITR pipeline session '{payload.thread_id}' not found",
        )

    stored_input = json.loads(session_row.input_payload) if session_row.input_payload else {}
    if payload.form16_list is not None:
        stored_input["form16_list"] = [f.model_dump() for f in payload.form16_list]
    if payload.form26as is not None:
        stored_input["form26as"] = payload.form26as.model_dump()
    if payload.user_input is not None:
        stored_input["user_input"] = payload.user_input.model_dump()
    if payload.filing_date_str is not None:
        stored_input["filing_date_str"] = payload.filing_date_str

    rebuilt_req = ITRPipelineGenerateRequest(**stored_input)
    new_loop_count = session_row.loop_count + 1
    result = _execute_itr_workflow(rebuilt_req, thread_id=session_row.thread_id, loop_count=new_loop_count)

    session_row.status = result["status"]
    session_row.interrupted = result["interrupted"]
    session_row.interrupt_node = result["interrupt_node"]
    session_row.interrupt_message = result["interrupt_message"]
    session_row.loop_count = result["loop_count"]
    session_row.input_payload = rebuilt_req.model_dump_json()
    session_row.draft_itr_payload = json.dumps(result["draft_itr1"]) if result["draft_itr1"] else None
    session_row.validation_flags = json.dumps(result["flags"])
    session_row.updated_at = datetime.now(timezone.utc)

    db.commit()
    return result


def get_pipeline_session_status(
    db: Session,
    thread_id: str,
    user_id: int,
) -> dict[str, Any]:
    """Retrieve the persisted state of an ITR pipeline thread."""
    row = db.scalar(
        select(ITRPipelineSessionModel).where(
            ITRPipelineSessionModel.thread_id == thread_id,
            ITRPipelineSessionModel.user_id == user_id,
        )
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"ITR pipeline session '{thread_id}' not found",
        )

    flags = json.loads(row.validation_flags) if row.validation_flags else []
    blocking = [f for f in flags if f.get("severity") == "error"]
    return {
        "thread_id": row.thread_id,
        "status": row.status,
        "interrupted": bool(row.interrupted),
        "interrupt_node": row.interrupt_node,
        "interrupt_message": row.interrupt_message,
        "draft_itr1": json.loads(row.draft_itr_payload) if row.draft_itr_payload else None,
        "flags": flags,
        "blocking_errors": blocking,
        "errors": [row.interrupt_message] if row.interrupt_message else [],
        "cbdt_error_summary": row.interrupt_message,
        "loop_count": row.loop_count,
    }


def list_user_pipeline_sessions(
    db: Session,
    user_id: int,
) -> list[dict[str, Any]]:
    """List all ITR generation pipeline sessions belonging to the user."""
    rows = db.scalars(
        select(ITRPipelineSessionModel)
        .where(ITRPipelineSessionModel.user_id == user_id)
        .order_by(desc(ITRPipelineSessionModel.updated_at))
    ).all()

    return [
        {
            "thread_id": row.thread_id,
            "status": row.status,
            "interrupted": bool(row.interrupted),
            "interrupt_node": row.interrupt_node,
            "loop_count": row.loop_count,
            "has_draft": bool(row.draft_itr_payload),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
        for row in rows
    ]


def build_pipeline_draft_download(
    db: Session,
    thread_id: str,
    user_id: int,
    file_format: str = "pdf",
) -> tuple[bytes, str, str]:
    """
    Generate downloadable ITR-1 draft payload in PDF or JSON format.
    Returns (content_bytes, media_type, filename).
    """
    session_data = get_pipeline_session_status(db=db, thread_id=thread_id, user_id=user_id)
    draft_itr1 = session_data.get("draft_itr1")

    if not draft_itr1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="ITR draft is not yet available for this session. Resolve any pending interrupts first.",
        )

    fmt = file_format.strip().lower()
    if fmt == "json":
        content = json.dumps(draft_itr1, indent=2).encode("utf-8")
        return content, "application/json", f"ITR1_Draft_{thread_id[:8]}.json"

    if fmt == "pdf":
        pdf_bytes = generate_itr_draft_pdf(thread_id=thread_id, draft_itr1=draft_itr1)
        return pdf_bytes, "application/pdf", f"ITR1_Draft_{thread_id[:8]}.pdf"

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported download format. Allowed values: 'pdf', 'json'.",
    )


def delete_pipeline_session(
    db: Session,
    thread_id: str,
    user_id: int,
) -> dict[str, Any]:
    """Delete an ITR pipeline session belonging to the calling user."""
    row = db.scalar(
        select(ITRPipelineSessionModel).where(
            ITRPipelineSessionModel.thread_id == thread_id,
            ITRPipelineSessionModel.user_id == user_id,
        )
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"ITR pipeline session '{thread_id}' not found",
        )
    db.delete(row)
    db.commit()
    return {"message": "ITR pipeline session deleted successfully", "thread_id": thread_id}
