"""harden login throttling and invitation uniqueness

Revision ID: 20260808_0025
Revises: 20260808_0024
Create Date: 2026-08-08
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260808_0025"
down_revision: str | Sequence[str] | None = "20260808_0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            WITH ranked AS (
                SELECT invitation_id,
                       row_number() OVER (
                           PARTITION BY workspace_id, email_normalized
                           ORDER BY created_at DESC, invitation_id DESC
                       ) AS row_number
                FROM workspace_invitations
            )
            DELETE FROM workspace_invitations AS invitation
            USING ranked
            WHERE invitation.invitation_id = ranked.invitation_id
              AND ranked.row_number > 1
            """
        )
    )
    op.create_unique_constraint(
        "uq_workspace_invitations_workspace_email",
        "workspace_invitations",
        ["workspace_id", "email_normalized"],
    )

    op.create_table(
        "auth_login_throttles",
        sa.Column("throttle_key", sa.String(length=64), nullable=False),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "window_started_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "blocked_until",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_auth_login_throttles_attempt_count",
        ),
        sa.PrimaryKeyConstraint("throttle_key"),
    )
    op.create_index(
        "ix_auth_login_throttles_blocked_until",
        "auth_login_throttles",
        ["blocked_until"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_auth_login_throttles_blocked_until",
        table_name="auth_login_throttles",
    )
    op.drop_table("auth_login_throttles")
    op.drop_constraint(
        "uq_workspace_invitations_workspace_email",
        "workspace_invitations",
        type_="unique",
    )
