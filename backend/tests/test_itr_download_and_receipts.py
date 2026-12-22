import pytest


def get_auth_token(client, email="phase_d@example.com", password="password123"):
    client.post("/auth/signup", json={"email": email, "password": password})
    resp = client.post("/auth/login", json={"email": email, "password": password})
    return resp.json()["access_token"]


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def valid_pipeline_payload():
    return {
        "form16_list": [
            {
                "employee_pan": "ABCDE1234F",
                "employer_name": "Tech Corp India",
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
            "full_name": "Bhavya Taxpayer",
            "pan": "ABCDE1234F",
            "date_of_birth": "1996-04-12",
            "aadhaar_number": "1234",
            "bank_account_number": "987654321012",
            "bank_ifsc": "HDFC0001234",
            "regime": "new",
            "assessment_year": "2025-26",
            "financial_year": "2024-25",
        },
    }


def test_list_pipeline_sessions_and_download_draft_pdf_and_json(client):
    """Verify listing pipeline sessions and downloading generated ITR-1 draft in PDF & JSON."""
    token = get_auth_token(client, "draft_dl@example.com")
    headers = auth_headers(token)

    gen_resp = client.post("/itr/pipeline/generate", json=valid_pipeline_payload(), headers=headers)
    assert gen_resp.status_code == 200
    thread_id = gen_resp.json()["thread_id"]

    # List pipeline sessions
    sessions_resp = client.get("/itr/pipeline/sessions", headers=headers)
    assert sessions_resp.status_code == 200
    sessions = sessions_resp.json()
    assert len(sessions) == 1
    assert sessions[0]["thread_id"] == thread_id
    assert sessions[0]["has_draft"] is True

    # Download PDF draft
    pdf_resp = client.get(f"/itr/pipeline/sessions/{thread_id}/download?format=pdf", headers=headers)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert "attachment" in pdf_resp.headers["content-disposition"]
    assert pdf_resp.content.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf_resp.content

    # Download JSON draft
    json_resp = client.get(f"/itr/pipeline/sessions/{thread_id}/download?format=json", headers=headers)
    assert json_resp.status_code == 200
    assert "application/json" in json_resp.headers["content-type"]
    draft = json_resp.json()
    assert draft["part_a_general"]["pan"] == "ABCDE1234F"
    assert draft["part_c_deductions_and_taxable_income"]["c20_total_taxable_income"] == 1125000.0


def test_download_interrupted_draft_and_unsupported_format_rejected(client):
    """Verify downloading an incomplete/interrupted draft or unsupported format fails with 400."""
    token = get_auth_token(client, "draft_err@example.com")
    headers = auth_headers(token)

    bad_payload = valid_pipeline_payload()
    bad_payload["form16_list"][0]["employee_pan"] = "WRONG1234F"

    gen_resp = client.post("/itr/pipeline/generate", json=bad_payload, headers=headers)
    thread_id = gen_resp.json()["thread_id"]

    dl_resp = client.get(f"/itr/pipeline/sessions/{thread_id}/download?format=pdf", headers=headers)
    assert dl_resp.status_code == 400

    # Unsupported format on a valid session
    ok_resp = client.post("/itr/pipeline/generate", json=valid_pipeline_payload(), headers=headers)
    ok_tid = ok_resp.json()["thread_id"]
    bad_fmt = client.get(f"/itr/pipeline/sessions/{ok_tid}/download?format=xml", headers=headers)
    assert bad_fmt.status_code == 400


def test_filing_detail_and_receipt_download_with_isolation(client):
    """Verify GET /itr/filings/{id}, receipt PDF/JSON download, and cross-user isolation."""
    token_a = get_auth_token(client, "filing_owner@example.com")
    token_b = get_auth_token(client, "filing_other@example.com")

    submit_resp = client.post(
        "/itr/submit",
        json={
            "assessment_year": "2025-26",
            "financial_year": "2024-25",
            "pan_number": "ABCDE1234F",
            "itr_type": "ITR-1",
            "gross_total_income": 1200000.0,
            "total_deductions": 75000.0,
            "taxable_income": 1125000.0,
            "total_tax_payable": 82500.0,
            "taxes_paid": 95000.0,
            "refund_or_payable": 12500.0,
            "verification_mode": "aadhaar_otp",
        },
        headers=auth_headers(token_a),
    )
    assert submit_resp.status_code == 201
    filing_id = submit_resp.json()["id"]
    ack = submit_resp.json()["acknowledgement_number"]

    # Owner gets detail
    detail_resp = client.get(f"/itr/filings/{filing_id}", headers=auth_headers(token_a))
    assert detail_resp.status_code == 200
    assert detail_resp.json()["acknowledgement_number"] == ack

    # Owner downloads PDF receipt
    receipt_pdf = client.get(f"/itr/filings/{filing_id}/receipt?format=pdf", headers=auth_headers(token_a))
    assert receipt_pdf.status_code == 200
    assert receipt_pdf.headers["content-type"] == "application/pdf"
    assert ack in receipt_pdf.headers["content-disposition"]
    assert receipt_pdf.content.startswith(b"%PDF-1.4")

    # Owner downloads JSON receipt
    receipt_json = client.get(f"/itr/filings/{filing_id}/receipt?format=json", headers=auth_headers(token_a))
    assert receipt_json.status_code == 200
    assert receipt_json.json()["acknowledgement_number"] == ack

    # User B cannot access User A's filing or receipt
    assert client.get(f"/itr/filings/{filing_id}", headers=auth_headers(token_b)).status_code == 403
    assert client.get(f"/itr/filings/{filing_id}/receipt", headers=auth_headers(token_b)).status_code == 403


def test_dashboard_updates_total_tax_computed_after_itr_submission(client):
    """Verify dashboard reflects total_tax_computed directly from submitted ITR filings."""
    token = get_auth_token(client, "dash_sync@example.com")
    headers = auth_headers(token)

    client.post(
        "/itr/submit",
        json={
            "assessment_year": "2025-26",
            "financial_year": "2024-25",
            "pan_number": "ABCDE1234F",
            "gross_total_income": 1000000.0,
            "taxable_income": 925000.0,
            "total_tax_payable": 48000.0,
            "taxes_paid": 60000.0,
            "refund_or_payable": 12000.0,
        },
        headers=headers,
    )

    dash = client.get("/application/dashboard", headers=headers).json()
    assert dash["total_filings_submitted"] == 1
    assert dash["total_tax_computed"] == 48000.0
    assert dash["total_refund_claimed"] == 12000.0


def test_cors_exposes_content_disposition_for_downloads(client):
    """Verify CORS exposes Content-Disposition header on actual GET responses so frontend can extract filenames."""
    token = get_auth_token(client, "cors_dl@example.com")
    submit_resp = client.post(
        "/itr/submit",
        json={
            "assessment_year": "2025-26",
            "financial_year": "2024-25",
            "pan_number": "ABCDE1234F",
            "gross_total_income": 900000.0,
            "taxable_income": 825000.0,
            "total_tax_payable": 37500.0,
        },
        headers=auth_headers(token),
    )
    filing_id = submit_resp.json()["id"]

    resp = client.get(
        f"/itr/filings/{filing_id}/receipt?format=pdf",
        headers={
            "Authorization": f"Bearer {token}",
            "Origin": "http://localhost:5173",
        },
    )
    assert resp.status_code == 200
    exposed = resp.headers.get("access-control-expose-headers", "")
    assert "Content-Disposition" in exposed
