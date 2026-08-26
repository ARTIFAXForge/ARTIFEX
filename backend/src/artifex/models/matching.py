from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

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
from sqlalchemy.orm import Mapped, mapped_column, relationship

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class MatchStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class MatchLevel(StrEnum):
    EXCELLENT = "excellent"
    GOOD = "good"
    FAIR = "fair"
    POOR = "poor"


class CandidateSkillEvidenceSource(StrEnum):
    SKILLS = "skills"
    PROJECT_EXPERIENCE = "project_experience"
    WORK_EXPERIENCE = "work_experience"


class SkillMatchType(StrEnum):
    EXACT = "exact"
    EQUIVALENT = "equivalent"
    NARROWER = "narrower"
    BROADER = "broader"
    RELATED = "related"


class RecommendationPriority(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class LearningPathStepStatus(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    BLOCKED = "blocked"


class LearningPathScoreKind(StrEnum):
    ACTUAL = "actual"
    SIMULATED = "simulated"


_MATCH_STATUS_VALUES = ", ".join(repr(value.value) for value in MatchStatus)
_RECOMMENDATION_PRIORITY_VALUES = ", ".join(
    repr(value.value) for value in RecommendationPriority
)
_LEARNING_PATH_STEP_STATUS_VALUES = ", ".join(
    repr(value.value) for value in LearningPathStepStatus
)


class MatchResult(WorkspaceScoped, Base):
    __tablename__ = "match_results"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({_MATCH_STATUS_VALUES})",
            name="ck_match_results_status",
        ),
        CheckConstraint(
            "overall_score IS NULL OR (overall_score >= 0 AND overall_score <= 1)",
            name="ck_match_results_overall_score",
        ),
        CheckConstraint(
            "(agent_action_id IS NULL AND origin_tool_name IS NULL AND "
            "origin_tool_version IS NULL) OR ("
            "agent_action_id IS NOT NULL AND job_version_id IS NOT NULL AND "
            "resume_id IS NOT NULL AND "
            "resume_parse_run_id IS NOT NULL AND "
            "algorithm_version IS NOT NULL AND "
            "origin_tool_name IS NOT NULL AND origin_tool_version IS NOT NULL AND "
            "origin_tool_name = 'matching.create_match' AND "
            "origin_tool_version = '1')",
            name="ck_match_results_agent_provenance",
        ),
        UniqueConstraint(
            "workspace_id",
            "match_id",
            name="uq_match_results_workspace_match",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "target_job_id", "job_version_id"],
            [
                "job_versions.workspace_id",
                "job_versions.job_id",
                "job_versions.job_version_id",
            ],
            name="fk_match_results_workspace_job_version",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "resume_id", "resume_parse_run_id"],
            [
                "resume_parse_runs.workspace_id",
                "resume_parse_runs.resume_id",
                "resume_parse_runs.parse_run_id",
            ],
            name="fk_match_results_workspace_resume_parse_run",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "agent_action_id"],
            ["agent_action_requests.workspace_id", "agent_action_requests.action_id"],
            name="fk_match_results_workspace_agent_action",
            ondelete="RESTRICT",
        ),
        Index("ix_match_results_job", "target_job_id"),
        Index("ix_match_results_resume", "resume_id"),
        Index("ix_match_results_status_created", "status", "created_at"),
        Index(
            "ix_match_results_workspace_archived_created",
            "workspace_id",
            "archived_at",
            "created_at",
        ),
        Index(
            "uq_match_results_agent_action",
            "workspace_id",
            "agent_action_id",
            unique=True,
            postgresql_where=text("agent_action_id IS NOT NULL"),
        ),
        Index(
            "ix_match_results_provenance",
            "workspace_id",
            "job_version_id",
            "resume_parse_run_id",
            "created_at",
        ),
    )

    match_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    target_job_id: Mapped[str] = mapped_column(
        String, ForeignKey("jobs.job_id", ondelete="CASCADE"), nullable=False
    )
    resume_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("resumes.resume_id", ondelete="SET NULL"), nullable=True
    )
    job_version_id: Mapped[str | None] = mapped_column(String, nullable=True)
    resume_parse_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent_action_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    algorithm_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    origin_tool_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    origin_tool_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    candidate_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=MatchStatus.PENDING.value
    )
    overall_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    dimension_scores: Mapped[dict[str, float] | None] = mapped_column(
        JSONB, nullable=True
    )
    matched_skills: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)
    missing_skills: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)
    advantage_skills: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)
    project_experience: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)
    domain_experience: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)
    interview_recommendation: Mapped[str | None] = mapped_column(String(50))
    eligibility_status: Mapped[str | None] = mapped_column(String(20))
    evidence_report: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    candidate_evidence_run_id: Mapped[str | None] = mapped_column(String(64))
    job_profile_run_id: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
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

    target_job = relationship("Job", lazy="selectin")


class Recommendation(WorkspaceScoped, Base):
    __tablename__ = "recommendations"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "recommendation_id",
            name="uq_recommendations_workspace_recommendation",
        ),
        Index("ix_recommendations_match_created", "match_id", "created_at"),
    )

    recommendation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("match_results.match_id", ondelete="CASCADE"),
        nullable=False,
    )
    planning_metadata: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    items: Mapped[list[RecommendationItem]] = relationship(
        back_populates="recommendation",
        cascade="all, delete-orphan",
        order_by="RecommendationItem.sort_order.asc()",
    )


class RecommendationItem(WorkspaceScoped, Base):
    __tablename__ = "recommendation_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "recommendation_id"],
            ["recommendations.workspace_id", "recommendations.recommendation_id"],
            name="fk_recommendation_items_workspace_recommendation",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            f"priority IN ({_RECOMMENDATION_PRIORITY_VALUES})",
            name="ck_recommendation_items_priority",
        ),
        CheckConstraint(
            "score >= 0 AND score <= 1",
            name="ck_recommendation_items_score",
        ),
        Index("ix_recommendation_items_match", "match_id"),
        Index(
            "ix_recommendation_items_recommendation",
            "recommendation_id",
            "sort_order",
        ),
    )

    recommendation_item_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    recommendation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("match_results.match_id", ondelete="CASCADE"),
        nullable=False,
    )
    skill_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("skills.skill_id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    priority: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    suggested_actions: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    planning_details: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    score: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    recommendation: Mapped[Recommendation] = relationship(back_populates="items")


class LearningPath(WorkspaceScoped, Base):
    __tablename__ = "learning_paths"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "learning_path_id",
            name="uq_learning_paths_workspace_path",
        ),
        CheckConstraint(
            "requested_time_budget_weeks IS NULL OR requested_time_budget_weeks > 0",
            name="ck_learning_paths_requested_weeks",
        ),
        CheckConstraint("total_weeks > 0", name="ck_learning_paths_total_weeks"),
        CheckConstraint("weekly_hours > 0", name="ck_learning_paths_weekly_hours"),
        Index("ix_learning_paths_match_created", "match_id", "created_at"),
    )

    learning_path_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("match_results.match_id", ondelete="CASCADE"),
        nullable=False,
    )
    requested_time_budget_weeks: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    total_weeks: Mapped[int] = mapped_column(Integer, nullable=False)
    weekly_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    planning_metadata: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    steps: Mapped[list[LearningPathStep]] = relationship(
        back_populates="learning_path",
        cascade="all, delete-orphan",
        order_by="LearningPathStep.step_order.asc()",
    )


class LearningPathStep(WorkspaceScoped, Base):
    __tablename__ = "learning_path_steps"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "learning_path_id"],
            ["learning_paths.workspace_id", "learning_paths.learning_path_id"],
            name="fk_learning_path_steps_workspace_path",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "step_order > 0",
            name="ck_learning_path_steps_order",
        ),
        CheckConstraint(
            "estimated_weeks > 0",
            name="ck_learning_path_steps_weeks",
        ),
        Index("ix_learning_path_steps_path", "learning_path_id", "step_order"),
        Index("ix_learning_path_steps_match", "match_id"),
    )

    learning_path_step_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    learning_path_id: Mapped[str] = mapped_column(String(64), nullable=False)
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("match_results.match_id", ondelete="CASCADE"),
        nullable=False,
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    target_skills: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    estimated_weeks: Mapped[int] = mapped_column(Integer, nullable=False)
    weekly_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    deliverable: Mapped[str] = mapped_column(Text, nullable=False)
    resources: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    planning_details: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    learning_path: Mapped[LearningPath] = relationship(back_populates="steps")


class LearningPathProgressEvent(WorkspaceScoped, Base):
    __tablename__ = "learning_path_progress_events"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "event_id",
            name="uq_learning_path_progress_events_workspace_event",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "learning_path_id"],
            ["learning_paths.workspace_id", "learning_paths.learning_path_id"],
            name="fk_learning_path_progress_events_workspace_path",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "assessment_match_id"],
            ["match_results.workspace_id", "match_results.match_id"],
            name="fk_learning_path_progress_events_workspace_match",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "step_order > 0",
            name="ck_learning_path_progress_events_step_order",
        ),
        CheckConstraint(
            f"status IN ({_LEARNING_PATH_STEP_STATUS_VALUES})",
            name="ck_learning_path_progress_events_status",
        ),
        Index(
            "ix_learning_path_progress_events_path_observed",
            "workspace_id",
            "learning_path_id",
            "observed_at",
            "created_at",
            "event_id",
        ),
    )

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    learning_path_id: Mapped[str] = mapped_column(String(64), nullable=False)
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    evidence_refs: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    note: Mapped[str | None] = mapped_column(Text)
    assessment_match_id: Mapped[str | None] = mapped_column(String(64))
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "CandidateSkillEvidenceSource",
    "MatchResult",
    "MatchLevel",
    "MatchStatus",
    "SkillMatchType",
    "RecommendationPriority",
    "Recommendation",
    "RecommendationItem",
    "LearningPath",
    "LearningPathProgressEvent",
    "LearningPathScoreKind",
    "LearningPathStep",
    "LearningPathStepStatus",
]
