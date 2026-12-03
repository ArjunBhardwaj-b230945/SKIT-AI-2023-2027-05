"""Add document_uploads and itr_pipeline_sessions tables

Revision ID: 005_add_itr_pipeline_docs
Revises: 004_finalize_application_data
Create Date: 2026-12-03 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "005_add_itr_pipeline_docs"
down_revision: Union[str, None] = "004_finalize_application_data"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "document_uploads",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("document_type", sa.String(length=30), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("assessment_year", sa.String(length=9), nullable=False),
        sa.Column("financial_year", sa.String(length=9), nullable=False),
        sa.Column("extracted_pan", sa.String(length=10), nullable=True),
        sa.Column("employer_tan", sa.String(length=10), nullable=True),
        sa.Column("gross_amount", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("tds_amount", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("parse_status", sa.String(length=20), nullable=False, server_default="parsed"),
        sa.Column("parsed_payload", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_document_uploads_id"), "document_uploads", ["id"], unique=False)
    op.create_index(op.f("ix_document_uploads_user_id"), "document_uploads", ["user_id"], unique=False)
    op.create_index(op.f("ix_document_uploads_document_type"), "document_uploads", ["document_type"], unique=False)
    op.create_index(op.f("ix_document_uploads_assessment_year"), "document_uploads", ["assessment_year"], unique=False)
    op.create_index(op.f("ix_document_uploads_extracted_pan"), "document_uploads", ["extracted_pan"], unique=False)

    op.create_table(
        "itr_pipeline_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("thread_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="in_progress"),
        sa.Column("interrupted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("interrupt_node", sa.String(length=60), nullable=True),
        sa.Column("interrupt_message", sa.Text(), nullable=True),
        sa.Column("loop_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_payload", sa.Text(), nullable=True),
        sa.Column("draft_itr_payload", sa.Text(), nullable=True),
        sa.Column("validation_flags", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("thread_id"),
    )
    op.create_index(op.f("ix_itr_pipeline_sessions_id"), "itr_pipeline_sessions", ["id"], unique=False)
    op.create_index(op.f("ix_itr_pipeline_sessions_thread_id"), "itr_pipeline_sessions", ["thread_id"], unique=True)
    op.create_index(op.f("ix_itr_pipeline_sessions_user_id"), "itr_pipeline_sessions", ["user_id"], unique=False)
    op.create_index(op.f("ix_itr_pipeline_sessions_status"), "itr_pipeline_sessions", ["status"], unique=False)


def downgrade() -> None:
    op.drop_table("itr_pipeline_sessions")
    op.drop_table("document_uploads")
