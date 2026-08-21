from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class GraphSnapshot(WorkspaceScoped, Base):
    __tablename__ = "graph_snapshots"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ready', 'building', 'failed')",
            name="ck_graph_snapshots_status",
        ),
        CheckConstraint("job_count >= 0", name="ck_graph_snapshots_job_count"),
        CheckConstraint("skill_count >= 0", name="ck_graph_snapshots_skill_count"),
        CheckConstraint("field_count >= 0", name="ck_graph_snapshots_field_count"),
        CheckConstraint(
            "evidence_count >= 0",
            name="ck_graph_snapshots_evidence_count",
        ),
        CheckConstraint("source_count >= 0", name="ck_graph_snapshots_source_count"),
        CheckConstraint("edge_count >= 0", name="ck_graph_snapshots_edge_count"),
        Index("ix_graph_snapshots_created_at", "created_at"),
    )

    snapshot_id: Mapped[str] = mapped_column(
        String,
        primary_key=True,
        default=lambda: f"snapshot_{uuid4().hex[:16]}",
    )
    label: Mapped[str | None] = mapped_column(String(200))
    job_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skill_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    field_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    evidence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    edge_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    rebuild_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    rebuild_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'ready'"),
    )


__all__ = ["GraphSnapshot"]
