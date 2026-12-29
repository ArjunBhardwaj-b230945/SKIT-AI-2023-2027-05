import json
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from controllers.pdf_generator import generate_itr_receipt_pdf
from controllers.tax_computation import (
    calculate_and_compare_taxes,
    delete_user_tax_profile,
    get_user_itr_filing_by_id,
    list_user_itr_filings,
    list_user_tax_profiles,
    reconcile_documents,
    store_user_tax_profile,
    submit_final_itr_filing,
)
from database import get_db
from middleware.auth import get_current_user
from schemas.tax_computation import (
    DocumentReconciliationRequest,
    DocumentReconciliationResponse,
    TaxComputationRequest,
    TaxComputationResponse,
    TaxProfileCreate,
    TaxProfileResponse,
)
from schemas.itr_filing import (
    ITRFilingCreate,
    ITRFilingResponse,
)

router = APIRouter(tags=["Tax Computation & ITR Filing Pipeline"])


@router.post(
    "/tax/compute",
    response_model=TaxComputationResponse,
    status_code=status.HTTP_200_OK,
    summary="Compute and compare tax regimes",
    description="Calculates taxes for both Old and New regimes, applies statutory deductions, and returns the optimal choice.",
)
def compute_taxes(
    request: TaxComputationRequest,
    _: dict = Depends(get_current_user),
):
    """Execute dual regime calculation and optimal regime recommendation."""
    return calculate_and_compare_taxes(request)


@router.post(
    "/tax/reconcile-documents",
    response_model=DocumentReconciliationResponse,
    status_code=status.HTTP_200_OK,
    summary="Reconcile Form 16 vs 26AS vs AIS",
    description="Cross-validates TDS credits and PAN consistency across tax documents.",
)
def reconcile_tax_documents(
    request: DocumentReconciliationRequest,
    _: dict = Depends(get_current_user),
):
    """Validate TDS and PAN across Form 16 and 26AS."""
    return reconcile_documents(request)


@router.post(
    "/tax/profiles",
    response_model=TaxProfileResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Save taxpayer profile snapshot",
    description="Stores taxpayer identification, bank info, and verified tax computation summary.",
)
def create_tax_profile(
    request: TaxProfileCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Persist user tax profile to database."""
    return store_user_tax_profile(
        db=db,
        user_id=current_user["id"],
        payload=request,
    )


@router.get(
    "/tax/profiles",
    response_model=list[TaxProfileResponse],
    summary="List saved taxpayer profiles",
    description="Retrieve all saved taxpayer profiles for the authenticated user.",
)
def get_tax_profiles(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve saved tax profiles for user."""
    return list_user_tax_profiles(
        db=db,
        user_id=current_user["id"],
    )


@router.delete(
    "/tax/profiles/{profile_id}",
    summary="Delete a saved taxpayer profile",
    description="Remove a saved taxpayer profile owned by the authenticated user.",
)
def remove_tax_profile(
    profile_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a specific taxpayer profile."""
    is_admin = current_user.get("role") == "admin"
    return delete_user_tax_profile(
        db=db,
        profile_id=profile_id,
        user_id=current_user["id"],
        is_admin=is_admin,
    )


@router.post(
    "/itr/submit",
    response_model=ITRFilingResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit and finalize ITR filing",
    description="Persists final ITR filing data and generates an official acknowledgement number.",
)
def submit_itr(
    request: ITRFilingCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Submit finalized ITR to the database."""
    return submit_final_itr_filing(
        db=db,
        user_id=current_user["id"],
        payload=request,
    )


@router.get(
    "/itr/filings",
    response_model=list[ITRFilingResponse],
    summary="List all submitted ITR filings",
    description="Fetch all officially submitted ITR filing records for the current user.",
)
def get_itr_filings(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List submitted ITR records."""
    return list_user_itr_filings(
        db=db,
        user_id=current_user["id"],
    )


@router.get(
    "/itr/filings/{filing_id}",
    response_model=ITRFilingResponse,
    summary="Get a specific submitted ITR filing",
    description="Fetch detailed acknowledgement and tax summary for a single ITR filing by ID.",
)
def get_itr_filing_detail(
    filing_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve a single submitted ITR filing record."""
    is_admin = current_user.get("role") == "admin"
    return get_user_itr_filing_by_id(
        db=db,
        filing_id=filing_id,
        user_id=current_user["id"],
        is_admin=is_admin,
    )


@router.get(
    "/itr/filings/{filing_id}/receipt",
    summary="Download official ITR filing acknowledgement receipt (PDF or JSON)",
    description="Authenticated download of the official ITR-V acknowledgement receipt for a submitted filing.",
)
def download_itr_receipt(
    filing_id: int,
    format: str = Query(default="pdf", description="Download format: 'pdf' or 'json'"),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Stream official ITR acknowledgement receipt document."""
    is_admin = current_user.get("role") == "admin"
    filing = get_user_itr_filing_by_id(
        db=db,
        filing_id=filing_id,
        user_id=current_user["id"],
        is_admin=is_admin,
    )
    ack = filing["acknowledgement_number"]
    fmt = format.strip().lower()

    if fmt == "json":
        return Response(
            content=json.dumps(filing, indent=2).encode("utf-8"),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="ITR_Receipt_{ack}.json"'},
        )

    if fmt == "pdf":
        pdf_bytes = generate_itr_receipt_pdf(filing)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="ITR_Receipt_{ack}.pdf"'},
        )

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported receipt format. Allowed values: 'pdf', 'json'.",
    )
