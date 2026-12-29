from datetime import datetime, timezone
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base

if TYPE_CHECKING:
    from models.tax_record import TaxRecord
    from models.chat import ChatMessageModel
    from models.tax_profile import TaxProfileModel
    from models.audit_log import AuditLogModel
    from models.itr_filing import ITRFilingModel
    from models.itr_pipeline import DocumentUploadModel, ITRPipelineSessionModel


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False,
    )

    password: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="user",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    tax_records: Mapped[list["TaxRecord"]] = relationship(
        "TaxRecord",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    chat_messages: Mapped[list["ChatMessageModel"]] = relationship(
        "ChatMessageModel",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    tax_profiles: Mapped[list["TaxProfileModel"]] = relationship(
        "TaxProfileModel",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    audit_logs: Mapped[list["AuditLogModel"]] = relationship(
        "AuditLogModel",
        back_populates="user",
        passive_deletes=True,
    )

    itr_filings: Mapped[list["ITRFilingModel"]] = relationship(
        "ITRFilingModel",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    document_uploads: Mapped[list["DocumentUploadModel"]] = relationship(
        "DocumentUploadModel",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    itr_pipeline_sessions: Mapped[list["ITRPipelineSessionModel"]] = relationship(
        "ITRPipelineSessionModel",
        back_populates="user",
        cascade="all, delete-orphan",
    )
