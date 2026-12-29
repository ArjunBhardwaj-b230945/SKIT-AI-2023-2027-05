import pytest
from sqlalchemy import select

from controllers.audit import record_audit_event
from database import SessionLocal, engine
from models.audit_log import AuditLogModel
from models.chat import ChatMessageModel
from models.itr_filing import ITRFilingModel
from models.itr_pipeline import DocumentUploadModel, ITRPipelineSessionModel
from models.tax_profile import TaxProfileModel
from models.tax_record import TaxRecord
from models.user import User
from test_env_helper import reset_isolated_test_env, seed_isolated_test_env
from tests.conftest import assert_safe_test_database


def get_auth_token(client, email="phase_e@example.com", password="password123"):
    client.post("/auth/signup", json={"email": email, "password": password})
    resp = client.post("/auth/login", json={"email": email, "password": password})
    return resp.json()["access_token"]


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_pytest_runs_against_isolated_sqlite_and_blocks_supabase():
    """Verify pytest uses isolated SQLite and refuses destructive runs against Supabase."""
    assert engine.dialect.name == "sqlite"

    with pytest.raises(RuntimeError, match="Refusing to run destructive pytest fixtures"):
        assert_safe_test_database("postgresql+pg8000://postgres:pass@aws-0-ap-south-1.pooler.supabase.com:6543/postgres")


def test_delete_user_with_audit_logs_and_all_child_tables_succeeds_without_fk_error(client):
    """
    Verify deleting a disposable test user with rows in audit_logs, tax_profiles,
    itr_filings, itr_pipeline_sessions, document_uploads, tax_records, and chat_messages
    completes cleanly: audit_logs.user_id becomes NULL and child records cascade-delete.
    """
    token = get_auth_token(client, "disposable_user@example.com")
    headers = auth_headers(token)

    # Create data across all child tables
    client.post(
        "/tax/profiles",
        json={
            "assessment_year": "2025-26",
            "financial_year": "2024-25",
            "pan_number": "ABCDE1234F",
            "full_name": "Disposable Tester",
            "salary_income": 1000000.0,
        },
        headers=headers,
    )
    client.post(
        "/tax-records",
        json={
            "pan_number": "ABCDE1234F",
            "financial_year": "2024-25",
            "assessment_year": "2025-26",
            "gross_total_income": 1000000.0,
        },
        headers=headers,
    )
    client.post(
        "/documents",
        json={
            "document_type": "form16",
            "file_name": "temp_f16.pdf",
            "assessment_year": "2025-26",
            "financial_year": "2024-25",
        },
        headers=headers,
    )
    client.post(
        "/itr/pipeline/generate",
        json={
            "form16_list": [{"employee_pan": "ABCDE1234F", "gross_salary": 1000000.0, "tds_deducted": 50000.0}],
            "form26as": {"pan": "ABCDE1234F", "total_tds_deposited": 50000.0},
            "user_input": {
                "full_name": "Disposable Tester",
                "pan": "ABCDE1234F",
                "date_of_birth": "1995-01-01",
                "bank_account_number": "1234567890",
                "bank_ifsc": "HDFC0001234",
            },
        },
        headers=headers,
    )
    client.post(
        "/itr/submit",
        json={
            "assessment_year": "2025-26",
            "financial_year": "2024-25",
            "pan_number": "ABCDE1234F",
            "gross_total_income": 1000000.0,
        },
        headers=headers,
    )
    client.post("/chat", json={"message": "Disposable user chat"}, headers=headers)

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "disposable_user@example.com"))
        user_id = user.id
        audit = record_audit_event(
            db=db,
            action="USER_TESTING",
            entity_type="User",
            user_id=user_id,
            entity_id=user_id,
            details={"test": True},
        )
        audit_id = audit.id

    # Delete user via API — must succeed with zero FK errors
    del_resp = client.delete(f"/auth/users/{user_id}", headers=headers)
    assert del_resp.status_code == 200

    with SessionLocal() as db:
        assert db.get(User, user_id) is None
        # audit_log retained with user_id set to NULL (no FK error)
        retained_audit = db.get(AuditLogModel, audit_id)
        assert retained_audit is not None
        assert retained_audit.user_id is None
        # All other user-owned tables cascade-deleted cleanly
        assert len(db.scalars(select(TaxProfileModel).where(TaxProfileModel.user_id == user_id)).all()) == 0
        assert len(db.scalars(select(TaxRecord).where(TaxRecord.user_id == user_id)).all()) == 0
        assert len(db.scalars(select(DocumentUploadModel).where(DocumentUploadModel.user_id == user_id)).all()) == 0
        assert len(db.scalars(select(ITRPipelineSessionModel).where(ITRPipelineSessionModel.user_id == user_id)).all()) == 0
        assert len(db.scalars(select(ITRFilingModel).where(ITRFilingModel.user_id == user_id)).all()) == 0
        assert len(db.scalars(select(ChatMessageModel).where(ChatMessageModel.user_id == user_id)).all()) == 0


def test_delete_tax_profile_and_pipeline_session_with_ownership(client):
    """Verify DELETE /tax/profiles/{id} and DELETE /itr/pipeline/sessions/{thread_id}."""
    token_a = get_auth_token(client, "cleanup_a@example.com")
    token_b = get_auth_token(client, "cleanup_b@example.com")

    prof_resp = client.post(
        "/tax/profiles",
        json={
            "assessment_year": "2025-26",
            "financial_year": "2024-25",
            "pan_number": "ABCDE1234F",
            "full_name": "Profile Cleanup",
        },
        headers=auth_headers(token_a),
    )
    prof_id = prof_resp.json()["id"]

    pipe_resp = client.post(
        "/itr/pipeline/generate",
        json={
            "form16_list": [{"employee_pan": "ABCDE1234F", "gross_salary": 900000.0}],
            "form26as": {"pan": "ABCDE1234F"},
            "user_input": {
                "full_name": "Session Cleanup",
                "pan": "ABCDE1234F",
                "date_of_birth": "1995-01-01",
                "bank_account_number": "1234567890",
                "bank_ifsc": "HDFC0001234",
            },
        },
        headers=auth_headers(token_a),
    )
    thread_id = pipe_resp.json()["thread_id"]

    # User B cannot delete User A's profile or session
    assert client.delete(f"/tax/profiles/{prof_id}", headers=auth_headers(token_b)).status_code == 403
    assert client.delete(f"/itr/pipeline/sessions/{thread_id}", headers=auth_headers(token_b)).status_code == 404

    # User A deletes both cleanly
    assert client.delete(f"/tax/profiles/{prof_id}", headers=auth_headers(token_a)).status_code == 200
    assert client.delete(f"/itr/pipeline/sessions/{thread_id}", headers=auth_headers(token_a)).status_code == 200
    assert client.get(f"/itr/pipeline/sessions/{thread_id}", headers=auth_headers(token_a)).status_code == 404


def test_isolated_test_env_helper_seed_and_reset_with_custom_env_var(tmp_path, monkeypatch):
    """Verify TEST_RUNTIME_DATABASE_URL aligns for both seed and reset and blocks non-SQLite."""
    custom_db = tmp_path / "custom_phase_e.db"
    monkeypatch.setenv("TEST_RUNTIME_DATABASE_URL", f"sqlite:///{custom_db.as_posix()}")

    info = seed_isolated_test_env()
    assert info["test_email"] == "phase_e_tester@taxsathi.test"
    assert custom_db.exists()

    reset_info = reset_isolated_test_env()
    assert reset_info["removed"] is True
    assert not custom_db.exists()

    # Non-SQLite / Supabase URLs must be rejected for both seed and reset
    monkeypatch.setenv("TEST_RUNTIME_DATABASE_URL", "postgresql+pg8000://user:pass@localhost:5432/prod_db")
    with pytest.raises(RuntimeError, match="Refusing to operate on non-SQLite"):
        seed_isolated_test_env()
    with pytest.raises(RuntimeError, match="Refusing to operate on non-SQLite"):
        reset_isolated_test_env()


def test_delete_user_rolls_back_and_propagates_on_audit_cleanup_failure(client, monkeypatch):
    """Verify delete_user does not hide audit cleanup errors or leave partial state."""
    from controllers import auth as auth_controller

    client.post("/auth/signup", json={"email": "rollback_del@example.com", "password": "password123"})

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "rollback_del@example.com"))
        user_id = user.id

        def fail_execute(*args, **kwargs):
            raise RuntimeError("Simulated audit_logs update failure")

        monkeypatch.setattr(db, "execute", fail_execute)

        with pytest.raises(RuntimeError, match="Simulated audit_logs update failure"):
            auth_controller.delete_user(db, user_id)

    # User must still exist intact because transaction rolled back
    with SessionLocal() as db:
        assert db.get(User, user_id) is not None
