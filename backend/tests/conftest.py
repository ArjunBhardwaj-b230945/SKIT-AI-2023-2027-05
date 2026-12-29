import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

# Isolate pytest from shared/Supabase DATABASE_URL in backend/.env by default.
_DEFAULT_TEST_DB_PATH = Path(__file__).resolve().parent / ".pytest_isolated.db"
_TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", f"sqlite:///{_DEFAULT_TEST_DB_PATH.as_posix()}")


def assert_safe_test_database(db_url: str) -> None:
    """
    Safety guard preventing destructive pytest fixtures (DELETE / DROP TABLE)
    from running against a shared or Supabase database unless explicitly opted in.
    """
    lowered = db_url.lower()
    is_sqlite = lowered.startswith("sqlite")
    allow_destructive = os.getenv("ALLOW_DESTRUCTIVE_TESTS", "").strip().lower() in {"1", "true", "yes"}
    if not is_sqlite and ("supabase" in lowered or not allow_destructive):
        raise RuntimeError(
            f"Refusing to run destructive pytest fixtures against non-isolated database '{db_url}'. "
            "Use TEST_DATABASE_URL=sqlite:///... or set ALLOW_DESTRUCTIVE_TESTS=true for a dedicated test DB."
        )


assert_safe_test_database(_TEST_DATABASE_URL)
os.environ["DATABASE_URL"] = _TEST_DATABASE_URL
os.environ.setdefault("JWT_SECRET", "pytest_isolated_jwt_secret_key_for_testing_123456")

from main import app  # noqa: E402
from database import Base, SessionLocal, engine  # noqa: E402
from middleware.rate_limiter import rate_limiter  # noqa: E402
from models.user import User  # noqa: E402
from models.tax_record import TaxRecord  # noqa: E402
from models.chat import ChatMessageModel  # noqa: E402
from models.tax_profile import TaxProfileModel  # noqa: E402
from models.audit_log import AuditLogModel  # noqa: E402
from models.itr_filing import ITRFilingModel  # noqa: E402
from models.itr_pipeline import DocumentUploadModel, ITRPipelineSessionModel  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def cleanup_isolated_sqlite_file():
    """Dispose SQLAlchemy engine and remove temporary SQLite test file after test session."""
    yield
    engine.dispose()
    if _DEFAULT_TEST_DB_PATH.exists():
        try:
            _DEFAULT_TEST_DB_PATH.unlink()
        except OSError:
            pass


@pytest.fixture
def client():
    assert_safe_test_database(str(engine.url))
    rate_limiter.reset()
    Base.metadata.create_all(bind=engine)

    with SessionLocal() as db:
        db.execute(delete(AuditLogModel))
        db.execute(delete(ChatMessageModel))
        db.execute(delete(ITRPipelineSessionModel))
        db.execute(delete(DocumentUploadModel))
        db.execute(delete(ITRFilingModel))
        db.execute(delete(TaxProfileModel))
        db.execute(delete(TaxRecord))
        db.execute(delete(User))
        db.commit()
    rate_limiter.reset()

    with TestClient(app) as test_client:
        yield test_client

    with SessionLocal() as db:
        db.execute(delete(AuditLogModel))
        db.execute(delete(ChatMessageModel))
        db.execute(delete(ITRPipelineSessionModel))
        db.execute(delete(DocumentUploadModel))
        db.execute(delete(ITRFilingModel))
        db.execute(delete(TaxProfileModel))
        db.execute(delete(TaxRecord))
        db.execute(delete(User))
        db.commit()
    rate_limiter.reset()
