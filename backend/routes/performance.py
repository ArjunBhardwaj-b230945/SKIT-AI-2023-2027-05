import os
import time
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from controllers.database_ops import get_schema_migration_status
from controllers.itr_pipeline import validate_cbdt_rules
from controllers.tax_computation import calculate_and_compare_taxes
from database import check_database_connectivity, get_db
from middleware.auth import get_current_admin, get_current_user
from middleware.performance import performance_monitor
from schemas.itr_pipeline import CBDTValidationRequest
from schemas.tax_computation import (
    ChapterVIADeductionsInput,
    SalaryIncomeInput,
    TaxesPaidInput,
    TaxComputationRequest,
)

router = APIRouter(prefix="/performance", tags=["API Testing & Performance"])


class BenchmarkResultItem(BaseModel):
    subsystem: str
    iterations: int
    total_ms: float
    avg_ms: float
    status: str


class BenchmarkSuiteResponse(BaseModel):
    overall_status: str
    total_elapsed_ms: float
    benchmarks: list[BenchmarkResultItem]
    sla_threshold_ms: float = Field(default=250.0)
    within_sla: bool


@router.get(
    "/metrics",
    summary="Get live API latency and error-rate metrics",
    description="Returns per-endpoint request counts, error percentages, min/avg/max/p95 latencies.",
)
def get_performance_metrics() -> dict[str, Any]:
    """Expose collected API response-time and error telemetry."""
    return performance_monitor.get_snapshot()


@router.post(
    "/metrics/reset",
    summary="Reset API performance counters (Admin only)",
)
def reset_performance_metrics(
    _: dict = Depends(get_current_admin),
) -> dict[str, str]:
    """Clear accumulated endpoint telemetry counters."""
    performance_monitor.reset()
    return {"message": "Performance metrics reset successfully"}


@router.post(
    "/benchmark",
    response_model=BenchmarkSuiteResponse,
    status_code=status.HTTP_200_OK,
    summary="Run internal backend subsystem benchmark",
    description="Measures execution latency of database ping, tax calculation engine, and CBDT rules validator.",
)
def run_subsystem_benchmark(
    iterations: int = 25,
    _: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BenchmarkSuiteResponse:
    """Execute repeatable micro-benchmarks across core backend components."""
    iters = max(1, min(iterations, 200))
    benchmarks: list[BenchmarkResultItem] = []
    suite_start = time.perf_counter()

    # 1. Database round-trip latency
    db_start = time.perf_counter()
    for _ in range(iters):
        db.execute(text("SELECT 1"))
    db_ms = (time.perf_counter() - db_start) * 1000.0
    benchmarks.append(
        BenchmarkResultItem(
            subsystem="database_query_ping",
            iterations=iters,
            total_ms=round(db_ms, 2),
            avg_ms=round(db_ms / iters, 3),
            status="pass",
        )
    )

    # 2. Tax computation engine benchmark
    comp_req = TaxComputationRequest(
        assessment_year="2025-26",
        financial_year="2024-25",
        salary=SalaryIncomeInput(gross_salary=1500000.0, hra_received=150000.0, actual_rent_paid=180000.0),
        deductions=ChapterVIADeductionsInput(section_80c=150000.0, section_80d_self_family=25000.0),
        taxes_paid=TaxesPaidInput(tds_salary=120000.0),
    )
    tax_start = time.perf_counter()
    for _ in range(iters):
        calculate_and_compare_taxes(comp_req)
    tax_ms = (time.perf_counter() - tax_start) * 1000.0
    benchmarks.append(
        BenchmarkResultItem(
            subsystem="tax_computation_engine",
            iterations=iters,
            total_ms=round(tax_ms, 2),
            avg_ms=round(tax_ms / iters, 3),
            status="pass",
        )
    )

    # 3. CBDT rules validator benchmark
    cbdt_req = CBDTValidationRequest(
        pan="ABCDE1234F",
        aadhaar_number="1234",
        bank_account_number="987654321012",
        bank_ifsc="HDFC0001234",
        gross_total_income=1500000.0,
        regime="new",
        tds_claimed=120000.0,
        tds_in_26as=120000.0,
    )
    cbdt_start = time.perf_counter()
    for _ in range(iters):
        validate_cbdt_rules(cbdt_req)
    cbdt_ms = (time.perf_counter() - cbdt_start) * 1000.0
    benchmarks.append(
        BenchmarkResultItem(
            subsystem="cbdt_validation_engine",
            iterations=iters,
            total_ms=round(cbdt_ms, 2),
            avg_ms=round(cbdt_ms / iters, 3),
            status="pass",
        )
    )

    total_elapsed = round((time.perf_counter() - suite_start) * 1000.0, 2)
    within_sla = all(b.avg_ms <= 250.0 for b in benchmarks)

    return BenchmarkSuiteResponse(
        overall_status="healthy" if within_sla else "degraded",
        total_elapsed_ms=total_elapsed,
        benchmarks=benchmarks,
        sla_threshold_ms=250.0,
        within_sla=within_sla,
    )


@router.get(
    "/slow-routes",
    summary="Identify slow API endpoints exceeding SLA latency threshold",
    description="Surfaces endpoints whose p95 or average latency exceeds threshold_ms for optimization.",
)
def get_slow_routes_report(
    threshold_ms: float = Query(default=100.0, ge=1.0, le=10000.0),
) -> dict[str, Any]:
    """Return endpoints exceeding the target latency threshold."""
    slow_routes = performance_monitor.get_slow_routes(threshold_ms=threshold_ms)
    return {
        "threshold_ms": threshold_ms,
        "slow_route_count": len(slow_routes),
        "slow_routes": slow_routes,
    }


@router.get(
    "/system-readiness",
    summary="Comprehensive backend readiness and SLA compliance report",
    description="Checks database driver connectivity, pending migrations, JWT config, and runtime error budget.",
)
def get_system_readiness(
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Evaluate production and integration readiness across all backend subsystems."""
    db_status = check_database_connectivity()
    schema_status = get_schema_migration_status(db)
    perf_snapshot = performance_monitor.get_snapshot()

    jwt_configured = bool(os.getenv("JWT_SECRET"))
    gemini_configured = bool(os.getenv("GEMINI_API_KEY"))

    ready = (
        db_status.get("status") == "connected"
        and len(schema_status.get("missing_tables", [])) == 0
        and jwt_configured
    )

    return {
        "ready": ready,
        "database": {
            "status": db_status.get("status"),
            "driver": db_status.get("driver"),
            "latency_ms": db_status.get("latency_ms"),
        },
        "schema": {
            "migrations_up_to_date": schema_status.get("migrations_up_to_date"),
            "current_alembic_revision": schema_status.get("current_alembic_revision"),
            "expected_head_revision": schema_status.get("expected_head_revision"),
            "missing_tables": schema_status.get("missing_tables"),
        },
        "configuration": {
            "jwt_secret_configured": jwt_configured,
            "gemini_api_configured": gemini_configured,
        },
        "telemetry": {
            "total_requests": perf_snapshot.get("total_requests", 0),
            "overall_error_rate_percent": perf_snapshot.get("overall_error_rate_percent", 0.0),
            "overall_avg_latency_ms": perf_snapshot.get("overall_avg_latency_ms", 0.0),
        },
    }
