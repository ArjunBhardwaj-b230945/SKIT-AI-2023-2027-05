from datetime import datetime, timezone
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

# Load environment variables before importing database configuration.
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

from database import engine
from middleware.performance import RequestTimingMiddleware
from middleware.rate_limiter import RateLimitMiddleware
from routes.auth import router as auth_router
from routes.protected import router as protected_router
from routes.tax_record import router as tax_record_router
from routes.chat import router as chat_router
from routes.audit import router as audit_router
from routes.tax_computation import router as tax_computation_router
from routes.application_data import router as application_data_router
from routes.itr_pipeline import router as itr_pipeline_router
from routes.performance import router as performance_router

app = FastAPI(
    title="Final Year Project API",
    description=(
        "FastAPI backend with JWT authentication, "
        "user management, PostgreSQL, and database migrations."
    ),
    version="1.0.0",
)

# Attach rate limiter (inner) and request latency & correlation ID middleware (outer).
app.add_middleware(RateLimitMiddleware)
app.add_middleware(RequestTimingMiddleware)

# Configure CORS using environment variables, with safe local dev defaults for frontend integration.
# Example: CORS_ORIGINS=http://localhost:3000,http://localhost:5173
default_dev_origins = (
    "http://localhost:3000,http://localhost:5173,"
    "http://127.0.0.1:3000,http://127.0.0.1:5173"
)
cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", default_dev_origins).split(",")
    if origin.strip()
]

if cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "X-Process-Time-Ms", "Content-Disposition"],
    )


# ==============================================================================
# GLOBAL STANDARDIZED ERROR HANDLERS
# ==============================================================================

def _build_error_payload(
    request: Request,
    status_code: int,
    detail: object,
    error_type: str,
) -> dict:
    return {
        "success": False,
        "code": status_code,
        "error": error_type,
        "detail": detail,
        "request_id": getattr(request.state, "request_id", None),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content=_build_error_payload(request, exc.status_code, exc.detail, "HTTPException"),
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=_build_error_payload(
            request,
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            exc.errors(),
            "ValidationError",
        ),
    )


@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_exception_handler(request: Request, exc: SQLAlchemyError):
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content=_build_error_payload(
            request,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Database operation failed or is temporarily unavailable",
            "DatabaseError",
        ),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=_build_error_payload(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "An unexpected internal server error occurred",
            "InternalServerError",
        ),
    )


@app.get("/", tags=["General"])
def root():
    """Return basic API information."""
    return {
        "message": "Final Year Project API is running",
        "version": app.version,
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health", tags=["Health"])
def health_check():
    """Check whether the application can reach PostgreSQL."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "database": "connected",
        }

    except SQLAlchemyError:
        return {
            "status": "unhealthy",
            "database": "unavailable",
        }


# Register authentication, user-management, tax data, chat, audit, computation, application data, pipeline, and performance endpoints.
app.include_router(auth_router)
app.include_router(protected_router)
app.include_router(tax_record_router)
app.include_router(chat_router)
app.include_router(audit_router)
app.include_router(tax_computation_router)
app.include_router(application_data_router)
app.include_router(itr_pipeline_router)
app.include_router(performance_router)
