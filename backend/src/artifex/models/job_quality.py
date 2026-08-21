from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class JobQualityEvaluation(WorkspaceScoped, Base):
    __tablename__ = "job_quality_evaluations"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "raw_posting_id",
            "extraction_id",
            "rubric_version",
            name="uq_job_quality_evaluations_snapshot_extraction_rubric",
        ),
        CheckConstraint(
            "score_status IN ('scored')",
            name="ck_job_quality_evaluations_score_status",
        ),
        CheckConstraint(
            "data_record_score >= 0 AND data_record_score <= 100",
            name="ck_job_quality_evaluations_data_score",
        ),
        CheckConstraint(
            "content_quality_score >= 0 AND content_quality_score <= 100",
            name="ck_job_quality_evaluations_content_score",
        ),
        CheckConstraint(
            "extraction_evidence_score >= 0 "
            "AND extraction_evidence_score <= 100",
            name="ck_job_quality_evaluations_evidence_score",
        ),
        CheckConstraint(
            "jd_quality_score >= 0 AND jd_quality_score <= 100",
            name="ck_job_quality_evaluations_total_score",
        ),
        CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND latency_ms >= 0",
            name="ck_job_quality_evaluations_usage",
        ),
        Index(
            "ix_job_quality_evaluations_job_version_created",
            "workspace_id",
            "job_version_id",
            "created_at",
        ),
        Index(
            "ix_job_quality_evaluations_extraction",
            "workspace_id",
            "extraction_id",
        ),
    )

    evaluation_id: Mapped[str] = mapped_column(String, primary_key=True)
    raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="CASCADE"),
        nullable=False,
    )
    cleaned_posting_id: Mapped[str] = mapped_column(
        ForeignKey("cleaned_job_postings.cleaned_posting_id", ondelete="CASCADE"),
        nullable=False,
    )
    extraction_id: Mapped[str] = mapped_column(
        ForeignKey("extraction_runs.extraction_id", ondelete="CASCADE"),
        nullable=False,
    )
    job_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("job_versions.job_version_id", ondelete="SET NULL")
    )
    rubric_version: Mapped[str] = mapped_column(String(100), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(50), nullable=False)
    score_scope: Mapped[str] = mapped_column(String(50), nullable=False)
    score_status: Mapped[str] = mapped_column(String(30), nullable=False)
    data_record_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False
    )
    content_quality_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False
    )
    extraction_evidence_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False
    )
    jd_quality_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False
    )
    graph_eligibility: Mapped[bool] = mapped_column(Boolean, nullable=False)
    allow_formal_graph_publish: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(50), nullable=False)
    evaluator_version: Mapped[str] = mapped_column(String(50), nullable=False)
    llm_assessment: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    evaluation_result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    raw_response: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = ["JobQualityEvaluation"]
