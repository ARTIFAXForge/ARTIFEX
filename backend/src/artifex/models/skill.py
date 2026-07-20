from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.data_source import Base


class Skill(Base):
    __tablename__ = "skills"
    __table_args__ = (
        CheckConstraint(
            "category IN ('programming_language', 'framework', 'database', "
            "'cloud_native', 'ai_foundation', 'ai_application', "
            "'data_engineering', 'iot', 'engineering_practice', 'soft_skill')",
            name="ck_skills_category",
        ),
        CheckConstraint(
            "status IN ('draft', 'needs_review', 'published', 'archived', "
            "'approved', 'rejected')",
            name="ck_skills_status",
        ),
        CheckConstraint(
            "merged_into_skill_id IS NULL OR status = 'archived'",
            name="ck_skills_merged_status",
        ),
        CheckConstraint(
            "merged_into_skill_id IS NULL OR merged_into_skill_id <> skill_id",
            name="ck_skills_not_self_merged",
        ),
        UniqueConstraint(
            "normalized_name",
            name="uq_skills_normalized_name",
        ),
        Index("ix_skills_category_status", "category", "status"),
    )

    skill_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    merged_into_skill_id: Mapped[str | None] = mapped_column(
        ForeignKey("skills.skill_id", ondelete="RESTRICT")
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


class SkillAlias(Base):
    __tablename__ = "skill_aliases"
    __table_args__ = (
        UniqueConstraint(
            "normalized_alias",
            name="uq_skill_aliases_normalized_alias",
        ),
        Index("ix_skill_aliases_skill_id", "skill_id"),
    )

    alias_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    skill_id: Mapped[str] = mapped_column(
        ForeignKey("skills.skill_id", ondelete="CASCADE"), nullable=False
    )
    alias: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_alias: Mapped[str] = mapped_column(String(200), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SkillName(Base):
    __tablename__ = "skill_names"
    __table_args__ = (
        CheckConstraint(
            "name_type IN ('canonical', 'alias')",
            name="ck_skill_names_name_type",
        ),
        Index("ix_skill_names_skill_id", "skill_id"),
    )

    normalized_name: Mapped[str] = mapped_column(String(200), primary_key=True)
    skill_id: Mapped[str] = mapped_column(
        ForeignKey("skills.skill_id", ondelete="CASCADE"), nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    name_type: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = ["Skill", "SkillAlias", "SkillName"]
