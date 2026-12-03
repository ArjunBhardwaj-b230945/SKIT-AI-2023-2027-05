from datetime import datetime, timezone
import json
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base

if TYPE_CHECKING:
    from models.user import User


class DocumentUploadModel(Base):
    """
    SQLAlchemy model storing parsed tax documents (Form 16, Form 26AS, AIS/TIS).
    Persists extracted PAN, employer TAN, TDS summary, and full JSON payload.
    """
    __tablename__ = "document_uploads"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
        autoincrement=True,
    )

    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    document_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        index=True,
        comment="form16 | form26as | ais | tis",
    )

    file_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    assessment_year: Mapped[str] = mapped_column(
        String(9),
        nullable=False,
        index=True,
    )

    financial_year: Mapped[str] = mapped_column(
        String(9),
        nullable=False,
    )

    extracted_pan: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
        index=True,
    )

    employer_tan: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
    )

    gross_amount: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
    )

    tds_amount: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
    )

    parse_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="parsed",
        comment="pending | parsed | validated | failed",
    )

    parsed_payload: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="JSON string containing full extracted document schema fields",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    user: Mapped["User"] = relationship(
        "User",
        back_populates="document_uploads",
    )

    def get_parsed_dict(self) -> dict[str, Any] | None:
        """Deserialize stored JSON payload safely."""
        if not self.parsed_payload:
            return None
        try:
            return json.loads(self.parsed_payload)
        except (ValueError, TypeError):
            return None


class ITRPipelineSessionModel(Base):
    """
    SQLAlchemy model persisting stateful ITR generation pipeline sessions.
    Supports human-in-the-loop interrupts (PAN mismatch / CBDT errors) and resumption.
    """
    __tablename__ = "itr_pipeline_sessions"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
        autoincrement=True,
    )

    thread_id: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        nullable=False,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="in_progress",
        index=True,
        comment="in_progress | interrupted | complete | incomplete | error",
    )

    interrupted: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="True if paused for human correction, else False",
    )

    interrupt_node: Mapped[str | None] = mapped_column(
        String(60),
        nullable=True,
    )

    interrupt_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    loop_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    input_payload: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="JSON snapshot of Form16, Form26AS, and user info inputs",
    )

    draft_itr_payload: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="JSON snapshot of mapped ITR-1 fields (Part A, B, C, D)",
    )

    validation_flags: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="JSON list of CBDT validation flags",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    user: Mapped["User"] = relationship(
        "User",
        back_populates="itr_pipeline_sessions",
    )
