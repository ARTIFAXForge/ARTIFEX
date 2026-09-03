from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import DateTime, Index, String, func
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


class AuthAuditLog(Base):
    """全局认证事件（登录、登出、SSO、邀请）。

    认证发生在进入任何工作区之前，不属于某个租户；此前把它写进默认工作区的
    audit_logs，ws_default 的管理员就能看到其他组织用户的登录记录与客户端 IP。
    """

    __tablename__ = "auth_audit_logs"
    __table_args__ = (
        Index("ix_auth_audit_logs_user_created", "user_id", "created_at"),
        Index("ix_auth_audit_logs_created_at", "created_at"),
    )

    audit_id: Mapped[str] = mapped_column(
        String,
        primary_key=True,
        default=lambda: f"auth_audit_{uuid4().hex}",
    )
    user_id: Mapped[str | None] = mapped_column(String)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    result: Mapped[str] = mapped_column(String(30), nullable=False)
    auth_method: Mapped[str] = mapped_column(String(50), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(50))
    request_id: Mapped[str | None] = mapped_column(String)
    client_ip: Mapped[str | None] = mapped_column(String(100))
    user_agent: Mapped[str | None] = mapped_column(String(500))
    error_code: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


__all__ = ["AuditLog", "AuthAuditLog"]
