from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class SkillPairReviewRecord(WorkspaceScoped, Base):
    __tablename__ = "skill_pair_reviews"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "input_fingerprint",
            "policy_fingerprint",
            name="uq_skill_pair_reviews_input_policy_fingerprint",
        ),
        CheckConstraint(
            "reported_relation IN ('EXACT', 'RELATED', 'DIFFERENT', 'ABSTAIN')",
            name="ck_skill_pair_reviews_reported_relation",
        ),
        CheckConstraint(
            "applied_relation IN ('EXACT', 'RELATED', 'DIFFERENT', 'ABSTAIN')",
            name="ck_skill_pair_reviews_applied_relation",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_skill_pair_reviews_confidence",
        ),
    )

    review_id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
    )
    input_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    left_skill_id: Mapped[str] = mapped_column(String, nullable=False)
    right_skill_id: Mapped[str] = mapped_column(String, nullable=False)
    reported_relation: Mapped[str] = mapped_column(String(20), nullable=False)
    applied_relation: Mapped[str] = mapped_column(String(20), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(
        Numeric(5, 4),
        nullable=False,
    )
    reason_code: Mapped[str] = mapped_column(String(100), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


__all__ = ["SkillPairReviewRecord"]
