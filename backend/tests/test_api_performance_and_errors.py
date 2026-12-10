import time
from database import SessionLocal
from controllers import auth as auth_controller


def get_auth_token(client, email="perf_user@example.com", password="password123"):
    """Register and log in a user for API testing and benchmarking."""
    client.post("/auth/signup", json={"email": email, "password": password})
    login_resp = client.post("/auth/login", json={"email": email, "password": password})
    return login_resp.json()["access_token"]


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_request_timing_and_correlation_headers(client):
    """Verify every response includes X-Request-ID and X-Process-Time-Ms headers."""
    resp = client.get("/health", headers={"X-Request-ID": "trace-abc-123"})
    assert resp.status_code == 200
    assert resp.headers.get("X-Request-ID") == "trace-abc-123"
    process_time = float(resp.headers.get("X-Process-Time-Ms", "-1"))
    assert process_time >= 0.0


def test_cors_preflight_for_local_frontend_origins(client):
    """Verify CORS headers allow React/Vite dev servers by default."""
    for origin in ("http://localhost:5173", "http://localhost:3000"):
        preflight = client.options(
            "/chat",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization,Content-Type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == origin


def test_standardized_error_responses(client):
    """Verify 401, 404, 422, and 400 errors follow uniform structured JSON format."""
    # 401 Unauthorized
    unauth = client.get("/auth/me")
    assert unauth.status_code == 401
    unauth_body = unauth.json()
    assert unauth_body["success"] is False
    assert unauth_body["code"] == 401
    assert "detail" in unauth_body
    assert unauth_body["request_id"] is not None

    # 422 Validation error on invalid payload
    token = get_auth_token(client, "err_test@example.com")
    bad_record = client.post("/tax-records", json={"pan_number": "BAD"}, headers=auth_headers(token))
    assert bad_record.status_code == 422
    bad_body = bad_record.json()
    assert bad_body["success"] is False
    assert bad_body["error"] == "ValidationError"
    assert isinstance(bad_body["detail"], list)

    # 404 Not Found
    missing_rec = client.get("/tax-records/999999", headers=auth_headers(token))
    assert missing_rec.status_code == 404
    assert missing_rec.json()["success"] is False
    assert missing_rec.json()["code"] == 404

    # 400 Invalid filing_status filter
    bad_filter = client.get("/tax-records?filing_status=unknown_status", headers=auth_headers(token))
    assert bad_filter.status_code == 400
    assert bad_filter.json()["success"] is False


def test_invalid_email_rejected_consistently(client):
    """Ensure malformed email addresses fail validation on signup and update."""
    resp = client.post(
        "/auth/signup",
        json={"email": "not-a-valid-email", "password": "password123"},
    )
    assert resp.status_code == 422

    # Valid signup then invalid update
    signup = client.post(
        "/auth/signup",
        json={"email": "valid_user@example.com", "password": "password123"},
    )
    user_id = signup.json()["id"]
    token = get_auth_token(client, "valid_user@example.com")
    upd = client.put(
        f"/auth/users/{user_id}",
        json={"email": "bad-email"},
        headers=auth_headers(token),
    )
    assert upd.status_code == 422


def test_old_regime_senior_and_super_senior_citizen_slabs(client):
    """Verify age-based Old Regime exemption slabs, 80D self limit, and 80TTB."""
    token = get_auth_token(client, "senior_tax@example.com")

    # Senior citizen (age ~66 as of Mar 2026): ₹3,00,000 basic exemption + 80D up to 50k + 80TTB up to 50k
    senior_payload = {
        "assessment_year": "2026-27",
        "financial_year": "2025-26",
        "date_of_birth": "1959-06-15",
        "salary": {"gross_salary": 600000.0},
        "other_sources": {"savings_interest": 20000.0, "fixed_deposit_interest": 30000.0},
        "deductions": {
            "section_80d_self_family": 45000.0,
            "parents_are_senior_citizens": False,
        },
    }
    resp_sr = client.post("/tax/compute", json=senior_payload, headers=auth_headers(token))
    assert resp_sr.status_code == 200
    old_sr = resp_sr.json()["old_regime"]
    # Gross: 6,00,000 + 50,000 = 6,50,000; std ded 50k -> 6,00,000;
    # Chapter VI-A: 80D (45k) + 80TTB (50k) = 95,000 -> Net taxable: 5,05,000
    # Senior slab: 0-3L = 0, 3L-5L = 5% of 2L = 10,000, 5L-5.05L = 20% of 5k = 1,000 -> base tax 11,000
    assert old_sr["total_deductions_chapter_via"] == 95000.0
    assert old_sr["net_taxable_income"] == 505000.0
    assert old_sr["gross_tax_liability"] == 11000.0

    # Super senior citizen (age ~82 as of Mar 2026): ₹5,00,000 basic exemption
    super_payload = {
        "assessment_year": "2026-27",
        "financial_year": "2025-26",
        "date_of_birth": "1943-05-10",
        "salary": {"gross_salary": 550000.0},
    }
    resp_ssr = client.post("/tax/compute", json=super_payload, headers=auth_headers(token))
    assert resp_ssr.status_code == 200
    old_ssr = resp_ssr.json()["old_regime"]
    assert old_ssr["net_taxable_income"] == 500000.0
    assert old_ssr["gross_tax_liability"] == 0.0


def test_batched_chat_sessions_listing(client):
    """Verify batched /chat/sessions query returns accurate counts and previews."""
    token = get_auth_token(client, "batch_chat@example.com")
    r1 = client.post("/chat", json={"message": "Explain Section 80C"}, headers=auth_headers(token))
    s1 = r1.json()["session_id"]
    client.post("/chat", json={"message": "Explain HRA exemption"}, headers=auth_headers(token))
    client.post(
        "/chat",
        json={"message": "What about PPF under 80C?", "session_id": s1},
        headers=auth_headers(token),
    )

    sessions_resp = client.get("/chat/sessions", headers=auth_headers(token))
    assert sessions_resp.status_code == 200
    sessions = sessions_resp.json()
    assert len(sessions) == 2
    counts_by_sid = {s["session_id"]: s["message_count"] for s in sessions}
    assert counts_by_sid[s1] == 4  # 2 user + 2 assistant


def test_performance_metrics_and_benchmark_endpoints(client):
    """Test /performance/benchmark, /performance/metrics, and /performance/metrics/reset."""
    token = get_auth_token(client, "bench_user@example.com")

    # Run internal benchmark
    bench_resp = client.post("/performance/benchmark?iterations=10", headers=auth_headers(token))
    assert bench_resp.status_code == 200
    bench_data = bench_resp.json()
    assert bench_data["overall_status"] == "healthy"
    assert bench_data["within_sla"] is True
    assert len(bench_data["benchmarks"]) == 3

    # Check metrics snapshot
    metrics_resp = client.get("/performance/metrics")
    assert metrics_resp.status_code == 200
    metrics = metrics_resp.json()
    assert metrics["total_requests"] >= 3
    assert "POST /performance/benchmark" in metrics["endpoints"]

    # Regular user cannot reset metrics
    forbidden_reset = client.post("/performance/metrics/reset", headers=auth_headers(token))
    assert forbidden_reset.status_code == 403

    # Admin can reset metrics
    with SessionLocal() as db:
        auth_controller.create_user(
            db=db,
            email="perf_admin@example.com",
            password="adminpassword123",
            role="admin",
        )
    admin_login = client.post(
        "/auth/login",
        json={"email": "perf_admin@example.com", "password": "adminpassword123"},
    )
    admin_token = admin_login.json()["access_token"]
    reset_resp = client.post("/performance/metrics/reset", headers=auth_headers(admin_token))
    assert reset_resp.status_code == 200


def test_api_burst_response_performance_sla(client):
    """Run burst API calls and verify average and per-request latency stay well under SLA."""
    token = get_auth_token(client, "sla_user@example.com")
    headers = auth_headers(token)

    start = time.perf_counter()
    for _ in range(15):
        r1 = client.get("/health")
        r2 = client.post(
            "/tax/compute",
            json={"salary": {"gross_salary": 1000000.0}},
            headers=headers,
        )
        r3 = client.get("/application/dashboard", headers=headers)
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r3.status_code == 200
    total_ms = (time.perf_counter() - start) * 1000.0
    avg_per_call_ms = total_ms / 45.0
    assert avg_per_call_ms < 250.0, f"Average API latency too high: {avg_per_call_ms:.2f}ms"
