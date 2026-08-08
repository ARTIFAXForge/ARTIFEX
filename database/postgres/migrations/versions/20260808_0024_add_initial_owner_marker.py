"""add durable initial owner generation marker

Revision ID: 20260808_0024
Revises: 20260807_0023
Create Date: 2026-08-08
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260808_0024"
down_revision: str | Sequence[str] | None = "20260807_0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column(
            "initial_owner_generated_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.execute(
        sa.text(
            """
            UPDATE organizations AS organization
            SET initial_owner_generated_at = organization.updated_at
            WHERE organization.organization_id = 'org_default'
              AND (
                organization.created_by_user_id IS NOT NULL
                OR EXISTS (
                    SELECT 1
                    FROM workspaces AS workspace
                    JOIN workspace_memberships AS membership
                      ON membership.workspace_id = workspace.workspace_id
                    WHERE workspace.workspace_id = 'ws_default'
                      AND workspace.organization_id = organization.organization_id
                      AND membership.role = 'owner'
                )
              )
            """
        )
    )


def downgrade() -> None:
    op.drop_column("organizations", "initial_owner_generated_at")
