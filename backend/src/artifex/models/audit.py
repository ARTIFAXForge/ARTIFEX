from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import DateTime, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from artifex.models.base import WorkspaceScoped
from artifex.models.data_source import Base


class AuditLog(WorkspaceScoped, Base):
    __tablename__ = "audit_logs"

    audit_id: Mapped[str] = mapped_column(
        String,
        primary_key=True,
        default=lambda: f"audit_{uuid4().hex}",
    )
    actor_type: Mapped[str | None] = mapped_column(String(30))
    actor_id: Mapped[str | None] = mapped_column(String)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(50), nullable=False)
    resource_id: Mapped[str] = mapped_column(String, nullable=False)
    before_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    request_id: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


__all__ = ["AuditLog"]
