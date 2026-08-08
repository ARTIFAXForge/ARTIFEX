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
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ExtractionRun(WorkspaceScoped, Base):
    __tablename__ = "extraction_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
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


__all__ = ["Evidence", "ExtractionRun", "ExtractionStatus"]
