from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from controllers.itr_pipeline import (
    build_pipeline_draft_download,
    delete_pipeline_session,
    delete_user_document,
    get_pipeline_session_status,
    get_user_document,
    list_user_documents,
    list_user_pipeline_sessions,
    resume_itr_pipeline_session,
    run_itr_pipeline_session,
    store_parsed_document,
    validate_cbdt_rules,
)
from database import get_db
from middleware.auth import get_current_user
from schemas.itr_pipeline import (
    CBDTValidationRequest,
    CBDTValidationResponse,
    DocumentListResponse,
    DocumentUploadCreate,
    DocumentUploadResponse,
    ITRPipelineGenerateRequest,
    ITRPipelineResponse,
    ITRPipelineResumeRequest,
)

router = APIRouter(tags=["Document Parsing & ITR Pipeline"])


@router.post(
    "/documents",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Store parsed tax document (Form 16 / 26AS / AIS)",
    description="Persist extracted metadata and structured JSON from parsed Form 16, Form 26AS, or AIS documents.",
)
def upload_parsed_document(
    request: DocumentUploadCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Store parsed document output linked to the authenticated user."""
    return store_parsed_document(db=db, user_id=current_user["id"], payload=request)


@router.get(
    "/documents",
    response_model=DocumentListResponse,
    summary="List uploaded tax documents",
    description="Retrieve all parsed tax documents uploaded by the authenticated user.",
)
def get_documents(
    document_type: str | None = Query(default=None, description="Filter by document type (form16, form26as, ais)"),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch user's parsed tax documents."""
    return list_user_documents(db=db, user_id=current_user["id"], document_type=document_type)


@router.get(
    "/documents/{doc_id}",
    response_model=DocumentUploadResponse,
    summary="Get a specific parsed document",
)
def get_document(
    doc_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve a single parsed document by ID."""
    return get_user_document(db=db, doc_id=doc_id, user_id=current_user["id"])


@router.delete(
    "/documents/{doc_id}",
    summary="Delete a parsed document",
)
def remove_document(
    doc_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a stored parsed document."""
    return delete_user_document(db=db, doc_id=doc_id, user_id=current_user["id"])


@router.post(
    "/itr/validate-cbdt",
    response_model=CBDTValidationResponse,
    status_code=status.HTTP_200_OK,
    summary="Validate ITR-1 fields against CBDT rules",
    description="Run deterministic Category A blocking and warning validations before ITR generation.",
)
def validate_cbdt(
    request: CBDTValidationRequest,
    _: dict = Depends(get_current_user),
):
    """Run deterministic CBDT compliance checks."""
    return validate_cbdt_rules(request)


@router.post(
    "/itr/pipeline/generate",
    response_model=ITRPipelineResponse,
    status_code=status.HTTP_200_OK,
    summary="Run stateful ITR-1 generation pipeline",
    description="Executes cross-validation, tax computation, ITR-1 field mapping, and CBDT compliance checks.",
)
def generate_itr_pipeline(
    request: ITRPipelineGenerateRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Start ITR generation workflow and return mapped ITR-1 draft or interrupt prompt."""
    return run_itr_pipeline_session(db=db, user_id=current_user["id"], payload=request)


@router.post(
    "/itr/pipeline/resume",
    response_model=ITRPipelineResponse,
    status_code=status.HTTP_200_OK,
    summary="Resume an interrupted ITR-1 pipeline",
    description="Applies user corrections for PAN mismatch or CBDT Category A errors and completes ITR-1 generation.",
)
def resume_itr_pipeline(
    request: ITRPipelineResumeRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Resume interrupted ITR pipeline session."""
    return resume_itr_pipeline_session(db=db, user_id=current_user["id"], payload=request)


@router.get(
    "/itr/pipeline/sessions",
    summary="List all ITR pipeline sessions for user",
    description="Returns chronological list of ITR-1 draft generation sessions with status and draft availability.",
)
def get_all_itr_pipeline_sessions(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List user's ITR generation pipeline runs."""
    return list_user_pipeline_sessions(db=db, user_id=current_user["id"])


@router.get(
    "/itr/pipeline/sessions/{thread_id}",
    response_model=ITRPipelineResponse,
    summary="Get ITR pipeline session status",
)
def get_itr_pipeline_session(
    thread_id: str,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve persisted state of an ITR generation session."""
    return get_pipeline_session_status(db=db, thread_id=thread_id, user_id=current_user["id"])


@router.get(
    "/itr/pipeline/sessions/{thread_id}/download",
    summary="Download generated ITR-1 draft document (PDF or JSON)",
    description="Authenticated binary download returning the ITR-1 draft return summary as PDF or JSON.",
)
def download_itr_draft(
    thread_id: str,
    format: str = Query(default="pdf", description="Download format: 'pdf' or 'json'"),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Stream generated ITR-1 draft document for the authenticated user."""
    content, media_type, filename = build_pipeline_draft_download(
        db=db,
        thread_id=thread_id,
        user_id=current_user["id"],
        file_format=format,
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.delete(
    "/itr/pipeline/sessions/{thread_id}",
    summary="Delete an ITR pipeline session",
    description="Safely remove a draft ITR pipeline session owned by the authenticated user.",
)
def remove_itr_pipeline_session(
    thread_id: str,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete an ITR pipeline draft session."""
    return delete_pipeline_session(db=db, thread_id=thread_id, user_id=current_user["id"])
