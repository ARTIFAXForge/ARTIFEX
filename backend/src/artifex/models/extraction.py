from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class ExtractionStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ExtractionRevisionSource(StrEnum):
    AI = "ai"
    HUMAN = "human"
    IMPORT = "import"
    RESTORE = "restore"


class ExtractionRun(WorkspaceScoped, Base):
    __tablename__ = "extraction_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_extraction_runs_status",
        ),
        CheckConstraint(
            "input_tokens IS NULL OR input_tokens >= 0",
            name="ck_extraction_runs_input_tokens",
        ),
        CheckConstraint(
            "output_tokens IS NULL OR output_tokens >= 0",
            name="ck_extraction_runs_output_tokens",
        ),
        CheckConstraint(
            "latency_ms IS NULL OR latency_ms >= 0",
            name="ck_extraction_runs_latency_ms",
        ),
        Index(
            "ix_extraction_runs_raw_posting_created_at",
            "raw_posting_id",
            "created_at",
        ),
        Index(
            "ix_extraction_runs_fingerprint_status",
            "extraction_fingerprint",
            "status",
        ),
        Index(
            "ix_extraction_runs_visible_created_at",
            "workspace_id",
            "created_at",
            "extraction_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_extraction_runs_succeeded_fingerprint",
            "workspace_id",
            "extraction_fingerprint",
            unique=True,
            postgresql_where=text(
                "status = 'succeeded' AND extraction_fingerprint <> 'legacy'"
            ),
        ),
    )

    extraction_id: Mapped[str] = mapped_column(String, primary_key=True)
    raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="CASCADE"),
        nullable=False,
    )
    cleaned_posting_id: Mapped[str] = mapped_column(
        ForeignKey("cleaned_job_postings.cleaned_posting_id", ondelete="CASCADE"),
        nullable=False,
    )
    job_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("job_versions.job_version_id", ondelete="SET NULL")
    )
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(50), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(50), nullable=False)
    extraction_fingerprint: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    base_revision_id: Mapped[str | None] = mapped_column(String)
    source_revision_id: Mapped[str | None] = mapped_column(String)
    source_content_digest: Mapped[str | None] = mapped_column(String(64))
    normalizer_version: Mapped[str | None] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    parsed_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    raw_response: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExtractionRevision(WorkspaceScoped, Base):
    __tablename__ = "extraction_revisions"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "resource_type",
            "resource_id",
            "revision_no",
            name="uq_extraction_revisions_workspace_job_revision",
        ),
        CheckConstraint(
            "resource_type = 'job'",
            name="ck_extraction_revisions_resource_type",
        ),
        CheckConstraint(
            "revision_no > 0",
            name="ck_extraction_revisions_revision_no",
        ),
        CheckConstraint(
            "source IN ('ai', 'human', 'import', 'restore')",
            name="ck_extraction_revisions_source",
        ),
        CheckConstraint(
            "char_length(payload_digest) = 64",
            name="ck_extraction_revisions_payload_digest",
        ),
        Index(
            "ix_extraction_revisions_workspace_job_created",
            "workspace_id",
            "resource_type",
            "resource_id",
            "created_at",
        ),
        Index(
            "ix_extraction_revisions_workspace_job_digest",
            "workspace_id",
            "resource_type",
            "resource_id",
            "payload_digest",
        ),
    )

    quality_status: Mapped[str | None] = mapped_column(String(16))
    quality_owner: Mapped[str | None] = mapped_column(String(200))
    quality_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    quality_attempt: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    quality_retries: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    quality_error: Mapped[str | None] = mapped_column(Text)

    revision_id: Mapped[str] = mapped_column(String, primary_key=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.job_id", ondelete="CASCADE"),
        nullable=False,
    )
    resource_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="job", server_default="job"
    )
    resource_id: Mapped[str] = mapped_column(String, nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_revision_id: Mapped[str | None] = mapped_column(String)
    restored_from_revision_id: Mapped[str | None] = mapped_column(String)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("extraction_runs.extraction_id", ondelete="SET NULL")
    )
    created_by: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    change_reason: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    payload_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(50), nullable=False)
    normalizer_version: Mapped[str] = mapped_column(String(50), nullable=False)
    diff_version: Mapped[str] = mapped_column(String(50), nullable=False)
    source_revision_id: Mapped[str | None] = mapped_column(String)
    source_content_digest: Mapped[str | None] = mapped_column(String(64))
    diff_from_parent: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    diff_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ExtractionRevisionIdempotency(WorkspaceScoped, Base):
    __tablename__ = "extraction_revision_idempotency"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "job_id",
            "idempotency_key",
            name="uq_extraction_revision_idempotency_workspace_job_key",
        ),
        Index(
            "ix_extraction_revision_idempotency_revision",
            "revision_id",
        ),
    )

    request_id: Mapped[str] = mapped_column(String, primary_key=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.job_id", ondelete="CASCADE"),
        nullable=False,
    )
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    revision_id: Mapped[str | None] = mapped_column(String)
    changed: Mapped[bool] = mapped_column(nullable=False)
    response: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Evidence(WorkspaceScoped, Base):
    __tablename__ = "evidences"
    __table_args__ = (
        UniqueConstraint(
            "extraction_id",
            "segment_id",
            name="uq_evidences_extraction_segment",
        ),
        CheckConstraint(
            "(start_offset IS NULL AND end_offset IS NULL) OR "
            "(start_offset >= 0 AND end_offset > start_offset)",
            name="ck_evidences_offsets",
        ),
        CheckConstraint(
            "source_order >= 0",
            name="ck_evidences_source_order",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_evidences_confidence",
        ),
    )

    evidence_id: Mapped[str] = mapped_column(String, primary_key=True)
    extraction_id: Mapped[str] = mapped_column(
        ForeignKey("extraction_runs.extraction_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cleaned_posting_id: Mapped[str] = mapped_column(
        ForeignKey("cleaned_job_postings.cleaned_posting_id", ondelete="CASCADE"),
        nullable=False,
    )
    segment_id: Mapped[str] = mapped_column(String(100), nullable=False)
    start_offset: Mapped[int | None] = mapped_column(Integer)
    end_offset: Mapped[int | None] = mapped_column(Integer)
    text_span: Mapped[str] = mapped_column(Text, nullable=False)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_order: Mapped[int] = mapped_column(Integer, nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    extractor_version: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "Evidence",
    "ExtractionRevision",
    "ExtractionRevisionIdempotency",
    "ExtractionRevisionSource",
    "ExtractionRun",
    "ExtractionStatus",
]
