"""数据驱动的"新兴岗位发现"持久化模型。

流程：扫描已发布岗位概念的技能画像，对比既有领域字典的技能覆盖度，识别技能
画像新颖（novel）的岗位，再按技能/标题相似度聚类成新兴岗位候选，落库供人工
复核。本模块只定义数据结构，算法与编排在 ``artifex.discovery``。
"""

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
from sqlalchemy.orm import Mapped, mapped_column, relationship

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class EmergingRoleStatus(StrEnum):
    DRAFT = "draft"
    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    PUBLISHED = "published"


_EMERGING_ROLE_STATUS_VALUES = ", ".join(
    repr(value.value) for value in EmergingRoleStatus
)


class EmergingRoleDiscoveryRun(WorkspaceScoped, Base):
    """一次新兴岗位发现分析的运行记录（版本化，供稳定性复算）。"""

    __tablename__ = "emerging_role_discovery_runs"
    __table_args__ = (
        CheckConstraint(
            "novelty_threshold >= 0 AND novelty_threshold <= 1",
            name="ck_emerging_runs_novelty_threshold",
        ),
        Index(
            "ix_emerging_runs_workspace_created",
            "workspace_id",
            "created_at",
        ),
    )

    discovery_run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    analysis_version: Mapped[str] = mapped_column(String(64), nullable=False)
    novelty_threshold: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    min_cluster_members: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    listed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    novel_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cluster_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    candidates: Mapped[list[EmergingRoleCandidate]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )


class EmergingRoleCandidate(WorkspaceScoped, Base):
    """一个新兴岗位候选定义（由同类新颖岗位聚类而来）。"""

    __tablename__ = "emerging_role_candidates"
    __table_args__ = (
        CheckConstraint(
            "novelty_score >= 0 AND novelty_score <= 1",
            name="ck_emerging_candidates_novelty",
        ),
        CheckConstraint(
            "coherence_score >= 0 AND coherence_score <= 1",
            name="ck_emerging_candidates_coherence",
        ),
        CheckConstraint("member_count > 0", name="ck_emerging_candidates_member_count"),
        CheckConstraint(
            f"status IN ({_EMERGING_ROLE_STATUS_VALUES})",
            name="ck_emerging_candidates_status",
        ),
        UniqueConstraint(
            "workspace_id",
            "candidate_id",
            name="uq_emerging_candidates_workspace_candidate",
        ),
        Index("ix_emerging_candidates_run", "discovery_run_id"),
        Index("ix_emerging_candidates_workspace", "workspace_id"),
        Index("ix_emerging_candidates_status_novelty", "status", "novelty_score"),
    )

    candidate_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    discovery_run_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey(
            "emerging_role_discovery_runs.discovery_run_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    field_hint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    # 赛题要求的岗位五要素里，「核心职责」与「典型行业应用场景」由成员岗位版本的
    # 职责 / 场景聚合而来（去重、按覆盖成员数排序），与技能画像一样是确定性输出。
    core_responsibilities: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    application_scenarios: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    novelty_score: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    coherence_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 4),
        nullable=False,
        default=0,
    )
    member_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 动态能力信号：核心技能需求上升占比、评估技能数、是否有时间趋势数据
    growing_share: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False, default=0
    )
    dynamic_evaluated_skills: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    dynamic_sample_available: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default=EmergingRoleStatus.NEEDS_REVIEW.value,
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

    run: Mapped[EmergingRoleDiscoveryRun] = relationship(back_populates="candidates")
    members: Mapped[list[EmergingRoleMember]] = relationship(
        back_populates="candidate",
        cascade="all, delete-orphan",
        order_by="EmergingRoleMember.sort_order.asc()",
    )
    skills: Mapped[list[EmergingRoleSkill]] = relationship(
        back_populates="candidate",
        cascade="all, delete-orphan",
    )


class EmergingRoleMember(WorkspaceScoped, Base):
    """某个新兴岗位候选聚合到的成员岗位概念。"""

    __tablename__ = "emerging_role_members"
    __table_args__ = (
        CheckConstraint(
            "novelty_score >= 0 AND novelty_score <= 1",
            name="ck_emerging_members_novelty",
        ),
        CheckConstraint(
            "weight >= 0 AND weight <= 1",
            name="ck_emerging_members_weight",
        ),
        CheckConstraint("sort_order > 0", name="ck_emerging_members_sort_order"),
        Index("ix_emerging_members_job", "job_id"),
        Index("ix_emerging_members_workspace_member", "workspace_id", "candidate_id"),
    )

    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("emerging_role_candidates.candidate_id", ondelete="CASCADE"),
        primary_key=True,
    )
    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.job_id", ondelete="CASCADE"),
        primary_key=True,
    )
    job_version_id: Mapped[str | None] = mapped_column(String, nullable=True)
    member_name: Mapped[str] = mapped_column(String(300), nullable=False)
    field: Mapped[str] = mapped_column(String(64), nullable=False)
    novelty_score: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    weight: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    candidate: Mapped[EmergingRoleCandidate] = relationship(back_populates="members")


class EmergingRoleSkill(WorkspaceScoped, Base):
    """新兴岗位候选聚合出的核心技能画像。"""

    __tablename__ = "emerging_role_skills"
    __table_args__ = (
        CheckConstraint(
            "requirement_type IN ('required', 'preferred')",
            name="ck_emerging_skills_requirement_type",
        ),
        CheckConstraint(
            "weight >= 0 AND weight <= 1",
            name="ck_emerging_skills_weight",
        ),
        CheckConstraint("member_count > 0", name="ck_emerging_skills_member_count"),
        Index("ix_emerging_skills_skill", "skill_id"),
        Index(
            "ix_emerging_skills_workspace_candidate",
            "workspace_id",
            "candidate_id",
        ),
    )

    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("emerging_role_candidates.candidate_id", ondelete="CASCADE"),
        primary_key=True,
    )
    skill_id: Mapped[str] = mapped_column(
        ForeignKey("skills.skill_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    skill_name: Mapped[str] = mapped_column(String(200), nullable=False)
    requirement_type: Mapped[str] = mapped_column(String(20), nullable=False)
    weight: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    member_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    candidate: Mapped[EmergingRoleCandidate] = relationship(back_populates="skills")


__all__ = [
    "EmergingRoleCandidate",
    "EmergingRoleDiscoveryRun",
    "EmergingRoleMember",
    "EmergingRoleSkill",
    "EmergingRoleStatus",
]