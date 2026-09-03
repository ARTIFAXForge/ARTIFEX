"""Move global authentication events out of the workspace audit log.

认证事件（登录/登出/SSO/邀请）发生在进入任何工作区之前，不属于某个租户。此前它们被写进
默认工作区的 audit_logs，ws_default 的管理员因此能看到其他组织用户的登录记录与客户端 IP。
本迁移建全局表 auth_audit_logs，并把历史认证行搬过去。

Revision ID: 20260904_0095
Revises: 20260902_0094
Create Date: 2026-09-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260904_0095"
down_revision: str | Sequence[str] | None = "20260902_0094"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "auth_audit_logs",
        sa.Column("audit_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("result", sa.String(length=30), nullable=False),
        sa.Column("auth_method", sa.String(length=50), nullable=False),
        sa.Column("provider", sa.String(length=50), nullable=True),
        sa.Column("request_id", sa.String(), nullable=True),
        sa.Column("client_ip", sa.String(length=100), nullable=True),
        sa.Column("user_agent", sa.String(length=500), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("audit_id"),
    )
    op.create_index(
        "ix_auth_audit_logs_user_created",
        "auth_audit_logs",
        ["user_id", "created_at"],
    )
    op.create_index("ix_auth_audit_logs_created_at", "auth_audit_logs", ["created_at"])
    op.execute(
        """
        INSERT INTO auth_audit_logs (
            audit_id, user_id, action, result, auth_method, provider,
            request_id, client_ip, user_agent, error_code, created_at
        )
        SELECT audit_id,
               actor_id,
               action,
               coalesce(after_data ->> 'result', 'unknown'),
               coalesce(after_data ->> 'auth_method', 'unknown'),
               after_data ->> 'provider',
               request_id,
               after_data ->> 'client_ip',
               after_data ->> 'user_agent',
               after_data ->> 'error_code',
               created_at
        FROM audit_logs
        WHERE resource_type = 'authentication'
        """
    )
    op.execute("DELETE FROM audit_logs WHERE resource_type = 'authentication'")


def downgrade() -> None:
    op.execute(
        """
        INSERT INTO audit_logs (
            audit_id, workspace_id, actor_type, actor_id, action, resource_type,
            resource_id, before_data, after_data, request_id, created_at
        )
        SELECT audit_id,
               'ws_default',
               CASE WHEN user_id IS NULL THEN NULL ELSE 'user' END,
               user_id,
               action,
               'authentication',
               coalesce(user_id, provider, auth_method),
               NULL,
               jsonb_strip_nulls(jsonb_build_object(
                   'result', result,
                   'auth_method', auth_method,
                   'provider', provider,
                   'client_ip', client_ip,
                   'user_agent', user_agent,
                   'error_code', error_code
               )),
               request_id,
               created_at
        FROM auth_audit_logs
        """
    )
    op.drop_index("ix_auth_audit_logs_created_at", table_name="auth_audit_logs")
    op.drop_index("ix_auth_audit_logs_user_created", table_name="auth_audit_logs")
    op.drop_table("auth_audit_logs")
