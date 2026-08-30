"""Track invitation lifecycle and add multi-use workspace invite links.

Revision ID: 20260830_0084
Revises: 20260830_0081
Create Date: 2026-08-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260830_0084"
down_revision: str | Sequence[str] | None = "20260830_0081"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "workspace_invitations",
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "workspace_invitations",
        sa.Column(
            "send_count",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
    )
    op.add_column(
        "workspace_invitations",
        sa.Column(
            "last_sent_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    # 存量邀请都只发过一次，所以 send_count 的 server_default 就是正确答案；
    # last_sent_at 则回填成签发时间，否则整张表会显示成「刚刚发过」。
    op.execute(
        sa.text(
            """
            UPDATE workspace_invitations
            SET last_sent_at = created_at
            """
        )
    )
    op.create_check_constraint(
        "ck_workspace_invitations_send_count",
        "workspace_invitations",
        "send_count >= 1",
    )

    op.create_table(
        "workspace_invite_links",
        sa.Column("invite_link_id", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("code_prefix", sa.String(length=24), nullable=False),
        sa.Column("role", sa.String(length=30), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column(
            "used_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('data_manager', 'reviewer', 'analyst', 'viewer')",
            name="ck_workspace_invite_links_role",
        ),
        sa.CheckConstraint(
            "max_uses IS NULL OR max_uses > 0",
            name="ck_workspace_invite_links_max_uses",
        ),
        sa.CheckConstraint(
            "used_count >= 0",
            name="ck_workspace_invite_links_used_count",
        ),
        sa.CheckConstraint(
            "max_uses IS NULL OR used_count <= max_uses",
            name="ck_workspace_invite_links_capacity",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            name="fk_workspace_invite_links_workspace_id_workspaces",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.user_id"],
            name="fk_workspace_invite_links_created_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("invite_link_id"),
        sa.UniqueConstraint("code_hash", name="uq_workspace_invite_links_code_hash"),
    )
    op.create_index(
        "ix_workspace_invite_links_workspace_id",
        "workspace_invite_links",
        ["workspace_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_workspace_invite_links_workspace_id",
        table_name="workspace_invite_links",
    )
    op.drop_table("workspace_invite_links")

    op.drop_constraint(
        "ck_workspace_invitations_send_count",
        "workspace_invitations",
        type_="check",
    )
    op.drop_column("workspace_invitations", "last_sent_at")
    op.drop_column("workspace_invitations", "send_count")
    op.drop_column("workspace_invitations", "revoked_at")
