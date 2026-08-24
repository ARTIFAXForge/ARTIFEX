from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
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
    PENDING_PROBE = "pending_probe"
    ACTIVE = "active"
    DEGRADED = "degraded"
    PAUSED = "paused"
    AUTHORIZATION_REQUIRED = "authorization_required"
    UNSUPPORTED = "unsupported"
    # Kept for API/database compatibility with existing non-crawl sources.
    INACTIVE = "inactive"
    ARCHIVED = "archived"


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
            "status IN ('pending_probe', 'active', 'degraded', 'paused', "
            "'authorization_required', 'unsupported', 'inactive', 'archived')",
            name="ck_data_sources_status",
        ),
        CheckConstraint(
            "status_before_archive IS NULL OR status_before_archive IN "
            "('pending_probe', 'active', 'degraded', 'paused', "
            "'authorization_required', 'unsupported', 'inactive')",
            name="ck_data_sources_status_before_archive",
        ),
        CheckConstraint(
            "crawl_interval_seconds >= 300 AND crawl_interval_seconds <= 604800",
            name="ck_data_sources_crawl_interval",
        ),
        CheckConstraint(
            "health_score >= 0 AND health_score <= 1",
            name="ck_data_sources_health_score",
        ),
        CheckConstraint(
            "consecutive_failures >= 0",
            name="ck_data_sources_consecutive_failures",
        ),
        Index(
            "ix_data_sources_next_discovery",
            "workspace_id",
            "crawl_enabled",
            "next_discovery_at",
        ),
        Index("ix_data_sources_active_profile_id", "active_profile_id"),
    )

    source_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    base_url: Mapped[str | None] = mapped_column(Text)
    allowed_domains: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        # PostgreSQL coerces this literal to JSONB, while keeping the model's
        # metadata compilable by the repository's SQLite scope tests.
        server_default=text("'[]'"),
    )
    crawl_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    crawl_interval_seconds: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=3600,
        server_default=text("3600"),
    )
    active_profile_id: Mapped[str | None] = mapped_column(
        ForeignKey(
            "crawl_profiles.profile_id",
            name="fk_data_sources_active_profile_id_crawl_profiles",
            ondelete="SET NULL",
            use_alter=True,
        ),
        nullable=True,
    )
    license: Mapped[str | None] = mapped_column(String(100))
    trust_level: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default=DataSourceStatus.ACTIVE.value
    )
    status_before_archive: Mapped[str | None] = mapped_column(String(30))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    health_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 4),
        nullable=False,
        default=Decimal("1"),
        server_default=text("1"),
    )
    consecutive_failures: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    last_probe_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_discovery_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_discovery_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class DataSourceJobArchiveState(WorkspaceScoped, Base):
    """Original job state captured by a data-source archive operation."""

    __tablename__ = "data_source_job_archive_states"
    __table_args__ = (
        CheckConstraint(
            "job_status IN ('draft', 'needs_review', 'published', "
            "'archived', 'approved', 'rejected')",
            name="ck_data_source_job_archive_states_job_status",
        ),
        CheckConstraint(
            "version_review_status IN ('draft', 'needs_review', 'published', "
            "'archived', 'approved', 'rejected')",
            name="ck_data_source_job_archive_states_version_status",
        ),
        Index(
            "ix_data_source_job_archive_states_source",
            "workspace_id",
            "source_id",
        ),
    )

    source_id: Mapped[str] = mapped_column(
        ForeignKey("data_sources.source_id", ondelete="CASCADE"),
        primary_key=True,
    )
    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.job_id", ondelete="CASCADE"),
        primary_key=True,
    )
    job_version_id: Mapped[str] = mapped_column(
        ForeignKey("job_versions.job_version_id", ondelete="CASCADE"),
        nullable=False,
    )
    job_status: Mapped[str] = mapped_column(String(30), nullable=False)
    published_version: Mapped[int | None] = mapped_column(Integer)
    version_review_status: Mapped[str] = mapped_column(String(30), nullable=False)
    archived_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "Base",
    "DataSource",
    "DataSourceJobArchiveState",
    "DataSourceStatus",
    "SourceType",
    "TrustLevel",
]
