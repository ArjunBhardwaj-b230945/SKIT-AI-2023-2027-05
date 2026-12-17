import pytest


def get_auth_token(client, email="edge_user@example.com", password="password123"):
    client.post("/auth/signup", json={"email": email, "password": password})
    resp = client.post("/auth/login", json={"email": email, "password": password})
    return resp.json()["access_token"]


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_tampered_and_malformed_jwt_tokens_rejected(client):
    """Verify tampered, empty, and malformed Bearer tokens return 401 consistently."""
    for bad_header in (
        {"Authorization": "Bearer invalid.jwt.token"},
        {"Authorization": "Basic abc123"},
        {"Authorization": "Bearer "},
    ):
        resp = client.get("/auth/me", headers=bad_header)
        assert resp.status_code == 401
        body = resp.json()
        assert body["success"] is False
        assert body["code"] == 401
        assert "request_id" in body


def test_admin_only_endpoints_reject_standard_users(client):
    """Verify RBAC blocks regular users from administrative audit and user directory endpoints."""
    token = get_auth_token(client, "non_admin@example.com")
    headers = auth_headers(token)

    for admin_path in ("/auth/users", "/audit/system-logs", "/performance/metrics/reset"):
        if admin_path == "/performance/metrics/reset":
            resp = client.post(admin_path, headers=headers)
        else:
            resp = client.get(admin_path, headers=headers)
        assert resp.status_code == 403
        assert resp.json()["success"] is False
        assert resp.json()["code"] == 403


def test_tax_computation_rebate_and_marginal_relief_boundaries(client):
    """Verify exact 87A rebate and marginal relief behavior at ₹7L (New) and ₹5L (Old)."""
    token = get_auth_token(client, "boundary_tax@example.com")
    headers = auth_headers(token)

    # New Regime: ₹7,75,000 gross salary -> ₹7,00,000 taxable after ₹75k standard deduction -> ₹0 tax
    resp_zero = client.post(
        "/tax/compute",
        json={"salary": {"gross_salary": 775000.0}},
        headers=headers,
    )
    assert resp_zero.status_code == 200
    new_zero = resp_zero.json()["new_regime"]
    assert new_zero["net_taxable_income"] == 700000.0
    assert new_zero["total_tax_payable"] == 0.0

    # New Regime marginal relief: ₹7,76,000 gross -> ₹7,01,000 taxable (₹1,000 above ₹7L threshold)
    # Without marginal relief, tax on ₹7,01,000 would jump to ₹20,100; marginal relief caps base tax at ₹1,000
    resp_marginal = client.post(
        "/tax/compute",
        json={"salary": {"gross_salary": 776000.0}},
        headers=headers,
    )
    assert resp_marginal.status_code == 200
    new_marginal = resp_marginal.json()["new_regime"]
    assert new_marginal["net_taxable_income"] == 701000.0
    assert new_marginal["tax_after_rebate"] == 1000.0
    assert new_marginal["marginal_relief"] > 0.0

    # Old Regime: ₹5,50,000 gross salary -> ₹5,00,000 taxable after ₹50k standard deduction -> ₹0 tax
    assert resp_marginal.json()["old_regime"]["rebate_87a"] == 0.0
    resp_old_zero = client.post(
        "/tax/compute",
        json={"salary": {"gross_salary": 550000.0}},
        headers=headers,
    )
    assert resp_old_zero.status_code == 200
    old_zero = resp_old_zero.json()["old_regime"]
    assert old_zero["net_taxable_income"] == 500000.0
    assert old_zero["total_tax_payable"] == 0.0


def test_negative_financial_inputs_rejected(client):
    """Verify negative salary, deductions, or TDS inputs return 422 ValidationError."""
    token = get_auth_token(client, "neg_input@example.com")
    headers = auth_headers(token)

    bad_compute = client.post(
        "/tax/compute",
        json={"salary": {"gross_salary": -50000.0}},
        headers=headers,
    )
    assert bad_compute.status_code == 422
    assert bad_compute.json()["error"] == "ValidationError"

    bad_record = client.post(
        "/tax-records",
        json={
            "pan_number": "ABCDE1234F",
            "financial_year": "2024-25",
            "assessment_year": "2025-26",
            "gross_total_income": -100.0,
        },
        headers=headers,
    )
    assert bad_record.status_code == 422


def test_slow_routes_and_system_readiness_endpoints(client):
    """Verify /performance/slow-routes and /performance/system-readiness telemetry endpoints."""
    # Trigger a couple of requests first
    client.get("/health")

    slow_resp = client.get("/performance/slow-routes?threshold_ms=50.0")
    assert slow_resp.status_code == 200
    slow_data = slow_resp.json()
    assert slow_data["threshold_ms"] == 50.0
    assert "slow_routes" in slow_data

    readiness_resp = client.get("/performance/system-readiness")
    assert readiness_resp.status_code == 200
    readiness = readiness_resp.json()
    assert readiness["ready"] is True
    assert readiness["database"]["status"] == "connected"
    assert readiness["schema"]["missing_tables"] == []
    assert readiness["configuration"]["jwt_secret_configured"] is True
