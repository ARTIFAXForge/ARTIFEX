"""Evidence-gated ecosystem skill candidates and JobVersion lineage."""

from __future__ import annotations

from datetime import datetime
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
from sqlalchemy.orm import Mapped, mapped_column, relationship

from artifex.models.base import Base, WorkspaceScoped


class EcosystemSkillCandidate(Base):
    """A durable capability candidate promoted from ecosystem observations.

    Candidates are global because their public evidence is global.  They are
    still not workspace skills until a generated JobVersion binds the
    candidate's verified ecosystem evidence to a workspace-owned ``Skill``.
    """

    __tablename__ = "ecosystem_skill_candidates"
    __table_args__ = (
        UniqueConstraint(
            "capability_id",
            name="uq_ecosystem_skill_candidates_capability",
        ),
        UniqueConstraint(
            "normalized_name",
            name="uq_ecosystem_skill_candidates_normalized_name",
        ),
        CheckConstraint(
            "status IN ('observed', 'verified', 'rejected', 'merged')",
            name="ck_ecosystem_skill_candidates_status",
        ),
        CheckConstraint(
            "lifecycle_state IN ('discovered', 'emerging', 'rising', "
            "'established', 'stable', 'declining', 'dormant', 'obsolete')",
            name="ck_ecosystem_skill_candidates_lifecycle",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_ecosystem_skill_candidates_confidence",
        ),
        CheckConstraint(
            "category IN ('software_development', 'data_ai', 'digital_tools', "
            "'infrastructure_network', 'cybersecurity_privacy', "
            "'hardware_automation', 'science_engineering', "
            "'quantitative_methods', 'business_finance', 'sales_marketing', "
            "'operations_supply_chain', 'service_customer', "
            "'law_policy_compliance', 'quality_safety', 'domain_knowledge', "
            "'design_creative', 'education_training', "
            "'language_communication', 'interpersonal', "
            "'management_leadership', 'physical_practical')",
            name="ck_ecosystem_skill_candidates_category",
        ),
        CheckConstraint(
            "independent_event_count >= 0 AND source_count >= 0 "
            "AND source_role_count >= 0 "
            "AND entity_count >= 0 AND practice_source_count >= 0 "
            "AND evidence_count >= 0",
            name="ck_ecosystem_skill_candidates_metrics",
        ),
        Index(
            "ix_ecosystem_skill_candidates_status_confidence",
            "status",
            "confidence",
        ),
        Index(
            "ix_ecosystem_skill_candidates_capability_status",
            "capability_id",
            "status",
        ),
    )

    candidate_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    capability_id: Mapped[str] = mapped_column(String(150), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(300), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    lifecycle_state: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(7, 6), nullable=False)
    independent_event_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_role_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    entity_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    practice_source_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    evidence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    aliases: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    verification_reasons: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    verified_at: Mapped[datetime | None] = mapped_column(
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

    evidence_links: Mapped[list[EcosystemSkillCandidateEvidence]] = relationship(
        back_populates="candidate",
        cascade="all, delete-orphan",
    )
    topic_links: Mapped[list[EcosystemSkillCandidateTopic]] = relationship(
        back_populates="candidate",
        cascade="all, delete-orphan",
    )


class EcosystemSkillCandidateEvidence(Base):
    """Exact ecosystem evidence supporting one candidate."""

    __tablename__ = "ecosystem_skill_candidate_evidence"
    __table_args__ = (
        Index(
            "ix_ecosystem_skill_candidate_evidence_evidence",
            "evidence_id",
        ),
    )

    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("ecosystem_skill_candidates.candidate_id", ondelete="CASCADE"),
        primary_key=True,
    )
    evidence_id: Mapped[str] = mapped_column(
        ForeignKey("ecosystem_trend_evidence.evidence_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    candidate: Mapped[EcosystemSkillCandidate] = relationship(
        back_populates="evidence_links"
    )


class EcosystemSkillCandidateTopic(Base):
    """Topic lineage used to explain how a candidate was discovered."""

    __tablename__ = "ecosystem_skill_candidate_topics"
    __table_args__ = (Index("ix_ecosystem_skill_candidate_topics_topic", "topic_id"),)

    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("ecosystem_skill_candidates.candidate_id", ondelete="CASCADE"),
        primary_key=True,
    )
    topic_id: Mapped[str] = mapped_column(
        ForeignKey("ecosystem_trend_topics.topic_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    candidate: Mapped[EcosystemSkillCandidate] = relationship(
        back_populates="topic_links"
    )


class JobVersionSkillEcosystemEvidence(WorkspaceScoped, Base):
    """Bind verified global ecosystem evidence to a workspace JobVersionSkill."""

    __tablename__ = "job_version_skill_ecosystem_evidence"
    __table_args__ = (
        Index(
            "ix_job_version_skill_ecosystem_evidence_evidence",
            "evidence_id",
        ),
        Index(
            "ix_job_version_skill_ecosystem_evidence_candidate",
            "candidate_id",
        ),
        ForeignKeyConstraint(
            ["candidate_id", "evidence_id"],
            [
                "ecosystem_skill_candidate_evidence.candidate_id",
                "ecosystem_skill_candidate_evidence.evidence_id",
            ],
            name="fk_job_version_skill_ecosystem_evidence_candidate_binding",
            ondelete="RESTRICT",
        ),
    )

    job_version_skill_id: Mapped[str] = mapped_column(
        ForeignKey(
            "job_version_skills.job_version_skill_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    evidence_id: Mapped[str] = mapped_column(
        primary_key=True,
    )
    candidate_id: Mapped[str] = mapped_column(
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    job_version_skill: Mapped[Any] = relationship(
        "JobVersionSkill",
        back_populates="ecosystem_evidence_links",
    )


__all__ = [
    "EcosystemSkillCandidate",
    "EcosystemSkillCandidateEvidence",
    "EcosystemSkillCandidateTopic",
    "JobVersionSkillEcosystemEvidence",
]
