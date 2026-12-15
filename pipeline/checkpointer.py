"""
pipeline/checkpointer.py
================================================================================
Persistent LangGraph checkpointer for TaxSathi (Supabase PostgreSQL).

  * DATABASE_URL not set -> in-memory MemorySaver + WARNING (nothing persists).
  * DATABASE_URL set     -> PostgresSaver on a connection pool. If the DB is
    unreachable this RAISES; it never silently falls back.

SERIALIZER ALLOWLIST
--------------------
Graph state holds Pydantic objects (Form16Schema, ITR1Schema, ...). LangGraph
currently loads unknown types from a checkpoint with a warning and has announced
that this will be blocked. We therefore pass a serializer whose allowlist is every
Pydantic model / Enum defined in tax_schemas, so checkpoints keep loading when the
default tightens (and under LANGGRAPH_STRICT_MSGPACK=true). New schema classes are
picked up automatically.

Supabase: use the "Session pooler" URI (IPv4-friendly). Avoid the transaction
pooler (port 6543) for the one-off setup(). URL-encode special characters in the
password. Packages: langgraph-checkpoint-postgres, psycopg[binary], psycopg-pool.

One-time table creation:
    python -c "from pipeline.checkpointer import setup_checkpointer; setup_checkpointer()"
================================================================================
"""

from __future__ import annotations

import enum
import inspect
import logging
import os
import threading
from typing import Any, Optional

log = logging.getLogger(__name__)

_lock = threading.Lock()
_pool: Any = None
_saver: Any = None


def _database_url() -> Optional[str]:
    url = os.getenv("DATABASE_URL", "").strip()
    return url or None


def _schema_allowlist() -> list[tuple[str, str]]:
    """(module, class) for every Pydantic model / Enum defined in tax_schemas."""
    import tax_schemas
    from pydantic import BaseModel

    return [
        (obj.__module__, obj.__name__)
        for obj in vars(tax_schemas).values()
        if inspect.isclass(obj)
        and obj.__module__ == tax_schemas.__name__
        and issubclass(obj, (BaseModel, enum.Enum))
    ]


def _build_serde():
    """Serializer allowing our schema classes; None (library default) if unsupported."""
    try:
        from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

        return JsonPlusSerializer(allowed_msgpack_modules=_schema_allowlist())
    except Exception as e:  # older langgraph without the allowlist argument
        log.warning("Could not build the schema allowlist serializer (%s); using the default.", e)
        return None


def get_checkpointer():
    """Return the process-wide checkpointer, creating it on first use."""
    global _pool, _saver

    with _lock:
        if _saver is not None:
            return _saver

        serde = _build_serde()
        url = _database_url()
        if url is None:
            from langgraph.checkpoint.memory import MemorySaver

            log.warning(
                "DATABASE_URL is not set - using in-memory MemorySaver. "
                "Sessions and paused ITR runs are lost on restart."
            )
            _saver = MemorySaver(serde=serde) if serde is not None else MemorySaver()
            return _saver

        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        pool = ConnectionPool(
            conninfo=url,
            min_size=1,
            max_size=int(os.getenv("DB_POOL_MAX", "5")),
            # Required by PostgresSaver for caller-supplied connections.
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            open=True,
        )
        try:
            pool.wait(timeout=20)
        except Exception:
            pool.close()
            raise

        _pool = pool
        _saver = PostgresSaver(pool, serde=serde) if serde is not None else PostgresSaver(pool)
        log.info("Using PostgresSaver (persistent checkpoints).")
        return _saver


def is_persistent() -> bool:
    return _pool is not None


def setup_checkpointer() -> None:
    """Create the LangGraph tables. Run once per database; safe to repeat."""
    if _database_url() is None:
        raise EnvironmentError("DATABASE_URL is not set - nothing to set up.")
    get_checkpointer().setup()
    print("LangGraph checkpoint tables are ready.")


def close_checkpointer() -> None:
    global _pool, _saver
    with _lock:
        if _pool is not None:
            _pool.close()
        _pool = None
        _saver = None