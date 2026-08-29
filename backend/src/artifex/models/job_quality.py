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


_LEGACY_JD_STATUS_SCORE_SHAPE = (
    "((score_status = 'scored' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND temporal_score IS NOT NULL "
    "AND content_independence_score IS NOT NULL "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NOT NULL) OR "
    "(score_status = 'partial' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND (temporal_score IS NULL OR content_independence_score IS NULL) "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NULL) OR "
    "(score_status = 'not_assessed' "
    "AND (data_record_score IS NULL OR content_quality_score IS NULL "
    "OR extraction_evidence_score IS NULL) "
    "AND jd_overall_score IS NULL) OR "
    "(score_status = 'expired' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND temporal_score IS NOT NULL "
    "AND content_independence_score IS NOT NULL "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NULL))"
)

_CURRENT_JD_STATUS_SCORE_SHAPE = (
    "((score_status = 'scored' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND temporal_score IS NOT NULL "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NOT NULL) OR "
    "(score_status = 'partial' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND temporal_score IS NULL "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NULL) OR "
    "(score_status = 'not_assessed' "
    "AND (data_record_score IS NULL OR content_quality_score IS NULL "
    "OR extraction_evidence_score IS NULL) "
    "AND jd_overall_score IS NULL) OR "
    "(score_status = 'expired' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND temporal_score IS NOT NULL "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NULL))"
)

_JD_STATUS_SCORES_CHECK = (
    "score_scope != 'as_of_comprehensive' OR "
    "(score_policy_version IS NOT NULL AND score_as_of IS NOT NULL AND "
    "((score_policy_version = 'jd-overall-policy-v2' AND "
    + _LEGACY_JD_STATUS_SCORE_SHAPE
    + ") OR ((score_policy_version = 'jd-overall-policy-v3' OR "
    "score_policy_version = 'jd-overall-policy-v4') AND "
    + _CURRENT_JD_STATUS_SCORE_SHAPE
    + ")))"
)


class JobQualityEvaluation(WorkspaceScoped, Base):
    __tablename__ = "job_quality_evaluations"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "raw_posting_id",
            "extraction_id",
            "rubric_version",
            "model_name",
            "prompt_version",
            "evaluator_version",
            "score_policy_version",
            name="uq_job_quality_evaluations_versioned_snapshot",
        ),
        CheckConstraint(
            "score_status IN ('scored', 'partial', 'not_assessed', 'expired')",
            name="ck_job_quality_evaluations_score_status",
        ),
        CheckConstraint(
            "data_record_score IS NULL OR "
            "(data_record_score >= 0 AND data_record_score <= 100)",
            name="ck_job_quality_evaluations_data_score",
        ),
        CheckConstraint(
            "content_quality_score IS NULL OR "
            "(content_quality_score >= 0 AND content_quality_score <= 100)",
            name="ck_job_quality_evaluations_content_score",
        ),
        CheckConstraint(
            "extraction_evidence_score IS NULL OR "
            "(extraction_evidence_score >= 0 "
            "AND extraction_evidence_score <= 100)",
            name="ck_job_quality_evaluations_evidence_score",
        ),
        CheckConstraint(
            "temporal_score IS NULL OR "
            "(temporal_score >= 0 AND temporal_score <= 100)",
            name="ck_job_quality_evaluations_temporal_score",
        ),
        CheckConstraint(
            "content_independence_score IS NULL OR "
            "(content_independence_score >= 0 "
            "AND content_independence_score <= 100)",
            name="ck_job_quality_evaluations_independence_score",
        ),
        CheckConstraint(
            "jd_snapshot_quality_score IS NULL OR "
            "(jd_snapshot_quality_score >= 0 "
            "AND jd_snapshot_quality_score <= 100)",
            name="ck_job_quality_evaluations_snapshot_score",
        ),
        CheckConstraint(
            "jd_overall_score IS NULL OR "
            "(jd_overall_score >= 0 AND jd_overall_score <= 100)",
            name="ck_job_quality_evaluations_overall_score",
        ),
        CheckConstraint(
            "valid_until IS NULL OR "
            "(score_as_of IS NOT NULL AND "
            "((score_status = 'expired' AND valid_until <= score_as_of) OR "
            "(score_status <> 'expired' AND valid_until > score_as_of)))",
            name="ck_job_quality_evaluations_validity_window",
        ),
        CheckConstraint(
            _JD_STATUS_SCORES_CHECK,
            name="ck_job_quality_evaluations_status_scores",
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
        Index(
            "ix_job_quality_evaluations_valid_until",
            "workspace_id",
            "valid_until",
            "created_at",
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
    status_observation_id: Mapped[str | None] = mapped_column(
        ForeignKey("job_status_observations.observation_id", ondelete="SET NULL")
    )
    corpus_snapshot_id: Mapped[str | None] = mapped_column(
        ForeignKey(
            "job_content_corpus_snapshots.corpus_snapshot_id",
            ondelete="SET NULL",
        )
    )
    rubric_version: Mapped[str] = mapped_column(String(100), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(50), nullable=False)
    score_scope: Mapped[str] = mapped_column(String(50), nullable=False)
    score_status: Mapped[str] = mapped_column(String(30), nullable=False)
    score_policy_version: Mapped[str | None] = mapped_column(String(100))
    score_as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_record_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    content_quality_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    extraction_evidence_score: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 2)
    )
    temporal_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    content_independence_score: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 2)
    )
    jd_snapshot_quality_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    jd_overall_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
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


class GeneratedJobQualityEvaluation(WorkspaceScoped, Base):
    """Quality snapshot for an occupation concept created by the generator."""

    __tablename__ = "generated_job_quality_evaluations"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "job_version_id",
            "revision_id",
            "rubric_version",
            "evaluator_version",
            name="uq_generated_job_quality_versioned_snapshot",
        ),
        CheckConstraint(
            "score_scope = 'generated_role'",
            name="ck_generated_job_quality_scope",
        ),
        CheckConstraint(
            "score_status = 'scored'",
            name="ck_generated_job_quality_status",
        ),
        CheckConstraint(
            "overall_score >= 0 AND overall_score <= 100",
            name="ck_generated_job_quality_overall_score",
        ),
        CheckConstraint(
            "content_detail_score >= 0 AND content_detail_score <= 100",
            name="ck_generated_job_quality_content_score",
        ),
        CheckConstraint(
            "skill_profile_score >= 0 AND skill_profile_score <= 100",
            name="ck_generated_job_quality_skill_score",
        ),
        CheckConstraint(
            "direction_alignment_score >= 0 AND direction_alignment_score <= 100",
            name="ck_generated_job_quality_alignment_score",
        ),
        Index(
            "ix_generated_job_quality_job_version_created",
            "workspace_id",
            "job_version_id",
            "created_at",
        ),
    )

    evaluation_id: Mapped[str] = mapped_column(String, primary_key=True)
    job_version_id: Mapped[str] = mapped_column(
        ForeignKey("job_versions.job_version_id", ondelete="CASCADE"),
        nullable=False,
    )
    revision_id: Mapped[str] = mapped_column(
        ForeignKey("extraction_revisions.revision_id", ondelete="CASCADE"),
        nullable=False,
    )
    rubric_version: Mapped[str] = mapped_column(String(100), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(50), nullable=False)
    evaluator_version: Mapped[str] = mapped_column(String(100), nullable=False)
    score_scope: Mapped[str] = mapped_column(
        String(50), nullable=False, default="generated_role", server_default="generated_role"
    )
    score_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="scored", server_default="scored"
    )
    overall_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    content_detail_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False
    )
    skill_profile_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False
    )
    direction_alignment_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False
    )
    evaluation_result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = ["GeneratedJobQualityEvaluation", "JobQualityEvaluation"]
