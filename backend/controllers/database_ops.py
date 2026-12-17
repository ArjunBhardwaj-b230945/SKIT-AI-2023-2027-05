from typing import Any, Callable
from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from database import check_database_connectivity, engine
from models.user import User
from models.tax_record import TaxRecord
from models.chat import ChatMessageModel
from models.tax_profile import TaxProfileModel
from models.audit_log import AuditLogModel
from models.itr_filing import ITRFilingModel
from models.itr_pipeline import DocumentUploadModel, ITRPipelineSessionModel

EXPECTED_HEAD_REVISION = "005_add_itr_pipeline_docs"
EXPECTED_TABLES = [
    "users",
    "tax_records",
    "chat_messages",
    "tax_profiles",
    "audit_logs",
    "itr_filings",
    "document_uploads",
    "itr_pipeline_sessions",
]


def get_detailed_database_health(db: Session) -> dict[str, Any]:
    """
    Produce comprehensive database subsystem telemetry:
    - Connection connectivity and ping latency (ms)
    - Active connection pool allocations
    - Row counts across all primary application entity tables
    """
    connectivity = check_database_connectivity()

    table_counts: dict[str, int] = {}
    model_map = [
        ("users", User),
        ("tax_records", TaxRecord),
        ("chat_messages", ChatMessageModel),
        ("tax_profiles", TaxProfileModel),
        ("audit_logs", AuditLogModel),
        ("itr_filings", ITRFilingModel),
        ("document_uploads", DocumentUploadModel),
        ("itr_pipeline_sessions", ITRPipelineSessionModel),
    ]
    for table_name, model_cls in model_map:
        try:
            table_counts[table_name] = db.scalar(select(func.count(model_cls.id))) or 0
        except Exception:
            # Table not yet migrated in target DB
            continue

    return {
        "status": "healthy" if connectivity.get("status") == "connected" else "unhealthy",
        "database": connectivity.get("status", "unknown"),
        "driver": connectivity.get("driver"),
        "latency_ms": connectivity.get("latency_ms"),
        "pool": connectivity.get("pool"),
        "table_counts": table_counts,
    }


def execute_transaction_safely(
    db: Session,
    operation: Callable[[Session], Any],
) -> Any:
    """
    Execute an atomic database operation with standardized transaction error handling.
    Automatically rolls back on any operational failure.
    """
    try:
        result = operation(db)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def verify_user_cascade_status(db: Session, user_id: int) -> dict[str, int]:
    """
    Diagnostic helper to count all dependent records linked to a specific user.
    Confirms foreign key mapping prior to cascade deletions.
    """
    return {
        "tax_records_count": db.scalar(
            select(func.count(TaxRecord.id)).where(TaxRecord.user_id == user_id)
        ) or 0,
        "chat_messages_count": db.scalar(
            select(func.count(ChatMessageModel.id)).where(ChatMessageModel.user_id == user_id)
        ) or 0,
        "tax_profiles_count": db.scalar(
            select(func.count(TaxProfileModel.id)).where(TaxProfileModel.user_id == user_id)
        ) or 0,
        "audit_logs_count": db.scalar(
            select(func.count(AuditLogModel.id)).where(AuditLogModel.user_id == user_id)
        ) or 0,
    }


def get_schema_migration_status(db: Session) -> dict[str, Any]:
    """
    Inspect the live database for expected tables and current Alembic revision.
    Helps detect pending migrations (e.g. missing itr_filings) before runtime errors occur.
    """
    try:
        bind = db.get_bind()
        inspector = inspect(bind)
        all_tables = set(inspector.get_table_names())
        db_connected = True
    except Exception:
        return {
            "database_connected": False,
            "alembic_version_table_exists": False,
            "current_alembic_revision": None,
            "expected_head_revision": EXPECTED_HEAD_REVISION,
            "migrations_up_to_date": False,
            "existing_tables": [],
            "missing_tables": list(EXPECTED_TABLES),
        }

    alembic_exists = "alembic_version" in all_tables
    current_rev: str | None = None
    if alembic_exists:
        try:
            current_rev = db.scalar(text("SELECT version_num FROM alembic_version LIMIT 1"))
        except Exception:
            current_rev = None

    existing = [t for t in EXPECTED_TABLES if t in all_tables]
    missing = [t for t in EXPECTED_TABLES if t not in all_tables]

    return {
        "database_connected": db_connected,
        "alembic_version_table_exists": alembic_exists,
        "current_alembic_revision": current_rev,
        "expected_head_revision": EXPECTED_HEAD_REVISION,
        "migrations_up_to_date": (len(missing) == 0) and (
            current_rev == EXPECTED_HEAD_REVISION or not alembic_exists
        ),
        "existing_tables": existing,
        "missing_tables": missing,
    }
