from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class GraphProjectionStatus(StrEnum):
    PENDING = "pending"
    SYNCED = "synced"
    FAILED = "failed"


class GraphProjectionState(WorkspaceScoped, Base):
    """Desired/current revision for one rebuildable graph resource."""

    __tablename__ = "graph_projection_states"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "resource_type",
            "resource_id",
            name="uq_graph_projection_states_resource",
        ),
        CheckConstraint(
            "resource_type = 'job'",
            name="ck_graph_projection_states_resource_type",
        ),
        CheckConstraint(
            "desired_revision_no >= 0 AND synced_revision_no >= 0",
            name="ck_graph_projection_states_revision_numbers",
        ),
        CheckConstraint(
            "retry_count >= 0 AND attempt_count >= 0",
            name="ck_graph_projection_states_counters",
        ),
        CheckConstraint(
            "status IN ('pending', 'synced', 'failed')",
            name="ck_graph_projection_states_status",
        ),
        CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_graph_projection_states_lease_pair",
        ),
        Index(
            "ix_graph_projection_states_due",
            "desired_revision_no",
            "synced_revision_no",
            "next_retry_at",
            "locked_until",
            "updated_at",
        ),
        Index(
            "ix_graph_projection_states_status_due",
            "status",
            "desired_revision_no",
            "synced_revision_no",
            "next_retry_at",
            "locked_until",
            "updated_at",
        ),
        Index(
            "ix_graph_projection_states_workspace_freshness",
            "workspace_id",
            "resource_type",
            "status",
            "desired_revision_no",
            "synced_revision_no",
            "resource_id",
        ),
    )

    state_id: Mapped[str] = mapped_column(
        String,
        primary_key=True,
        default=lambda: f"gproj_{uuid4().hex}",
    )
    resource_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="job", server_default="job"
    )
    resource_id: Mapped[str] = mapped_column(String, nullable=False)
    desired_revision_no: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    synced_revision_no: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    desired_revision_id: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=GraphProjectionStatus.PENDING.value,
        server_default=GraphProjectionStatus.PENDING.value,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(4000))
    locked_by: Mapped[str | None] = mapped_column(String(200))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = ["GraphProjectionState", "GraphProjectionStatus"]
