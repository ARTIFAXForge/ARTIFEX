from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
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

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class ResumeParseStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ResumeParseStage(StrEnum):
    QUEUED = "queued"
    SOURCE_LOADING = "source_loading"
    TEXT_EXTRACTION = "text_extraction"
    CLEANING = "cleaning"
    SKILL_RECALL = "skill_recall"
    LLM_EXTRACTION = "llm_extraction"
    POST_PROCESSING = "post_processing"
    PERSISTING = "persisting"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


RESUME_PARSE_PROCESSING_STAGES = (
    ResumeParseStage.QUEUED.value,
    ResumeParseStage.SOURCE_LOADING.value,
    ResumeParseStage.TEXT_EXTRACTION.value,
    ResumeParseStage.CLEANING.value,
    ResumeParseStage.SKILL_RECALL.value,
    ResumeParseStage.LLM_EXTRACTION.value,
    ResumeParseStage.POST_PROCESSING.value,
    ResumeParseStage.PERSISTING.value,
)


class ResumeSkillReviewMode(StrEnum):
    # AUTO is the only mode emitted by the current API. MANUAL and SKIP remain
    # readable for rows created before the review workflow was removed.
    AUTO = "auto"
    MANUAL = "manual"
    SKIP = "skip"


class ResumeSkillResolutionStatus(StrEnum):
    RESOLVED = "resolved"
    NEEDS_REVIEW = "needs_review"
    UNRESOLVED = "unresolved"
    AMBIGUOUS = "ambiguous"


class ResumeSkillResolutionMethod(StrEnum):
    EXACT_NAME = "exact_name"
    ALIAS = "alias"
    NORMALIZED_NAME = "normalized_name"
    FUZZY = "fuzzy"
    MANUAL_REVIEW = "manual_review"
    AUTO_CREATED = "auto_created"


class ResumeSkillReviewStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ResumeSkillRelationType(StrEnum):
    BROADER = "broader"
    NARROWER = "narrower"
    RELATED = "related"
    FORBIDDEN_EQUIVALENCE = "forbidden_equivalence"


class ResumeJobSkillMappingType(StrEnum):
    EXACT = "exact"
    EQUIVALENT = "equivalent"
    NARROWER = "narrower"
    BROADER = "broader"
    RELATED = "related"


class Resume(WorkspaceScoped, Base):
    __tablename__ = "resumes"
    __table_args__ = (
        UniqueConstraint("object_key", name="uq_resumes_object_key"),
        CheckConstraint("file_size > 0", name="ck_resumes_file_size"),
        CheckConstraint(
            "char_length(file_sha256) = 64",
            name="ck_resumes_file_sha256_length",
        ),
        CheckConstraint(
            "purge_after IS NULL OR deleted_at IS NOT NULL",
            name="ck_resumes_purge_after_deleted",
        ),
        Index("ix_resumes_sha256", "file_sha256"),
        Index(
            "ix_resumes_active_created",
            text("created_at DESC"),
            "resume_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    resume_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    original_file_name: Mapped[str] = mapped_column(String(500), nullable=False)
    declared_content_type: Mapped[str | None] = mapped_column(String(100))
    detected_content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purge_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ResumeParseRun(WorkspaceScoped, Base):
    __tablename__ = "resume_parse_runs"
    __table_args__ = (
        UniqueConstraint("resume_id", "run_no", name="uq_resume_parse_runs_resume_no"),
        UniqueConstraint(
            "workspace_id",
            "resume_id",
            "parse_run_id",
            name="uq_resume_parse_runs_workspace_resume_run",
        ),
        CheckConstraint("run_no > 0", name="ck_resume_parse_runs_run_no"),
        CheckConstraint(
            "attempt_count >= 0", name="ck_resume_parse_runs_attempt_count"
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_resume_parse_runs_status",
        ),
        CheckConstraint(
            "skill_review_mode IN ('auto', 'manual', 'skip')",
            name="ck_resume_parse_runs_skill_review_mode",
        ),
        CheckConstraint(
            "overall_confidence IS NULL OR "
            "(overall_confidence >= 0 AND overall_confidence <= 1)",
            name="ck_resume_parse_runs_confidence",
        ),
        CheckConstraint(
            "status <> 'succeeded' OR parsed_result IS NOT NULL",
            name="ck_resume_parse_runs_succeeded_result",
        ),
        CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_resume_parse_runs_lease_pair",
        ),
        CheckConstraint(
            "stage IN ("
            "'queued', 'source_loading', 'text_extraction', 'cleaning', "
            "'skill_recall', 'llm_extraction', 'post_processing', "
            "'persisting', 'completed', 'cancelled', 'failed'"
            ")",
            name="ck_resume_parse_runs_stage",
        ),
        CheckConstraint(
            "progress >= 0 AND progress <= 1",
            name="ck_resume_parse_runs_progress",
        ),
        CheckConstraint(
            "jsonb_typeof(completed_stages) = 'array'",
            name="ck_resume_parse_runs_completed_stages",
        ),
        CheckConstraint(
            "state_version >= 0",
            name="ck_resume_parse_runs_state_version",
        ),
        CheckConstraint(
            "(status = 'succeeded' AND stage = 'completed' AND progress = 1) OR "
            "(status = 'failed' AND stage = 'failed') OR "
            "(status = 'cancelled' AND stage = 'cancelled') OR "
            "(status IN ('pending', 'running') AND "
            "stage NOT IN ('completed', 'cancelled', 'failed'))",
            name="ck_resume_parse_runs_status_stage",
        ),
        Index("ix_resume_parse_latest", "resume_id", text("run_no DESC")),
        Index(
            "ix_resume_parse_pending",
            "created_at",
            "parse_run_id",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_resume_parse_expired",
            "locked_until",
            postgresql_where=text("status = 'running'"),
        ),
        Index(
            "uq_resume_parse_fingerprint",
            "resume_id",
            "extraction_fingerprint",
            unique=True,
            postgresql_where=text("status = 'succeeded'"),
        ),
    )

    parse_run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    resume_id: Mapped[str] = mapped_column(
        ForeignKey("resumes.resume_id", ondelete="CASCADE"), nullable=False
    )
    run_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    stage: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ResumeParseStage.QUEUED.value,
        server_default=text("'queued'"),
    )
    progress: Mapped[Decimal] = mapped_column(
        Numeric(5, 4),
        nullable=False,
        default=Decimal("0"),
        server_default=text("0"),
    )
    completed_stages: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    stage_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
    )
    state_version: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    skill_review_mode: Mapped[str] = mapped_column(
        String(20), nullable=False, default="auto", server_default=text("'auto'")
    )
    cleaning_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    cleaned_content_hash: Mapped[str | None] = mapped_column(String(64))
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    parser_version: Mapped[str] = mapped_column(String(50), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(50), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(50), nullable=False)
    extractor_version: Mapped[str] = mapped_column(String(50), nullable=False)
    extraction_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    parsed_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    overall_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    warnings: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(Text)
    locked_by: Mapped[str | None] = mapped_column(String(200))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


def transition_resume_parse_run(
    run: ResumeParseRun,
    *,
    status: ResumeParseStatus,
    stage: ResumeParseStage,
    progress: Decimal,
    completed_stages: list[str] | None = None,
    changed_at: datetime | None = None,
) -> datetime:
    if progress < 0 or progress > 1:
        raise ValueError("resume parse progress must be between 0 and 1")
    if status is ResumeParseStatus.SUCCEEDED:
        if stage is not ResumeParseStage.COMPLETED or progress != 1:
            raise ValueError(
                "succeeded resume parse runs must be completed at progress 1"
            )
    elif status is ResumeParseStatus.FAILED:
        if stage is not ResumeParseStage.FAILED:
            raise ValueError("failed resume parse runs must use the failed stage")
    elif status is ResumeParseStatus.CANCELLED:
        if stage is not ResumeParseStage.CANCELLED:
            raise ValueError("cancelled resume parse runs must use the cancelled stage")
    elif stage in {
        ResumeParseStage.COMPLETED,
        ResumeParseStage.CANCELLED,
        ResumeParseStage.FAILED,
    }:
        raise ValueError("active resume parse runs cannot use a terminal stage")

    timestamp = changed_at or datetime.now(UTC)
    run.status = status.value
    run.stage = stage.value
    run.progress = progress
    if completed_stages is not None:
        run.completed_stages = list(completed_stages)
    run.stage_updated_at = timestamp
    run.state_version = (run.state_version or 0) + 1
    return timestamp


class ResumeSkill(WorkspaceScoped, Base):
    __tablename__ = "resume_skills"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "normalized_name",
            name="uq_resume_skills_normalized_name",
        ),
        CheckConstraint(
            "merged_into_skill_id IS NULL OR merged_into_skill_id <> resume_skill_id",
            name="ck_resume_skills_not_self_merged",
        ),
        CheckConstraint(
            "merged_into_skill_id IS NULL OR is_active = false",
            name="ck_resume_skills_merged_inactive",
        ),
        Index("ix_resume_skills_category_active", "category", "is_active"),
        Index(
            "ix_resume_skills_merged_into",
            "merged_into_skill_id",
            postgresql_where=text("merged_into_skill_id IS NOT NULL"),
        ),
    )

    resume_skill_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    merged_into_skill_id: Mapped[str | None] = mapped_column(
        ForeignKey("resume_skills.resume_skill_id", ondelete="RESTRICT")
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


class ResumeSkillAlias(WorkspaceScoped, Base):
    __tablename__ = "resume_skill_aliases"
    __table_args__ = (
        UniqueConstraint(
            "resume_skill_id",
            "normalized_alias",
            name="uq_resume_skill_aliases_skill_normalized",
        ),
        Index("ix_resume_skill_alias_normalized", "normalized_alias"),
        Index("ix_resume_skill_alias_skill", "resume_skill_id"),
    )

    alias_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    resume_skill_id: Mapped[str] = mapped_column(
        ForeignKey("resume_skills.resume_skill_id", ondelete="CASCADE"),
        nullable=False,
    )
    alias: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_alias: Mapped[str] = mapped_column(String(200), nullable=False)
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ResumeSkillRelation(WorkspaceScoped, Base):
    __tablename__ = "resume_skill_relations"
    __table_args__ = (
        CheckConstraint(
            "source_skill_id <> target_skill_id",
            name="ck_resume_skill_relations_not_self",
        ),
        CheckConstraint(
            "relation_type IN ('broader', 'narrower', 'related', "
            "'forbidden_equivalence')",
            name="ck_resume_skill_relations_type",
        ),
        Index("ix_resume_skill_relations_target", "target_skill_id", "relation_type"),
    )

    source_skill_id: Mapped[str] = mapped_column(
        ForeignKey("resume_skills.resume_skill_id", ondelete="CASCADE"),
        primary_key=True,
    )
    target_skill_id: Mapped[str] = mapped_column(
        ForeignKey("resume_skills.resume_skill_id", ondelete="CASCADE"),
        primary_key=True,
    )
    relation_type: Mapped[str] = mapped_column(String(30), primary_key=True)
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ResumeSkillReviewCandidate(WorkspaceScoped, Base):
    __tablename__ = "resume_skill_review_candidates"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "normalized_name",
            name="uq_resume_skill_review_candidates_normalized_name",
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_resume_skill_review_candidates_status",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_resume_skill_review_candidates_confidence",
        ),
        CheckConstraint(
            "(status = 'pending' AND approved_resume_skill_id IS NULL "
            "AND reviewed_by IS NULL AND reviewed_at IS NULL) OR "
            "(status = 'approved' AND approved_resume_skill_id IS NOT NULL "
            "AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL) OR "
            "(status = 'rejected' AND approved_resume_skill_id IS NULL "
            "AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL "
            "AND review_note IS NOT NULL)",
            name="ck_resume_skill_review_candidates_state",
        ),
        Index(
            "ix_resume_skill_review_candidates_status_created",
            "status",
            text("created_at DESC"),
            "candidate_id",
        ),
    )

    candidate_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    proposed_name: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(200), nullable=False)
    proposed_category: Mapped[str | None] = mapped_column(String(100))
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default=text("'pending'")
    )
    approved_resume_skill_id: Mapped[str | None] = mapped_column(
        ForeignKey("resume_skills.resume_skill_id", ondelete="RESTRICT")
    )
    reviewed_by: Mapped[str | None] = mapped_column(String(200))
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ResumeRunSkill(WorkspaceScoped, Base):
    __tablename__ = "resume_run_skills"
    __table_args__ = (
        UniqueConstraint(
            "parse_run_id",
            "source_skill_index",
            name="uq_resume_run_skills_run_index",
        ),
        CheckConstraint(
            "source_skill_index >= 0", name="ck_resume_run_skills_source_index"
        ),
        CheckConstraint(
            "experience_months IS NULL OR experience_months >= 0",
            name="ck_resume_run_skills_experience_months",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_resume_run_skills_confidence",
        ),
        CheckConstraint(
            "resolution_status IN "
            "('resolved', 'needs_review', 'unresolved', 'ambiguous')",
            name="ck_resume_run_skills_resolution_status",
        ),
        CheckConstraint(
            "resolution_method IS NULL OR resolution_method IN "
            "('exact_name', 'alias', 'normalized_name', 'fuzzy', 'manual_review', "
            "'auto_created')",
            name="ck_resume_run_skills_resolution_method",
        ),
        CheckConstraint(
            "(resolution_status = 'resolved' AND resume_skill_id IS NOT NULL) OR "
            "resolution_status = 'needs_review' OR "
            "(resolution_status IN ('unresolved', 'ambiguous') "
            "AND resume_skill_id IS NULL)",
            name="ck_resume_run_skills_resolution_target",
        ),
        Index("ix_resume_run_skills_run", "parse_run_id", "source_skill_index"),
        Index("ix_resume_run_skills_skill", "resume_skill_id", "parse_run_id"),
        Index(
            "ix_resume_run_skills_canonical_skill",
            "canonical_skill_id",
            "parse_run_id",
            postgresql_where=text("canonical_skill_id IS NOT NULL"),
        ),
        Index(
            "ix_resume_run_skills_review_candidate",
            "review_candidate_id",
            "created_at",
            postgresql_where=text("review_candidate_id IS NOT NULL"),
        ),
        Index(
            "ix_resume_run_skills_unresolved",
            "normalized_name",
            "created_at",
            postgresql_where=text("resolution_status IN ('unresolved', 'ambiguous')"),
        ),
        Index(
            "uq_resume_run_resolved_skill",
            "parse_run_id",
            "resume_skill_id",
            unique=True,
            postgresql_where=text("resume_skill_id IS NOT NULL"),
        ),
    )

    resume_run_skill_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    parse_run_id: Mapped[str] = mapped_column(
        ForeignKey("resume_parse_runs.parse_run_id", ondelete="CASCADE"),
        nullable=False,
    )
    source_skill_index: Mapped[int] = mapped_column(Integer, nullable=False)
    resume_skill_id: Mapped[str | None] = mapped_column(
        ForeignKey("resume_skills.resume_skill_id", ondelete="RESTRICT")
    )
    canonical_skill_id: Mapped[str | None] = mapped_column(
        ForeignKey("skills.skill_id", ondelete="RESTRICT")
    )
    review_candidate_id: Mapped[str | None] = mapped_column(
        ForeignKey("resume_skill_review_candidates.candidate_id", ondelete="RESTRICT")
    )
    extracted_name: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(200), nullable=False)
    extracted_category: Mapped[str | None] = mapped_column(String(100))
    level: Mapped[str | None] = mapped_column(String(30))
    experience_months: Mapped[int | None] = mapped_column(Integer)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    evidence_segment_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    resolution_status: Mapped[str] = mapped_column(String(20), nullable=False)
    resolution_method: Mapped[str | None] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ResumeJobSkillMapping(WorkspaceScoped, Base):
    __tablename__ = "resume_job_skill_mappings"
    __table_args__ = (
        CheckConstraint(
            "mapping_type IN ('exact', 'equivalent', 'narrower', 'broader', 'related')",
            name="ck_resume_job_skill_mappings_type",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_resume_job_skill_mappings_confidence",
        ),
        Index(
            "ix_resume_job_mapping_job_skill",
            "job_skill_id",
            "resume_skill_id",
            postgresql_where=text("is_active = true"),
        ),
    )

    resume_skill_id: Mapped[str] = mapped_column(
        ForeignKey("resume_skills.resume_skill_id", ondelete="CASCADE"),
        primary_key=True,
    )
    job_skill_id: Mapped[str] = mapped_column(
        ForeignKey("skills.skill_id", ondelete="RESTRICT"), primary_key=True
    )
    mapping_type: Mapped[str] = mapped_column(String(30), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    mapping_source: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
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


__all__ = [
    "Resume",
    "ResumeJobSkillMapping",
    "ResumeJobSkillMappingType",
    "ResumeParseRun",
    "ResumeParseStage",
    "ResumeParseStatus",
    "RESUME_PARSE_PROCESSING_STAGES",
    "ResumeRunSkill",
    "ResumeSkill",
    "ResumeSkillAlias",
    "ResumeSkillRelation",
    "ResumeSkillRelationType",
    "ResumeSkillReviewCandidate",
    "ResumeSkillReviewMode",
    "ResumeSkillReviewStatus",
    "ResumeSkillResolutionMethod",
    "ResumeSkillResolutionStatus",
    "transition_resume_parse_run",
]
