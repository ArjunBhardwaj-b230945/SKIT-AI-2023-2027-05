from concurrent.futures import ThreadPoolExecutor
import ssl
from fastapi.testclient import TestClient

import database as db_module
from main import app
from middleware.rate_limiter import rate_limiter


def get_auth_token(client, email="stress_user@example.com", password="password123"):
    client.post("/auth/signup", json={"email": email, "password": password})
    resp = client.post("/auth/login", json={"email": email, "password": password})
    return resp.json()["access_token"]


def test_pg8000_driver_resolution_and_supabase_ssl_handling(monkeypatch):
    """Verify pg8000 driver URL resolution and ?sslmode=require conversion."""
    supabase_url = "postgresql+psycopg://postgres.abc:secret@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require"

    # Explicit pg8000 override converts scheme and translates sslmode -> ssl_context
    resolved_url, connect_args, driver = db_module.resolve_database_url_and_connect_args(
        supabase_url,
        preferred_driver="pg8000",
    )
    assert driver == "pg8000"
    assert resolved_url.startswith("postgresql+pg8000://")
    assert "sslmode=" not in resolved_url
    assert isinstance(connect_args.get("ssl_context"), ssl.SSLContext)

    # Simulate Windows Smart App Control blocking psycopg while pg8000 is available
    monkeypatch.setattr(
        db_module,
        "_module_available",
        lambda name: False if name == "psycopg" else True,
    )
    fallback_url, fallback_args, fallback_driver = db_module.resolve_database_url_and_connect_args(
        supabase_url
    )
    assert fallback_driver == "pg8000"
    assert fallback_url.startswith("postgresql+pg8000://")
    assert isinstance(fallback_args.get("ssl_context"), ssl.SSLContext)


def test_database_diagnostics_reports_active_driver(client):
    """Verify /database/diagnostics exposes the active DBAPI driver name."""
    resp = client.get("/database/diagnostics")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["driver"] is not None


def test_rate_limiter_enforces_429_with_standard_headers(client):
    """Verify rate limiting protects auth/chat endpoints and returns standardized 429 JSON."""
    original_max = rate_limiter.max_requests
    original_window = rate_limiter.window_seconds

    try:
        rate_limiter.configure(max_requests=3, window_seconds=60)

        for i in range(3):
            resp = client.post(
                "/auth/login",
                json={"email": "nobody@example.com", "password": "wrongpassword"},
            )
            assert resp.status_code == 401
            assert resp.headers.get("X-RateLimit-Limit") == "3"
            assert resp.headers.get("X-RateLimit-Remaining") == str(2 - i)

        # 4th call triggers 429 Too Many Requests
        blocked = client.post(
            "/auth/login",
            json={"email": "nobody@example.com", "password": "wrongpassword"},
        )
        assert blocked.status_code == 429
        body = blocked.json()
        assert body["success"] is False
        assert body["code"] == 429
        assert body["error"] == "RateLimitExceeded"
        assert "Retry-After" in blocked.headers
        assert blocked.headers.get("X-RateLimit-Remaining") == "0"
    finally:
        rate_limiter.configure(max_requests=original_max, window_seconds=original_window)


def test_openapi_schema_integrity_and_all_routes_registered(client):
    """Verify FastAPI OpenAPI spec compiles cleanly with all expected route paths."""
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    spec = resp.json()
    paths = spec.get("paths", {})

    expected_paths = [
        "/health",
        "/auth/signup",
        "/auth/login",
        "/auth/me",
        "/tax-records",
        "/chat",
        "/tax/compute",
        "/itr/submit",
        "/application/dashboard",
        "/documents",
        "/itr/validate-cbdt",
        "/itr/pipeline/generate",
        "/database/diagnostics",
        "/database/schema-status",
        "/performance/metrics",
        "/performance/benchmark",
    ]
    for path in expected_paths:
        assert path in paths, f"Expected route '{path}' missing from OpenAPI schema"


def test_concurrent_api_requests_stability(client):
    """Verify thread safety and consistent responses under concurrent API requests."""
    token = get_auth_token(client, "concurrent_user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    def invoke_compute(idx: int):
        with TestClient(app) as local_client:
            r = local_client.post(
                "/tax/compute",
                json={"salary": {"gross_salary": 900000.0 + idx * 10000.0}},
                headers=headers,
            )
            return r.status_code, r.json()["new_regime"]["gross_total_income"]

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(invoke_compute, range(8)))

    assert len(results) == 8
    for idx, (status_code, gross) in enumerate(results):
        assert status_code == 200
        assert gross == 900000.0 + idx * 10000.0
