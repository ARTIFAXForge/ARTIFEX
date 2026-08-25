"""Durable evidence profiles and auditable requirement-level match verdicts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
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


class EvidenceBuildStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class RequirementCategory(StrEnum):
    MISSION = "mission"
    RESPONSIBILITY = "responsibility"
    SCENARIO = "scenario"
    CAPABILITY = "capability"
    SKILL = "skill"
    ELIGIBILITY = "eligibility"


class RequirementNecessity(StrEnum):
    HARD_GATE = "hard_gate"
    CORE = "core"
    REQUIRED = "required"
    PREFERRED = "preferred"
    INFORMATIONAL = "informational"


class RequirementVerdict(StrEnum):
    DIRECT = "direct"
    EQUIVALENT = "equivalent"
    TRANSFERABLE = "transferable"
    POTENTIAL = "potential"
    MENTION_ONLY = "mention_only"
    NO_EVIDENCE = "no_evidence"
    CONTRADICTED = "contradicted"


class EligibilityVerdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"


class InterviewRecommendation(StrEnum):
    STRONG_INTERVIEW_RECOMMENDATION = "strong_interview_recommendation"
    INTERVIEW_RECOMMENDATION = "interview_recommendation"
    CONDITIONAL_REVIEW = "conditional_review"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    NOT_RECOMMENDED = "not_recommended"
    INELIGIBLE = "ineligible"


def _enum_values(enum: type[StrEnum]) -> str:
    return ", ".join(repr(item.value) for item in enum)


class CandidateEvidenceBuildRun(WorkspaceScoped, Base):
    __tablename__ = "candidate_evidence_build_runs"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "resume_parse_run_id",
            "builder_version",
            name="uq_candidate_evidence_run_parse_builder",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "resume_id", "resume_parse_run_id"],
            [
                "resume_parse_runs.workspace_id",
                "resume_parse_runs.resume_id",
                "resume_parse_runs.parse_run_id",
            ],
            name="fk_candidate_evidence_run_workspace_parse",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            f"status IN ({_enum_values(EvidenceBuildStatus)})",
            name="ck_candidate_evidence_build_runs_status",
        ),
        CheckConstraint(
            "status <> 'succeeded' OR profile IS NOT NULL",
            name="ck_candidate_evidence_build_runs_succeeded_profile",
        ),
        Index(
            "ix_candidate_evidence_build_runs_resume",
            "workspace_id",
            "resume_id",
            "created_at",
        ),
    )

    evidence_run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    resume_id: Mapped[str] = mapped_column(String(64), nullable=False)
    resume_parse_run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    builder_version: Mapped[str] = mapped_column(String(80), nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str | None] = mapped_column(String(80))
    profile: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    warnings: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CandidateExperienceEpisode(WorkspaceScoped, Base):
    __tablename__ = "candidate_experience_episodes"
    __table_args__ = (
        CheckConstraint(
            "episode_type IN ('work', 'internship', 'project', 'research', "
            "'competition', 'open_source', 'freelance', 'academic_course')",
            name="ck_candidate_experience_episodes_type",
        ),
        CheckConstraint(
            "ownership IN ('unknown', 'observer', 'contributor', "
            "'independent_contributor', 'module_owner', 'system_owner', "
            "'technical_lead')",
            name="ck_candidate_experience_episodes_ownership",
        ),
        CheckConstraint(
            "jsonb_typeof(evidence_segment_ids) = 'array' AND "
            "jsonb_array_length(evidence_segment_ids) > 0",
            name="ck_candidate_experience_episodes_evidence",
        ),
        Index(
            "ix_candidate_experience_episodes_run_type",
            "evidence_run_id",
            "episode_type",
        ),
    )

    episode_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    evidence_run_id: Mapped[str] = mapped_column(
        ForeignKey("candidate_evidence_build_runs.evidence_run_id", ondelete="CASCADE"),
        nullable=False,
    )
    episode_type: Mapped[str] = mapped_column(String(30), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    organization: Mapped[str | None] = mapped_column(String(300))
    role: Mapped[str | None] = mapped_column(String(300))
    ownership: Mapped[str] = mapped_column(String(30), nullable=False)
    evidence_segment_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    episode_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CandidateCapabilityClaim(WorkspaceScoped, Base):
    __tablename__ = "candidate_capability_claims"
    __table_args__ = (
        CheckConstraint("depth >= 0 AND depth <= 5", name="ck_candidate_claims_depth"),
        CheckConstraint(
            "inference_state IN ('strongly_supported', 'supported', "
            "'plausible', 'unknown')",
            name="ck_candidate_claims_inference_state",
        ),
        CheckConstraint(
            "jsonb_typeof(evidence_segment_ids) = 'array' AND "
            "jsonb_array_length(evidence_segment_ids) > 0",
            name="ck_candidate_claims_evidence",
        ),
        Index("ix_candidate_claims_run_depth", "evidence_run_id", "depth"),
        Index("ix_candidate_claims_episode", "episode_id"),
    )

    claim_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    evidence_run_id: Mapped[str] = mapped_column(
        ForeignKey("candidate_evidence_build_runs.evidence_run_id", ondelete="CASCADE"),
        nullable=False,
    )
    episode_id: Mapped[str] = mapped_column(
        ForeignKey("candidate_experience_episodes.episode_id", ondelete="CASCADE"),
        nullable=False,
    )
    capability: Mapped[str] = mapped_column(String(300), nullable=False)
    ownership: Mapped[str] = mapped_column(String(30), nullable=False)
    depth: Mapped[int] = mapped_column(Integer, nullable=False)
    inference_state: Mapped[str] = mapped_column(String(30), nullable=False)
    evidence_segment_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    claim_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class JobSuccessProfileBuildRun(WorkspaceScoped, Base):
    __tablename__ = "job_success_profile_build_runs"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "job_version_id",
            "builder_version",
            name="uq_job_success_profile_version_builder",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "job_id", "job_version_id"],
            [
                "job_versions.workspace_id",
                "job_versions.job_id",
                "job_versions.job_version_id",
            ],
            name="fk_job_success_profile_workspace_job_version",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            f"status IN ({_enum_values(EvidenceBuildStatus)})",
            name="ck_job_success_profile_build_runs_status",
        ),
        CheckConstraint(
            "status <> 'succeeded' OR profile IS NOT NULL",
            name="ck_job_success_profile_build_runs_succeeded_profile",
        ),
        Index("ix_job_success_profile_build_runs_job", "workspace_id", "job_id"),
    )

    job_profile_run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(String, nullable=False)
    job_version_id: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    builder_version: Mapped[str] = mapped_column(String(80), nullable=False)
    profile: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class JobMatchRequirement(WorkspaceScoped, Base):
    __tablename__ = "job_match_requirements"
    __table_args__ = (
        CheckConstraint(
            f"category IN ({_enum_values(RequirementCategory)})",
            name="ck_job_match_requirements_category",
        ),
        CheckConstraint(
            f"necessity IN ({_enum_values(RequirementNecessity)})",
            name="ck_job_match_requirements_necessity",
        ),
        CheckConstraint(
            "priority >= 1 AND priority <= 5",
            name="ck_job_match_requirements_priority",
        ),
        Index(
            "ix_job_match_requirements_profile_priority",
            "job_profile_run_id",
            "necessity",
            "priority",
        ),
    )

    requirement_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_profile_run_id: Mapped[str] = mapped_column(
        ForeignKey(
            "job_success_profile_build_runs.job_profile_run_id", ondelete="CASCADE"
        ),
        nullable=False,
    )
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    necessity: Mapped[str] = mapped_column(String(30), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_skill_id: Mapped[str | None] = mapped_column(
        ForeignKey("skills.skill_id", ondelete="RESTRICT")
    )
    requirement_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class MatchRequirementAssessment(WorkspaceScoped, Base):
    __tablename__ = "match_requirement_assessments"
    __table_args__ = (
        UniqueConstraint(
            "match_id",
            "requirement_id",
            name="uq_match_requirement_assessments_match_requirement",
        ),
        CheckConstraint(
            f"verdict IN ({_enum_values(RequirementVerdict)})",
            name="ck_match_requirement_assessments_verdict",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_match_requirement_assessments_confidence",
        ),
        Index("ix_match_requirement_assessments_match", "match_id", "verdict"),
    )

    assessment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    match_id: Mapped[str] = mapped_column(
        ForeignKey("match_results.match_id", ondelete="CASCADE"), nullable=False
    )
    requirement_id: Mapped[str] = mapped_column(
        ForeignKey("job_match_requirements.requirement_id", ondelete="RESTRICT"),
        nullable=False,
    )
    evidence_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("candidate_evidence_build_runs.evidence_run_id", ondelete="SET NULL")
    )
    verdict: Mapped[str] = mapped_column(String(30), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    assessment_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "CandidateCapabilityClaim",
    "CandidateEvidenceBuildRun",
    "CandidateExperienceEpisode",
    "EligibilityVerdict",
    "EvidenceBuildStatus",
    "InterviewRecommendation",
    "JobMatchRequirement",
    "JobSuccessProfileBuildRun",
    "MatchRequirementAssessment",
    "RequirementCategory",
    "RequirementNecessity",
    "RequirementVerdict",
]
