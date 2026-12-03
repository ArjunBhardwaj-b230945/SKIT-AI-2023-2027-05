from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


class DocumentUploadCreate(BaseModel):
    """Schema to persist a parsed Form 16 / 26AS / AIS tax document."""
    document_type: Literal["form16", "form26as", "ais", "tis"] = Field(
        ...,
        description="Document category",
    )
    file_name: str = Field(..., min_length=1, max_length=255)
    assessment_year: str = Field(..., pattern=r"^\d{4}-\d{2,4}$", examples=["2025-26"])
    financial_year: str = Field(..., pattern=r"^\d{4}-\d{2,4}$", examples=["2024-25"])
    extracted_pan: str | None = Field(default=None, max_length=10)
    employer_tan: str | None = Field(default=None, max_length=10)
    gross_amount: float = Field(default=0.0, ge=0.0)
    tds_amount: float = Field(default=0.0, ge=0.0)
    parsed_payload: dict[str, Any] | None = Field(
        default=None,
        description="Full structured JSON output from OCR/LlamaParse extraction",
    )


class DocumentUploadResponse(BaseModel):
    """Serialized schema for stored parsed tax document."""
    id: int
    user_id: int
    document_type: str
    file_name: str
    assessment_year: str
    financial_year: str
    extracted_pan: str | None
    employer_tan: str | None
    gross_amount: float
    tds_amount: float
    parse_status: str
    parsed_payload: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentListResponse(BaseModel):
    """Paginated list of user documents."""
    total: int
    documents: list[DocumentUploadResponse]


class PipelineForm16Input(BaseModel):
    """Structured Form 16 input for the ITR generation pipeline."""
    employee_pan: str = Field(..., min_length=10, max_length=10)
    employer_name: str = Field(default="Employer")
    employer_tan: str = Field(default="")
    gross_salary: float = Field(default=0.0, ge=0.0)
    hra_exempt_10_13a: float = Field(default=0.0, ge=0.0)
    standard_deduction_16_ia: float = Field(default=75000.0, ge=0.0)
    professional_tax_16_iii: float = Field(default=0.0, ge=0.0)
    deduction_80c: float = Field(default=0.0, ge=0.0)
    deduction_80ccd_1b: float = Field(default=0.0, ge=0.0)
    deduction_80d: float = Field(default=0.0, ge=0.0)
    tds_deducted: float = Field(default=0.0, ge=0.0)


class PipelineForm26ASInput(BaseModel):
    """Structured Form 26AS input for cross-validation."""
    pan: str = Field(..., min_length=10, max_length=10)
    total_tds_deposited: float = Field(default=0.0, ge=0.0)
    advance_tax_paid: float = Field(default=0.0, ge=0.0)
    self_assessment_tax_paid: float = Field(default=0.0, ge=0.0)


class PipelineUserInfoInput(BaseModel):
    """Taxpayer personal & bank details required for CBDT ITR-1 validation."""
    full_name: str = Field(..., min_length=2, max_length=100)
    pan: str = Field(..., min_length=10, max_length=10)
    date_of_birth: str = Field(..., description="YYYY-MM-DD or DD/MM/YYYY")
    aadhaar_number: str | None = Field(default=None, description="12-digit Aadhaar or last 4 digits")
    email: str | None = Field(default=None)
    mobile: str | None = Field(default=None)
    bank_account_number: str = Field(..., min_length=6, max_length=30)
    bank_ifsc: str = Field(..., min_length=11, max_length=11)
    regime: Literal["new", "old"] = Field(default="new")
    assessment_year: str = Field(default="2025-26")
    financial_year: str = Field(default="2024-25")
    other_income: float = Field(default=0.0, ge=0.0)
    housing_loan_interest: float = Field(default=0.0, ge=0.0)


class ITRPipelineGenerateRequest(BaseModel):
    """Request body to initiate the stateful ITR generation pipeline."""
    form16_list: list[PipelineForm16Input] = Field(..., min_length=1)
    form26as: PipelineForm26ASInput
    user_input: PipelineUserInfoInput
    filing_date_str: str | None = Field(default=None, description="DD/MM/YYYY")
    thread_id: str | None = Field(default=None)


class ITRPipelineResumeRequest(BaseModel):
    """Request body to resume an interrupted ITR generation pipeline."""
    thread_id: str = Field(..., min_length=1)
    form16_list: list[PipelineForm16Input] | None = None
    form26as: PipelineForm26ASInput | None = None
    user_input: PipelineUserInfoInput | None = None
    filing_date_str: str | None = None


class ITRPipelineValidationFlag(BaseModel):
    """Structured validation flag aligned with tax_schemas.ValidationFlag."""
    stage: str
    field: str
    issue: str
    severity: Literal["info", "warning", "error"]


class ITRPipelineResponse(BaseModel):
    """Response returned by ITR pipeline generate & resume endpoints."""
    thread_id: str
    status: Literal["complete", "incomplete", "interrupted", "error"]
    interrupted: bool = False
    interrupt_node: str | None = None
    interrupt_message: str | None = None
    draft_itr1: dict[str, Any] | None = None
    flags: list[ITRPipelineValidationFlag] = Field(default_factory=list)
    blocking_errors: list[ITRPipelineValidationFlag] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    cbdt_error_summary: str | None = None
    loop_count: int = 0


class CBDTValidationRequest(BaseModel):
    """Direct validation request against deterministic CBDT ITR-1 rules."""
    pan: str = Field(...)
    aadhaar_number: str | None = None
    bank_account_number: str = Field(...)
    bank_ifsc: str = Field(...)
    gross_total_income: float = Field(..., ge=0.0)
    total_deductions_via: float = Field(default=0.0, ge=0.0)
    deduction_80c: float = Field(default=0.0, ge=0.0)
    deduction_80ccd_1b: float = Field(default=0.0, ge=0.0)
    deduction_80d: float = Field(default=0.0, ge=0.0)
    regime: Literal["new", "old"] = "new"
    tds_claimed: float = Field(default=0.0, ge=0.0)
    tds_in_26as: float = Field(default=0.0, ge=0.0)


class CBDTValidationResponse(BaseModel):
    """Structured CBDT compliance validation result."""
    valid: bool
    category_a_blocking_count: int
    warning_count: int
    flags: list[ITRPipelineValidationFlag]
    summary: str
