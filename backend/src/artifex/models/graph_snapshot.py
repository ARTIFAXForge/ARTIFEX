from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.data_source import Base


class GraphSnapshot(Base):
    __tablename__ = "graph_snapshots"
    __table_args__ = (
        CheckConstraint(
            "snapshot_id LIKE 'snapshot_%'",
            name="ck_graph_snapshots_id",
        ),
        CheckConstraint(
            "field ~ '^[a-z][a-z0-9_]*$'",
            name="ck_graph_snapshots_field",
        ),
        Index(
            "ix_graph_snapshots_field_created_at",
            "field",
            "created_at",
        ),
    )

    snapshot_id: Mapped[str] = mapped_column(String, primary_key=True)
    field: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("occupation_fields.code", ondelete="RESTRICT"),
        nullable=False,
    )
    source_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    include_statuses: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    snapshot_note: Mapped[str | None] = mapped_column(Text)
    graph_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


__all__ = ["GraphSnapshot"]
