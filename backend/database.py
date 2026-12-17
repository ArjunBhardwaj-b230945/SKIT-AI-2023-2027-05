from contextlib import contextmanager
import importlib
import os
from pathlib import Path
import ssl
import time
from typing import Any, Generator
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, declarative_base, sessionmaker

# Ensure backend/.env is loaded even when database.py is imported directly (e.g., via Alembic or CLI scripts).
_BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(_BACKEND_DIR / ".env")
load_dotenv(_BACKEND_DIR.parent / ".env")

RAW_DATABASE_URL = os.getenv("DATABASE_URL")

if not RAW_DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL is missing. Configure it in your .env file."
    )


def _module_available(module_name: str) -> bool:
    """Return True if a DBAPI driver module imports without DLL or import errors."""
    try:
        importlib.import_module(module_name)
        return True
    except (ImportError, OSError):
        return False


def resolve_database_url_and_connect_args(
    raw_url: str,
    preferred_driver: str | None = None,
) -> tuple[str, dict[str, Any], str]:
    """
    Normalize DATABASE_URL across PostgreSQL drivers (psycopg vs pure-Python pg8000).
    - Respects explicit DB_DRIVER ('pg8000' or 'psycopg') when set.
    - Falls back automatically from psycopg to pg8000 if psycopg DLL loading is blocked
      (e.g., Windows Smart App Control) and pg8000 is installed.
    - Translates '?sslmode=require' into an SSLContext for pg8000 compatibility.
    """
    parsed = urlparse(raw_url)
    scheme = parsed.scheme.lower()
    connect_args: dict[str, Any] = {}

    if scheme.startswith("sqlite"):
        return raw_url, {"check_same_thread": False}, "sqlite"

    if not scheme.startswith("postgresql"):
        return raw_url, connect_args, scheme

    driver = "psycopg"
    if "+pg8000" in scheme:
        driver = "pg8000"
    elif "+psycopg" in scheme:
        driver = "psycopg"

    override = (preferred_driver or os.getenv("DB_DRIVER", "")).strip().lower()
    if override in {"pg8000", "psycopg"}:
        driver = override
    elif driver == "psycopg" and not _module_available("psycopg") and _module_available("pg8000"):
        driver = "pg8000"

    target_scheme = f"postgresql+{driver}"
    query_pairs = parse_qsl(parsed.query, keep_blank_values=True)

    if driver == "pg8000":
        filtered_pairs = []
        ssl_mode = None
        for key, value in query_pairs:
            if key.lower() == "sslmode":
                ssl_mode = value.lower()
            else:
                filtered_pairs.append((key, value))
        if ssl_mode in {"require", "verify-ca", "verify-full"}:
            ctx = ssl.create_default_context()
            if ssl_mode == "require":
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            connect_args["ssl_context"] = ctx
        new_query = urlencode(filtered_pairs)
    else:
        new_query = parsed.query

    resolved_url = urlunparse(
        (target_scheme, parsed.netloc, parsed.path, parsed.params, new_query, parsed.fragment)
    )
    return resolved_url, connect_args, driver


DATABASE_URL, _RESOLVED_CONNECT_ARGS, ACTIVE_DB_DRIVER = resolve_database_url_and_connect_args(
    RAW_DATABASE_URL
)

# Refined connection pool configuration based on database dialect
engine_kwargs: dict[str, Any] = {
    "pool_pre_ping": True,  # Verify connectivity before checkout to drop dead connections
}

if _RESOLVED_CONNECT_ARGS:
    engine_kwargs["connect_args"] = _RESOLVED_CONNECT_ARGS

if not DATABASE_URL.startswith("sqlite"):
    # Production-grade PostgreSQL connection pooling
    engine_kwargs.update({
        "pool_size": int(os.getenv("DB_POOL_SIZE", "10")),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "20")),
        "pool_recycle": int(os.getenv("DB_POOL_RECYCLE", "3600")),  # Recycle connections after 1 hour
        "pool_timeout": int(os.getenv("DB_POOL_TIMEOUT", "30")),
    })

engine = create_engine(
    DATABASE_URL,
    **engine_kwargs,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)

Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    """Dependency injection generator yielding an isolated database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """
    Transactional context manager for transactional database operations.
    Automatically commits on success or rolls back on any encountered exception.
    """
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database_connectivity() -> dict[str, Any]:
    """
    Execute a latency ping and retrieve pool diagnostics for health monitoring.
    """
    start_time = time.perf_counter()
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

        pool = engine.pool
        pool_status = {
            "size": pool.size() if hasattr(pool, "size") else 0,
            "checked_in": pool.checkedin() if hasattr(pool, "checkedin") else 0,
            "checked_out": pool.checkedout() if hasattr(pool, "checkedout") else 0,
            "overflow": pool.overflow() if hasattr(pool, "overflow") else 0,
        }

        return {
            "status": "connected",
            "driver": ACTIVE_DB_DRIVER,
            "latency_ms": latency_ms,
            "pool": pool_status,
        }
    except Exception as exc:
        return {
            "status": "disconnected",
            "driver": ACTIVE_DB_DRIVER,
            "error": str(exc),
            "pool": None,
        }
