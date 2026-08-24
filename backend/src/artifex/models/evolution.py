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
)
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
            "status IN ('no_change', 'needs_review', 'approved', 'rejected')",
            name="ck_job_evolution_runs_status",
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
    analysis_version: Mapped[str] = mapped_column(String(50), nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    readiness: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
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


__all__ = [
    "EvolutionDecision",
    "EvolutionRunStatus",
    "JobEvolutionChange",
    "JobEvolutionRun",
    "SkillChangeType",
]
