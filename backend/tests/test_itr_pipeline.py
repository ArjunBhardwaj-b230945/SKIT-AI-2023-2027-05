from pathlib import Path
import re
import pytest
from sqlalchemy import text

from database import engine


def get_auth_token(client, email="pipeline_user@example.com", password="password123"):
    """Register and log in a user for authenticated endpoint testing."""
    client.post(
        "/auth/signup",
        json={"email": email, "password": password},
    )
    login_resp = client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    return login_resp.json()["access_token"]


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_migrations_env_loads_dotenv_before_database_import():
    """Verify migrations/env.py calls load_dotenv() before importing database.Base."""
    env_path = Path(__file__).resolve().parent.parent / "migrations" / "env.py"
    source = env_path.read_text(encoding="utf-8")

    dotenv_pos = source.find("load_dotenv(")
    db_import_pos = source.find("from database import Base")

    assert dotenv_pos != -1
    assert db_import_pos != -1
    assert dotenv_pos < db_import_pos, "load_dotenv() must execute before importing database.Base"


def test_alembic_migration_chain_is_linear_to_head():
    """Verify all migration files form a valid, unbroken revision chain."""
    versions_dir = Path(__file__).resolve().parent.parent / "migrations" / "versions"
    files = sorted(versions_dir.glob("*.py"))
    assert len(files) >= 5

    revisions = {}
    for file in files:
        content = file.read_text(encoding="utf-8")
        rev_match = re.search(r'revision:\s*str\s*=\s*"([^"]+)"', content)
        down_match = re.search(r'down_revision:\s*Union\[str,\s*None\]\s*=\s*(?:"([^"]+)"|None)', content)
        assert rev_match is not None, f"Missing revision in {file.name}"
        assert down_match is not None, f"Missing down_revision in {file.name}"
        revisions[rev_match.group(1)] = down_match.group(1)

    assert revisions["001_initial_schema"] is None
    assert revisions["002_add_chat_messages"] == "001_initial_schema"
    assert revisions["003_refined_db_operations"] == "002_add_chat_messages"
    assert revisions["004_finalize_application_data"] == "003_refined_db_operations"
    assert revisions["005_add_itr_pipeline_docs"] == "004_finalize_application_data"


def test_dashboard_resilient_even_if_itr_filings_missing(client):
    """Verify GET /application/dashboard does not crash with 500 if itr_filings is missing."""
    if engine.dialect.name != "sqlite":
        pytest.skip("Destructive DROP TABLE test runs only against isolated SQLite test DB.")

    token = get_auth_token(client, "dash_resilient@example.com")

    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS itr_filings"))

    try:
        resp = client.get("/application/dashboard", headers=auth_headers(token))
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_filings_submitted"] == 0
        assert data["latest_acknowledgement_number"] is None
    finally:
        from database import Base
        Base.metadata.create_all(bind=engine)


def test_database_schema_status_endpoint(client):
    """Verify /database/schema-status reports existing and missing tables accurately."""
    resp = client.get("/database/schema-status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["database_connected"] is True
    assert "itr_filings" in data["existing_tables"]
    assert "document_uploads" in data["existing_tables"]
    assert "itr_pipeline_sessions" in data["existing_tables"]
    assert data["expected_head_revision"] == "005_add_itr_pipeline_docs"


def test_document_upload_crud_and_isolation(client):
    """Test storing, listing, retrieving, and deleting parsed documents with user isolation."""
    token_a = get_auth_token(client, "doc_a@example.com")
    token_b = get_auth_token(client, "doc_b@example.com")

    doc_payload = {
        "document_type": "form16",
        "file_name": "form16_fy24_25.pdf",
        "assessment_year": "2025-26",
        "financial_year": "2024-25",
        "extracted_pan": "ABCDE1234F",
        "employer_tan": "DELA12345B",
        "gross_amount": 1200000.0,
        "tds_amount": 95000.0,
        "parsed_payload": {"part_a": {"pan": "ABCDE1234F"}, "part_b": {"gross_salary": 1200000.0}},
    }

    create_resp = client.post("/documents", json=doc_payload, headers=auth_headers(token_a))
    assert create_resp.status_code == 201
    doc_id = create_resp.json()["id"]
    assert create_resp.json()["extracted_pan"] == "ABCDE1234F"

    # User A lists documents
    list_resp = client.get("/documents?document_type=form16", headers=auth_headers(token_a))
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1

    # User B cannot access User A's document
    forbidden_resp = client.get(f"/documents/{doc_id}", headers=auth_headers(token_b))
    assert forbidden_resp.status_code == 403

    # User A deletes document
    del_resp = client.delete(f"/documents/{doc_id}", headers=auth_headers(token_a))
    assert del_resp.status_code == 200


def test_cbdt_validation_rules(client):
    """Test deterministic CBDT validation rules for passing and blocking cases."""
    token = get_auth_token(client, "cbdt_user@example.com")

    valid_payload = {
        "pan": "ABCDE1234F",
        "aadhaar_number": "1234",
        "bank_account_number": "987654321012",
        "bank_ifsc": "HDFC0001234",
        "gross_total_income": 1200000.0,
        "regime": "new",
        "tds_claimed": 85000.0,
        "tds_in_26as": 85000.0,
    }
    resp_ok = client.post("/itr/validate-cbdt", json=valid_payload, headers=auth_headers(token))
    assert resp_ok.status_code == 200
    assert resp_ok.json()["valid"] is True
    assert resp_ok.json()["category_a_blocking_count"] == 0

    invalid_payload = {
        "pan": "BADPAN",
        "aadhaar_number": "12",
        "bank_account_number": "123",
        "bank_ifsc": "BADIFSC",
        "gross_total_income": 5500000.0,
        "regime": "old",
        "deduction_80c": 200000.0,
    }
    resp_bad = client.post("/itr/validate-cbdt", json=invalid_payload, headers=auth_headers(token))
    assert resp_bad.status_code == 200
    assert resp_bad.json()["valid"] is False
    assert resp_bad.json()["category_a_blocking_count"] >= 4
    assert resp_bad.json()["warning_count"] >= 1


def test_itr_pipeline_pan_mismatch_interrupt_and_resume(client):
    """Test full stateful ITR pipeline: interrupt on PAN mismatch -> resume -> complete."""
    token = get_auth_token(client, "pipe_pan@example.com")

    bad_pipeline_req = {
        "form16_list": [
            {
                "employee_pan": "WRONG1234F",
                "employer_name": "Acme Corp",
                "employer_tan": "DELA12345B",
                "gross_salary": 1200000.0,
                "tds_deducted": 95000.0,
            }
        ],
        "form26as": {
            "pan": "ABCDE1234F",
            "total_tds_deposited": 95000.0,
        },
        "user_input": {
            "full_name": "Demo Taxpayer",
            "pan": "ABCDE1234F",
            "date_of_birth": "1995-05-15",
            "aadhaar_number": "8899",
            "bank_account_number": "987654321012",
            "bank_ifsc": "HDFC0001234",
            "regime": "new",
            "assessment_year": "2025-26",
            "financial_year": "2024-25",
        },
    }

    gen_resp = client.post("/itr/pipeline/generate", json=bad_pipeline_req, headers=auth_headers(token))
    assert gen_resp.status_code == 200
    gen_data = gen_resp.json()
    assert gen_data["status"] == "interrupted"
    assert gen_data["interrupted"] is True
    assert gen_data["interrupt_node"] == "cross_validation"
    thread_id = gen_data["thread_id"]

    # Resume with corrected Form 16 PAN
    resume_req = {
        "thread_id": thread_id,
        "form16_list": [
            {
                "employee_pan": "ABCDE1234F",
                "employer_name": "Acme Corp",
                "employer_tan": "DELA12345B",
                "gross_salary": 1200000.0,
                "tds_deducted": 95000.0,
            }
        ],
    }
    res_resp = client.post("/itr/pipeline/resume", json=resume_req, headers=auth_headers(token))
    assert res_resp.status_code == 200
    res_data = res_resp.json()
    assert res_data["status"] == "complete"
    assert res_data["interrupted"] is False
    assert res_data["loop_count"] == 1
    assert res_data["draft_itr1"]["part_b_gross_total_income"]["b1_gross_salary"] == 1200000.0
    assert res_data["draft_itr1"]["part_c_deductions_and_taxable_income"]["c20_total_taxable_income"] == 1125000.0

    # Verify session status endpoint
    status_resp = client.get(f"/itr/pipeline/sessions/{thread_id}", headers=auth_headers(token))
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "complete"
