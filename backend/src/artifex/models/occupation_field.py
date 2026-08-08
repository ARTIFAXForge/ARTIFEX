from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import DEFAULT_WORKSPACE_ID, WorkspaceScoped
from artifex.models.data_source import Base
from artifex.models.enums import ReviewStatus


class OccupationField(WorkspaceScoped, Base):
    __tablename__ = "occupation_fields"
    __table_args__ = (
        CheckConstraint(
            "code ~ '^[a-z][a-z0-9_]*$'",
            name="ck_occupation_fields_code",
        ),
        CheckConstraint(
            "status IN ('draft', 'needs_review', 'published', 'archived', "
            "'approved', 'rejected')",
            name="ck_occupation_fields_status",
        ),
    )

    workspace_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("workspaces.workspace_id", ondelete="RESTRICT"),
        primary_key=True,
        default=DEFAULT_WORKSPACE_ID,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default=ReviewStatus.DRAFT.value,
        server_default=ReviewStatus.DRAFT.value,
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


__all__ = ["OccupationField"]
