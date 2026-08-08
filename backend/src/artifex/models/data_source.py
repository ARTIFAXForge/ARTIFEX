from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import Base, WorkspaceScoped


class SourceType(StrEnum):
    JOB_BOARD = "job_board"
    COMPANY_SITE = "company_site"
    PUBLIC_DATASET = "public_dataset"
    INDUSTRY_REPORT = "industry_report"
    TECHNICAL_COMMUNITY = "technical_community"
    MANUAL = "manual"
    RESUME_SAMPLE = "resume_sample"


class TrustLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class DataSourceStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class DataSource(WorkspaceScoped, Base):
    __tablename__ = "data_sources"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "name",
            "source_type",
            name="uq_data_sources_name_type",
        ),
        CheckConstraint(
            "source_type IN ('job_board', 'company_site', 'public_dataset', "
            "'industry_report', 'technical_community', 'manual', 'resume_sample')",
            name="ck_data_sources_source_type",
        ),
        CheckConstraint(
            "trust_level IN ('low', 'medium', 'high')",
            name="ck_data_sources_trust_level",
        ),
        CheckConstraint(
            "status IN ('active', 'inactive')",
            name="ck_data_sources_status",
        ),
    )

    source_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    base_url: Mapped[str | None] = mapped_column(Text)
    license: Mapped[str | None] = mapped_column(String(100))
    trust_level: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=DataSourceStatus.ACTIVE.value
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
