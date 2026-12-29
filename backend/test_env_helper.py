"""
Isolated Phase E Runtime Testing Helper.
Provisions or resets a completely isolated local SQLite test database
(never touching shared Supabase PostgreSQL) with a disposable test user
and synthetic tax/ITR records for frontend runtime integration tests.

Usage:
    cd backend
    python test_env_helper.py seed
    # Run isolated test server:
    # $env:DATABASE_URL="sqlite:///./test_runtime.db"; uvicorn main:app --port 8001
    python test_env_helper.py reset
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

_BACKEND_DIR = Path(__file__).resolve().parent
DEFAULT_ISOLATED_TEST_DB_PATH = _BACKEND_DIR / "test_runtime.db"
DEFAULT_ISOLATED_TEST_DB_URL = f"sqlite:///{DEFAULT_ISOLATED_TEST_DB_PATH.as_posix()}"


def _resolve_isolated_sqlite_path(custom_db_url: str | None = None) -> tuple[str, Path]:
    """
    Resolve and validate the isolated SQLite database URL and filesystem path.
    Refuses non-SQLite URLs (including PostgreSQL/Supabase) and in-memory URLs.
    """
    raw_url = (custom_db_url or os.getenv("TEST_RUNTIME_DATABASE_URL") or DEFAULT_ISOLATED_TEST_DB_URL).strip()
    lowered = raw_url.lower()

    if "supabase" in lowered or not lowered.startswith("sqlite:///"):
        raise RuntimeError(
            f"Refusing to operate on non-SQLite/shared database '{raw_url}'. "
            "Only isolated file-backed sqlite:/// URLs are allowed in test_env_helper."
        )

    raw_path = raw_url[len("sqlite:///"):]
    if not raw_path or raw_path == ":memory:" or raw_path.startswith("file::memory:"):
        raise RuntimeError("In-memory SQLite URLs are not supported for test_env_helper seed/reset.")

    # Handle leading slash before Windows drive letter (e.g. sqlite:////C:/path/file.db)
    if len(raw_path) >= 3 and raw_path[0] == "/" and raw_path[2] == ":":
        raw_path = raw_path[1:]

    candidate = Path(raw_path)
    resolved_path = candidate.resolve() if candidate.is_absolute() else (_BACKEND_DIR / candidate).resolve()
    normalized_url = f"sqlite:///{resolved_path.as_posix()}"
    return normalized_url, resolved_path


def seed_isolated_test_env(custom_db_url: str | None = None) -> dict[str, str | int]:
    """Create tables and populate synthetic Phase E test user + ITR workflow records."""
    db_url, _ = _resolve_isolated_sqlite_path(custom_db_url)

    if str(_BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(_BACKEND_DIR))

    os.environ["DATABASE_URL"] = db_url
    os.environ.setdefault("JWT_SECRET", "isolated_phase_e_test_secret_123456")

    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from database import Base
    from controllers.auth import hash_password
    from models import (
        AuditLogModel,
        DocumentUploadModel,
        ITRFilingModel,
        ITRPipelineSessionModel,
        TaxProfileModel,
        TaxRecord,
        User,
    )

    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    local_engine = create_engine(db_url, connect_args=connect_args)
    LocalSession = sessionmaker(bind=local_engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=local_engine)
    now = datetime.now(timezone.utc)

    with LocalSession() as db:
        email = "phase_e_tester@taxsathi.test"
        user = db.scalar(select(User).where(User.email == email))
        if not user:
            user = User(
                email=email,
                password=hash_password("TestPass@123"),
                role="user",
                created_at=now,
            )
            db.add(user)
            db.commit()
            db.refresh(user)

        profile = db.scalar(select(TaxProfileModel).where(TaxProfileModel.user_id == user.id))
        if not profile:
            db.add(
                TaxProfileModel(
                    user_id=user.id,
                    assessment_year="2025-26",
                    financial_year="2024-25",
                    pan_number="ABCDE1234F",
                    full_name="Phase E Synthetic User",
                    date_of_birth="1995-05-15",
                    aadhaar_last_four="4321",
                    bank_account_number="123456789012",
                    bank_ifsc="HDFC0001234",
                    salary_income=1200000.0,
                    total_deductions=75000.0,
                    recommended_regime="new",
                    total_tax=82500.0,
                    refund_due=12500.0,
                    created_at=now,
                    updated_at=now,
                )
            )

        record = db.scalar(select(TaxRecord).where(TaxRecord.user_id == user.id))
        if not record:
            db.add(
                TaxRecord(
                    user_id=user.id,
                    pan_number="ABCDE1234F",
                    financial_year="2024-25",
                    assessment_year="2025-26",
                    tax_regime="new",
                    filing_status="computed",
                    gross_total_income=1200000.0,
                    total_deductions=75000.0,
                    taxable_income=1125000.0,
                    total_tax_payable=82500.0,
                    notes="Synthetic Phase E test tax record",
                    created_at=now,
                    updated_at=now,
                )
            )

        doc = db.scalar(select(DocumentUploadModel).where(DocumentUploadModel.user_id == user.id))
        if not doc:
            db.add(
                DocumentUploadModel(
                    user_id=user.id,
                    document_type="form16",
                    file_name="synthetic_form16.pdf",
                    assessment_year="2025-26",
                    financial_year="2024-25",
                    extracted_pan="ABCDE1234F",
                    employer_tan="DELA12345B",
                    gross_amount=1200000.0,
                    tds_amount=95000.0,
                    parse_status="parsed",
                    parsed_payload=json.dumps({"synthetic": True}),
                    created_at=now,
                    updated_at=now,
                )
            )

        pipe = db.scalar(select(ITRPipelineSessionModel).where(ITRPipelineSessionModel.user_id == user.id))
        if not pipe:
            db.add(
                ITRPipelineSessionModel(
                    thread_id="synthetic-thread-phase-e",
                    user_id=user.id,
                    status="complete",
                    interrupted=False,
                    loop_count=0,
                    draft_itr_payload=json.dumps({"form": "ITR-1 (Sahaj)", "assessment_year": "2025-26"}),
                    validation_flags=json.dumps([]),
                    created_at=now,
                    updated_at=now,
                )
            )

        filing = db.scalar(select(ITRFilingModel).where(ITRFilingModel.user_id == user.id))
        if not filing:
            db.add(
                ITRFilingModel(
                    user_id=user.id,
                    acknowledgement_number="ACK202526TEST0001",
                    assessment_year="2025-26",
                    financial_year="2024-25",
                    itr_type="ITR-1",
                    filing_status="submitted",
                    pan_number="ABCDE1234F",
                    gross_total_income=1200000.0,
                    total_deductions=75000.0,
                    taxable_income=1125000.0,
                    total_tax_payable=82500.0,
                    taxes_paid=95000.0,
                    refund_or_payable=12500.0,
                    verification_mode="aadhaar_otp",
                    verification_status="verified",
                    submission_timestamp=now,
                    created_at=now,
                    updated_at=now,
                )
            )

        db.add(
            AuditLogModel(
                user_id=user.id,
                action="TEST_ENV_SEED",
                entity_type="System",
                details="Seeded isolated Phase E test data",
                created_at=now,
            )
        )
        db.commit()
        user_id = user.id

    local_engine.dispose()
    return {
        "database_url": db_url,
        "test_email": email,
        "test_user_id": user_id,
    }


def reset_isolated_test_env(custom_db_url: str | None = None) -> dict[str, str | bool]:
    """Safely wipe the resolved isolated local SQLite test database file."""
    db_url, db_path = _resolve_isolated_sqlite_path(custom_db_url)
    if str(_BACKEND_DIR) in sys.path:
        try:
            from database import engine
            engine.dispose()
        except Exception:
            pass

    removed = False
    if db_path.exists():
        db_path.unlink()
        removed = True
    return {"database_url": db_url, "path": str(db_path), "removed": removed}


if __name__ == "__main__":
    cmd = sys.argv[1].lower() if len(sys.argv) > 1 else "seed"
    if cmd == "seed":
        print(seed_isolated_test_env())
    elif cmd == "reset":
        print(reset_isolated_test_env())
    else:
        print("Usage: python test_env_helper.py [seed|reset]")
        sys.exit(1)
