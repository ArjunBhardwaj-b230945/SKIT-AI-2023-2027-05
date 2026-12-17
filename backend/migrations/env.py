import os
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import engine_from_config
from sqlalchemy import pool

# Load environment variables from backend/.env BEFORE importing database.
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

from database import Base, resolve_database_url_and_connect_args

# Import models so their tables are registered with Base.metadata.
from models.user import User  # noqa: E402, F401
from models.tax_record import TaxRecord  # noqa: E402, F401
from models.chat import ChatMessageModel  # noqa: E402, F401
from models.tax_profile import TaxProfileModel  # noqa: E402, F401
from models.audit_log import AuditLogModel  # noqa: E402, F401
from models.itr_filing import ITRFilingModel  # noqa: E402, F401
from models.itr_pipeline import DocumentUploadModel, ITRPipelineSessionModel  # noqa: E402, F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

database_url = os.getenv("DATABASE_URL")

if not database_url:
    raise RuntimeError(
        "DATABASE_URL is missing. Configure it in backend/.env "
        "before running database migrations."
    )

resolved_url, resolved_connect_args, _ = resolve_database_url_and_connect_args(database_url)

# Escape percent characters for ConfigParser interpolation.
config.set_main_option(
    "sqlalchemy.url",
    resolved_url.replace("%", "%%"),
)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Generate migration SQL without creating an engine connection."""
    url = config.get_main_option("sqlalchemy.url")

    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations using a live database connection."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=resolved_connect_args,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
