from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from artifex.models.data_source import Base


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_matches_status",
        ),
        CheckConstraint(
            "overall_score >= 0 AND overall_score <= 1",
            name="ck_matches_overall_score",
        ),
        Index("ix_matches_target_job_id", "target_job_id"),
        Index("ix_matches_resume_id", "resume_id"),
        Index("ix_matches_status_created_at", "status", "created_at"),
    )

    match_id: Mapped[str] = mapped_column(String, primary_key=True)
    target_job_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("jobs.job_id", ondelete="CASCADE"),
        nullable=False,
    )
    resume_id: Mapped[str | None] = mapped_column(String, nullable=True)
    overall_score: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False, default=0
    )
    dimension_scores: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    matched_skills: Mapped[list[MatchedSkill]] = relationship(
        back_populates="match",
        cascade="all, delete-orphan",
    )
    missing_skills: Mapped[list[MissingSkill]] = relationship(
        back_populates="match",
        cascade="all, delete-orphan",
    )
    advantage_skills: Mapped[list[AdvantageSkill]] = relationship(
        back_populates="match",
        cascade="all, delete-orphan",
    )


class MatchedSkill(Base):
    __tablename__ = "match_matched_skills"
    __table_args__ = (
        CheckConstraint(
            "score >= 0 AND score <= 1",
            name="ck_match_matched_skills_score",
        ),
        Index("ix_match_matched_skills_match_id", "match_id"),
        Index("ix_match_matched_skills_skill_id", "skill_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    match_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("matches.match_id", ondelete="CASCADE"),
        nullable=False,
    )
    skill_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("skills.skill_id", ondelete="RESTRICT"),
        nullable=False,
    )
    skill_name: Mapped[str] = mapped_column(String(200), nullable=False)
    candidate_evidence: Mapped[str | None] = mapped_column(Text)
    score: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    job_evidence_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    match: Mapped[Match] = relationship(back_populates="matched_skills")
    skill: Mapped["Skill"] = relationship()  # noqa: F821


class MissingSkill(Base):
    __tablename__ = "match_missing_skills"
    __table_args__ = (
        CheckConstraint(
            "importance >= 0 AND importance <= 1",
            name="ck_match_missing_skills_importance",
        ),
        Index("ix_match_missing_skills_match_id", "match_id"),
        Index("ix_match_missing_skills_skill_id", "skill_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    match_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("matches.match_id", ondelete="CASCADE"),
        nullable=False,
    )
    skill_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("skills.skill_id", ondelete="RESTRICT"),
        nullable=False,
    )
    skill_name: Mapped[str] = mapped_column(String(200), nullable=False)
    importance: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    match: Mapped[Match] = relationship(back_populates="missing_skills")
    skill: Mapped["Skill"] = relationship()  # noqa: F821


class AdvantageSkill(Base):
    __tablename__ = "match_advantage_skills"
    __table_args__ = (
        Index("ix_match_advantage_skills_match_id", "match_id"),
        Index("ix_match_advantage_skills_skill_id", "skill_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    match_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("matches.match_id", ondelete="CASCADE"),
        nullable=False,
    )
    skill_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("skills.skill_id", ondelete="RESTRICT"),
        nullable=False,
    )
    skill_name: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    match: Mapped[Match] = relationship(back_populates="advantage_skills")
    skill: Mapped["Skill"] = relationship()  # noqa: F821


class Recommendation(Base):
    __tablename__ = "recommendations"
    __table_args__ = (
        Index("ix_recommendations_match_id", "match_id"),
        Index("ix_recommendations_target_job_id", "target_job_id"),
        Index("ix_recommendations_created_at", "created_at"),
    )

    recommendation_id: Mapped[str] = mapped_column(String, primary_key=True)
    match_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("matches.match_id", ondelete="CASCADE"),
        nullable=False,
    )
    target_job_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("jobs.job_id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    items: Mapped[list[RecommendationItem]] = relationship(
        back_populates="recommendation",
        cascade="all, delete-orphan",
        order_by="RecommendationItem.priority.desc(), RecommendationItem.created_at.asc()",
    )


class RecommendationItem(Base):
    __tablename__ = "recommendation_items"
    __table_args__ = (
        CheckConstraint(
            "priority IN ('high', 'medium', 'low')",
            name="ck_recommendation_items_priority",
        ),
        Index("ix_recommendation_items_recommendation_id", "recommendation_id"),
        Index("ix_recommendation_items_skill_id", "skill_id"),
    )

    item_id: Mapped[str] = mapped_column(String, primary_key=True)
    recommendation_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("recommendations.recommendation_id", ondelete="CASCADE"),
        nullable=False,
    )
    skill_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("skills.skill_id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="medium")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    suggested_actions: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    recommendation: Mapped[Recommendation] = relationship(back_populates="items")
    skill: Mapped["Skill | None"] = relationship()  # noqa: F821


class LearningPath(Base):
    __tablename__ = "learning_paths"
    __table_args__ = (
        Index("ix_learning_paths_match_id", "match_id"),
        Index("ix_learning_paths_target_job_id", "target_job_id"),
        Index("ix_learning_paths_created_at", "created_at"),
    )

    learning_path_id: Mapped[str] = mapped_column(String, primary_key=True)
    match_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("matches.match_id", ondelete="CASCADE"),
        nullable=False,
    )
    target_job_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("jobs.job_id", ondelete="CASCADE"),
        nullable=False,
    )
    time_budget_weeks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weekly_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_estimated_weeks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    steps: Mapped[list[LearningPathStep]] = relationship(
        back_populates="learning_path",
        cascade="all, delete-orphan",
        order_by="LearningPathStep.order.asc()",
    )


class LearningPathStep(Base):
    __tablename__ = "learning_path_steps"
    __table_args__ = (
        CheckConstraint(
            '"order" >= 1',
            name="ck_learning_path_steps_order",
        ),
        CheckConstraint(
            "estimated_weeks > 0",
            name="ck_learning_path_steps_estimated_weeks",
        ),
        Index("ix_learning_path_steps_learning_path_id", "learning_path_id"),
        Index("ix_learning_path_steps_order", "learning_path_id", "order"),
    )

    step_id: Mapped[str] = mapped_column(String, primary_key=True)
    learning_path_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("learning_paths.learning_path_id", ondelete="CASCADE"),
        nullable=False,
    )
    order: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    target_skills: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    estimated_weeks: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    deliverable: Mapped[str] = mapped_column(Text, nullable=False)
    resources: Mapped[list[dict]] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    learning_path: Mapped[LearningPath] = relationship(back_populates="steps")


__all__ = [
    "Match",
    "MatchedSkill",
    "MissingSkill",
    "AdvantageSkill",
    "Recommendation",
    "RecommendationItem",
    "LearningPath",
    "LearningPathStep",
]
