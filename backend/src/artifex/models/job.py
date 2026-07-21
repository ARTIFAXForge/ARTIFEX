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
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from artifex.models.data_source import Base


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "level IN ('intern', 'junior', 'intermediate', 'senior', 'expert')",
            name="ck_jobs_level",
        ),
        CheckConstraint(
            "status IN ('draft', 'needs_review', 'published', 'archived', "
            "'approved', 'rejected')",
            name="ck_jobs_status",
        ),
        CheckConstraint(
            "current_version >= 0",
            name="ck_jobs_current_version",
        ),
        Index("ix_jobs_normalized_name", "normalized_name", unique=True),
        Index("ix_jobs_status_updated_at", "status", "updated_at"),
        Index("idx_jobs_field_level_status", "field", "level", "status"),
    )

    job_id: Mapped[str] = mapped_column(String, primary_key=True)
<<<<<<< HEAD
    normalized_name: Mapped[str] = mapped_column(String(300), nullable=False, unique=True)
    field: Mapped[str] = mapped_column(String(50), nullable=False)
=======
    normalized_name: Mapped[str] = mapped_column(String(300), nullable=False)
    field: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("occupation_fields.code", ondelete="RESTRICT", onupdate="RESTRICT"),
        nullable=False,
    )
>>>>>>> origin/main
    level: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="draft")
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    published_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    versions: Mapped[list[JobVersion]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        order_by="JobVersion.version.desc()",
    )


class JobVersion(Base):
    __tablename__ = "job_versions"
    __table_args__ = (
        UniqueConstraint("job_id", "version", name="uq_job_versions_job_version"),
        CheckConstraint("version > 0", name="ck_job_versions_version"),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_job_versions_confidence",
        ),
        CheckConstraint(
            "review_status IN ('draft', 'needs_review', 'published', 'archived', "
            "'approved', 'rejected')",
            name="ck_job_versions_review_status",
        ),
        Index(
            "idx_job_versions_job_review_status",
            "job_id",
            "review_status",
        ),
    )

    job_version_id: Mapped[str] = mapped_column(String, primary_key=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("jobs.job_id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    job_name: Mapped[str] = mapped_column(String(300), nullable=False)
    definition: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    review_status: Mapped[str] = mapped_column(String(30), nullable=False, default="draft")
    change_reason: Mapped[str | None] = mapped_column(Text)
    reviewer: Mapped[str | None] = mapped_column(String(200))
    review_note: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    job: Mapped[Job] = relationship(back_populates="versions")
    skills: Mapped[list[JobVersionSkill]] = relationship(
        back_populates="job_version",
        cascade="all, delete-orphan",
    )
    responsibilities: Mapped[list[JobResponsibility]] = relationship(
        back_populates="job_version",
        cascade="all, delete-orphan",
        order_by="JobResponsibility.sort_order.asc()",
    )
    scenarios: Mapped[list[JobScenario]] = relationship(
        back_populates="job_version",
        cascade="all, delete-orphan",
        order_by="JobScenario.sort_order.asc()",
    )
    sources: Mapped[list[JobVersionSource]] = relationship(
        back_populates="job_version",
        cascade="all, delete-orphan",
    )


class JobVersionSource(Base):
    __tablename__ = "job_version_sources"

    job_version_id: Mapped[str] = mapped_column(
        ForeignKey("job_versions.job_version_id", ondelete="CASCADE"),
        primary_key=True,
    )
    raw_posting_id: Mapped[str] = mapped_column(
        ForeignKey("raw_job_postings.raw_posting_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    contribution_weight: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 4), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    job_version: Mapped[JobVersion] = relationship(back_populates="sources")


class JobResponsibility(Base):
    __tablename__ = "job_responsibilities"
    __table_args__ = (
        Index(
            "ix_job_responsibilities_job_version",
            "job_version_id",
            "sort_order",
        ),
    )

    responsibility_id: Mapped[str] = mapped_column(String, primary_key=True)
    job_version_id: Mapped[str] = mapped_column(
        ForeignKey("job_versions.job_version_id", ondelete="CASCADE"),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confidence: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False, default=0
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    job_version: Mapped[JobVersion] = relationship(back_populates="responsibilities")


class JobScenario(Base):
    __tablename__ = "job_scenarios"
    __table_args__ = (
        Index(
            "ix_job_scenarios_job_version",
            "job_version_id",
            "sort_order",
        ),
    )

    scenario_id: Mapped[str] = mapped_column(String, primary_key=True)
    job_version_id: Mapped[str] = mapped_column(
        ForeignKey("job_versions.job_version_id", ondelete="CASCADE"),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    job_version: Mapped[JobVersion] = relationship(back_populates="scenarios")


class JobVersionSkill(Base):
    __tablename__ = "job_version_skills"
    __table_args__ = (
        UniqueConstraint(
            "job_version_id",
            "skill_id",
            name="uq_job_version_skills_job_version_skill",
        ),
        CheckConstraint(
            "requirement_type IN ('required', 'preferred')",
            name="ck_job_version_skills_requirement_type",
        ),
        CheckConstraint(
            "weight >= 0 AND weight <= 1",
            name="ck_job_version_skills_weight",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_job_version_skills_confidence",
        ),
        Index(
            "ix_job_version_skills_job_version_requirement",
            "job_version_id",
            "requirement_type",
        ),
        Index("ix_job_version_skills_skill_id", "skill_id"),
    )

    job_version_skill_id: Mapped[str] = mapped_column(String, primary_key=True)
    job_version_id: Mapped[str] = mapped_column(
        ForeignKey("job_versions.job_version_id", ondelete="CASCADE"),
        nullable=False,
    )
    skill_id: Mapped[str] = mapped_column(
        ForeignKey("skills.skill_id", ondelete="RESTRICT"), nullable=False
    )
    requirement_type: Mapped[str] = mapped_column(String(20), nullable=False)
    weight: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    job_version: Mapped[JobVersion] = relationship(back_populates="skills")
    skill: Mapped["Skill"] = relationship()  # noqa: F821
    evidences: Mapped[list[JobSkillEvidence]] = relationship(
        back_populates="job_version_skill",
        cascade="all, delete-orphan",
    )


class JobSkillEvidence(Base):
    __tablename__ = "job_skill_evidences"
    __table_args__ = (Index("ix_job_skill_evidences_evidence_id", "evidence_id"),)

    job_version_skill_id: Mapped[str] = mapped_column(
        ForeignKey(
            "job_version_skills.job_version_skill_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )
    evidence_id: Mapped[str] = mapped_column(
        ForeignKey("evidences.evidence_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    job_version_skill: Mapped[JobVersionSkill] = relationship(back_populates="evidences")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_resource", "resource_type", "resource_id", "created_at"),
        Index("ix_audit_logs_actor", "actor_type", "actor_id", "created_at"),
    )

    audit_id: Mapped[str] = mapped_column(String, primary_key=True)
    actor_type: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[str] = mapped_column(String, nullable=False)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(50), nullable=False)
    resource_id: Mapped[str] = mapped_column(String, nullable=False)
    before_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    after_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "Job",
    "JobVersion",
    "JobVersionSource",
    "JobResponsibility",
    "JobScenario",
    "JobVersionSkill",
    "JobSkillEvidence",
    "AuditLog",
]
