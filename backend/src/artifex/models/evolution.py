"""既有岗位能力动态更新的持久化模型。

面向契约的三态工作流：
- ``JobEvolutionRun``  一次演化分析运行记录（含基准/当前时间窗口与审批结果）
- ``JobEvolutionChange`` 运行中识别出的单条技能变化（含置信度、更新说明与数据来源）
- 人工确认后 ``JobEvolutionRun`` 记录 ``applied_job_version`` 并落审计词
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum, unique
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Date,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column, relationship
from sqlalchemy.sql import func

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


@unique
class SkillChangeType(StrEnum):
    """技能需求变化类型（与静态契约 ``EvolutionChange.change_type`` 一致）。"""

    ADDED = "added"
    REMOVED = "removed"
    STRENGTHENED = "strengthened"
    WEAKENED = "weakened"
    RENAMED = "renamed"
    MERGED = "merged"
    SPLIT = "split"


@unique
class EvolutionDecision(StrEnum):
    """单条变化在人工确认阶段的结果状态。"""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


@unique
class EvolutionRunStatus(StrEnum):
    """演化运行状态，不复用岗位审核状态。"""

    NO_CHANGE = "no_change"
    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    BLOCKED = "blocked"


def _skill_change_type_values() -> str:
    values = ", ".join(f"'{item.value}'" for item in SkillChangeType)
    return f"({values})"


class JobEvolutionRun(WorkspaceScoped, Base):
    """一次既有岗位能力演化分析运行（可多次分析，latest 取最新一条）。

    人工确认后 ``status`` 由 ``needs_review`` 流转为 ``approved`` 或 ``rejected``；
    至少通过一条变化时才生成新岗位版本。
    """

    __tablename__ = "job_evolution_runs"
    __table_args__ = (
        CheckConstraint(
            "baseline_start <= baseline_end",
            name="ck_job_evolution_runs_baseline_order",
        ),
        CheckConstraint(
            "current_start <= current_end",
            name="ck_job_evolution_runs_current_order",
        ),
        CheckConstraint(
            "confidence_min >= 0 AND confidence_min <= 1",
            name="ck_job_evolution_runs_confidence_min",
        ),
        CheckConstraint(
            "status IN ('no_change', 'needs_review', 'approved', 'rejected', "
            "'blocked')",
            name="ck_job_evolution_runs_status",
        ),
        CheckConstraint(
            "analysis_profile_hash IS NULL OR "
            "char_length(analysis_profile_hash) = 64",
            name="ck_job_evolution_runs_profile_hash",
        ),
        UniqueConstraint(
            "workspace_id",
            "job_id",
            "input_digest",
            name="uq_job_evolution_runs_workspace_job_input",
        ),
        Index("ix_job_evolution_runs_job_created", "job_id", "created_at"),
        Index(
            "ix_job_evolution_runs_workspace_created",
            "workspace_id",
            "created_at",
        ),
    )

    evolution_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.job_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_name: Mapped[str] = mapped_column(String(300), nullable=False)
    base_job_version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    baseline_start: Mapped[date] = mapped_column(Date, nullable=False)
    baseline_end: Mapped[date] = mapped_column(Date, nullable=False)
    current_start: Mapped[date] = mapped_column(Date, nullable=False)
    current_end: Mapped[date] = mapped_column(Date, nullable=False)
    confidence_min: Mapped[float] = mapped_column(
        Numeric(5, 4), nullable=False, default=0.75
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=EvolutionRunStatus.NEEDS_REVIEW.value,
    )
    analysis_version: Mapped[str] = mapped_column(String(100), nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    readiness: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
    )
    analysis_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    analysis_diagnostics: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    analysis_events: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    analysis_profile_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    ready: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    baseline_posting_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    current_posting_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    skills_evaluated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    change_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    applied_job_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    applied_profile_version_id: Mapped[str | None] = mapped_column(
        ForeignKey(
            "role_capability_profile_versions.profile_version_id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_job_evolution_runs_applied_profile_version",
        ),
        nullable=True,
    )
    reviewer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_digest: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    changes: Mapped[list[JobEvolutionChange]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )
    candidates: Mapped[list[RoleCapabilityCandidate]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="RoleCapabilityCandidate.item_type.asc(), "
        "RoleCapabilityCandidate.item_id.asc()",
    )


class JobEvolutionChange(WorkspaceScoped, Base):
    """演化分析中单条技能需求变化（契约 ``EvolutionChange`` 的落库形态）。"""

    __tablename__ = "job_evolution_changes"
    __table_args__ = (
        CheckConstraint(
            f"change_type IN {_skill_change_type_values()}",
            name="ck_job_evolution_changes_change_type",
        ),
        CheckConstraint(
            "decision IN ('pending', 'approved', 'rejected')",
            name="ck_job_evolution_changes_decision",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_job_evolution_changes_confidence",
        ),
        CheckConstraint(
            "early_share >= 0 AND early_share <= 1",
            name="ck_job_evolution_changes_early_share",
        ),
        CheckConstraint(
            "recent_share >= 0 AND recent_share <= 1",
            name="ck_job_evolution_changes_recent_share",
        ),
        CheckConstraint(
            "early_count >= 0", name="ck_job_evolution_changes_early_count"
        ),
        CheckConstraint(
            "recent_count >= 0", name="ck_job_evolution_changes_recent_count"
        ),
        Index("ix_job_evolution_changes_run", "evolution_id"),
        Index("ix_job_evolution_changes_change_type", "change_type"),
        Index(
            "ix_job_evolution_changes_workspace_run",
            "workspace_id",
            "evolution_id",
        ),
    )

    change_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    evolution_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("job_evolution_runs.evolution_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    skill_id: Mapped[str] = mapped_column(
        ForeignKey("skills.skill_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    skill_name: Mapped[str] = mapped_column(String(200), nullable=False)
    change_type: Mapped[str] = mapped_column(String(20), nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    evidence_raw_posting_ids: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    early_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    recent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    early_share: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    recent_share: Mapped[float] = mapped_column(
        Numeric(5, 4), nullable=False, default=0
    )
    z_score: Mapped[float] = mapped_column(Numeric(8, 4), nullable=False, default=0)
    decision: Mapped[str] = mapped_column(
        String(20), nullable=False, default=EvolutionDecision.PENDING.value
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    run: Mapped[JobEvolutionRun] = relationship(back_populates="changes")

    @property
    def source_posting_ids(self) -> list[str]:
        return list(self.evidence_raw_posting_ids)

    @property
    def payload(self) -> dict[str, Any]:
        return {
            "change_id": self.change_id,
            "change_type": self.change_type,
            "skill_id": self.skill_id,
            "skill_name": self.skill_name,
            "confidence": float(self.confidence),
            "summary": self.summary,
            "evidence_ids": list(self.evidence_ids),
            "source_posting_ids": self.source_posting_ids,
        }


class RoleCapabilityCandidate(WorkspaceScoped, Base):
    """One deterministic, reviewable item from an evolution run."""

    __tablename__ = "role_capability_candidates"
    __table_args__ = (
        UniqueConstraint(
            "evolution_id",
            "item_type",
            "item_id",
            name="uq_role_capability_candidates_run_item",
        ),
        CheckConstraint(
            "item_type IN ('skill', 'derived_capability')",
            name="ck_role_capability_candidates_item_type",
        ),
        CheckConstraint(
            "requirement_level IN ('core', 'common', 'optional', 'excluded')",
            name="ck_role_capability_candidates_requirement_level",
        ),
        CheckConstraint(
            "trend_state IN ('emerging', 'stable', 'declining')",
            name="ck_role_capability_candidates_trend_state",
        ),
        CheckConstraint(
            "scope IN ('exact_role', 'child_specialization', 'context_only', "
            "'parent_generalized')",
            name="ck_role_capability_candidates_scope",
        ),
        CheckConstraint(
            "decision IN ('pending', 'approved', 'rejected')",
            name="ck_role_capability_candidates_decision",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_role_capability_candidates_confidence",
        ),
        Index(
            "ix_role_capability_candidates_workspace_run",
            "workspace_id",
            "evolution_id",
        ),
    )

    candidate_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    evolution_id: Mapped[str] = mapped_column(
        ForeignKey("job_evolution_runs.evolution_id", ondelete="CASCADE"),
        nullable=False,
    )
    item_type: Mapped[str] = mapped_column(String(30), nullable=False)
    item_id: Mapped[str] = mapped_column(String(200), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    requirement_level: Mapped[str] = mapped_column(String(20), nullable=False)
    trend_state: Mapped[str] = mapped_column(String(20), nullable=False)
    scope: Mapped[str] = mapped_column(String(30), nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(7, 6), nullable=False)
    publishable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    decision: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=EvolutionDecision.PENDING.value,
        server_default=EvolutionDecision.PENDING.value,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    run: Mapped[JobEvolutionRun] = relationship(back_populates="candidates")


class RoleCapabilityProfileVersion(WorkspaceScoped, Base):
    """Immutable published capability profile for one role concept."""

    __tablename__ = "role_capability_profile_versions"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "job_id",
            "version",
            name="uq_role_capability_profiles_workspace_job_version",
        ),
        UniqueConstraint(
            "workspace_id",
            "source_evolution_id",
            name="uq_role_capability_profiles_workspace_evolution",
        ),
        CheckConstraint(
            "version > 0", name="ck_role_capability_profiles_version"
        ),
        CheckConstraint(
            "status = 'published'", name="ck_role_capability_profiles_status"
        ),
        CheckConstraint(
            "char_length(profile_hash) = 64",
            name="ck_role_capability_profiles_hash",
        ),
        Index(
            "ix_role_capability_profiles_workspace_job_published",
            "workspace_id",
            "job_id",
            "published_at",
        ),
    )

    profile_version_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.job_id", ondelete="CASCADE"), nullable=False
    )
    source_evolution_id: Mapped[str] = mapped_column(
        ForeignKey("job_evolution_runs.evolution_id", ondelete="RESTRICT"),
        nullable=False,
    )
    previous_profile_version_id: Mapped[str | None] = mapped_column(
        ForeignKey(
            "role_capability_profile_versions.profile_version_id",
            ondelete="SET NULL",
        )
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    profile_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="published", server_default="published"
    )
    published_by: Mapped[str] = mapped_column(String(200), nullable=False)
    publish_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    items: Mapped[list[RoleCapabilityProfileItem]] = relationship(
        back_populates="profile",
        cascade="all, delete-orphan",
        order_by="RoleCapabilityProfileItem.item_type.asc(), "
        "RoleCapabilityProfileItem.item_id.asc()",
    )


class RoleCapabilityProfileItem(WorkspaceScoped, Base):
    """Snapshot item; payload contains the exact statistics used at publish."""

    __tablename__ = "role_capability_profile_items"
    __table_args__ = (
        UniqueConstraint(
            "profile_version_id",
            "item_type",
            "item_id",
            name="uq_role_capability_profile_items_profile_item",
        ),
        CheckConstraint(
            "item_type IN ('skill', 'derived_capability')",
            name="ck_role_capability_profile_items_item_type",
        ),
        CheckConstraint(
            "requirement_level IN ('core', 'common', 'optional')",
            name="ck_role_capability_profile_items_requirement_level",
        ),
        CheckConstraint(
            "trend_state IN ('emerging', 'stable', 'declining')",
            name="ck_role_capability_profile_items_trend_state",
        ),
        CheckConstraint(
            "scope IN ('exact_role', 'parent_generalized')",
            name="ck_role_capability_profile_items_scope",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_role_capability_profile_items_confidence",
        ),
        Index(
            "ix_role_capability_profile_items_workspace_profile",
            "workspace_id",
            "profile_version_id",
        ),
    )

    profile_item_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile_version_id: Mapped[str] = mapped_column(
        ForeignKey(
            "role_capability_profile_versions.profile_version_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    item_type: Mapped[str] = mapped_column(String(30), nullable=False)
    item_id: Mapped[str] = mapped_column(String(200), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    requirement_level: Mapped[str] = mapped_column(String(20), nullable=False)
    trend_state: Mapped[str] = mapped_column(String(20), nullable=False)
    scope: Mapped[str] = mapped_column(String(30), nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(7, 6), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    profile: Mapped[RoleCapabilityProfileVersion] = relationship(
        back_populates="items"
    )


class SkillProfilePolicy(WorkspaceScoped, Base):
    """Workspace-specific profile policy without mutating canonical Skill."""

    __tablename__ = "skill_profile_policies"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "skill_id", name="uq_skill_profile_policies_skill"
        ),
        CheckConstraint(
            "semantic_class IN ('specific_technology', 'knowledge', 'tool', "
            "'broad_topic', 'generic_context')",
            name="ck_skill_profile_policies_semantic_class",
        ),
    )

    policy_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    skill_id: Mapped[str] = mapped_column(
        ForeignKey("skills.skill_id", ondelete="CASCADE"), nullable=False
    )
    semantic_class: Mapped[str] = mapped_column(
        String(30), nullable=False, default="specific_technology"
    )
    generic_context: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    profile_eligible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    requires_context_resolution: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    context_family: Mapped[str | None] = mapped_column(String(100))
    rule_version: Mapped[str] = mapped_column(
        String(100), nullable=False, default="skill-policy/1.0"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class RoleTaxonomyRelation(WorkspaceScoped, Base):
    """Explicit parent-child relation used for composition-safe aggregation."""

    __tablename__ = "role_taxonomy_relations"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "parent_job_id",
            "child_job_id",
            name="uq_role_taxonomy_relations_parent_child",
        ),
        CheckConstraint(
            "parent_job_id <> child_job_id",
            name="ck_role_taxonomy_relations_no_self",
        ),
        CheckConstraint(
            "relation_type = 'specialization'",
            name="ck_role_taxonomy_relations_type",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_role_taxonomy_relations_confidence",
        ),
    )

    relation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    parent_job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.job_id", ondelete="CASCADE"), nullable=False
    )
    child_job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.job_id", ondelete="CASCADE"), nullable=False
    )
    relation_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="specialization",
        server_default="specialization",
    )
    confidence: Mapped[float] = mapped_column(
        Numeric(5, 4), nullable=False, default=1
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "EvolutionDecision",
    "EvolutionRunStatus",
    "JobEvolutionChange",
    "JobEvolutionRun",
    "RoleCapabilityCandidate",
    "RoleCapabilityProfileItem",
    "RoleCapabilityProfileVersion",
    "RoleTaxonomyRelation",
    "SkillProfilePolicy",
    "SkillChangeType",
]
