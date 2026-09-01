"""Add organization-level membership roles.

Revision ID: 20260901_0085
Revises: 20260830_0084
Create Date: 2026-09-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260901_0085"
down_revision: str | Sequence[str] | None = "20260830_0084"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organization_memberships",
        sa.Column(
            "role",
            sa.String(length=30),
            server_default="member",
            nullable=True,
        ),
    )

    # Start from the least-privileged role.  The two updates below only promote
    # identities for which the legacy schema contains authoritative ownership
    # evidence.
    op.execute(
        sa.text(
            """
            UPDATE organization_memberships
            SET role = 'member'
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE organization_memberships AS membership
            SET role = 'owner'
            FROM organizations AS organization
            WHERE organization.organization_id = membership.organization_id
              AND organization.created_by_user_id = membership.user_id
            """
        )
    )
    # Only the seeded bootstrap Organization can predate a durable created_by
    # marker.  Restrict the fallback to its seeded Workspace owner: promoting
    # arbitrary Workspace owners would silently grant cross-Workspace powers.
    op.execute(
        sa.text(
            """
            UPDATE organization_memberships AS organization_membership
            SET role = 'owner'
            FROM organizations AS organization
            WHERE organization.organization_id = organization_membership.organization_id
              AND organization.organization_id = 'org_default'
              AND organization.created_by_user_id IS NULL
              AND EXISTS (
                  SELECT 1
                  FROM workspaces AS workspace
                  JOIN workspace_memberships AS workspace_membership
                    ON workspace_membership.workspace_id = workspace.workspace_id
                  WHERE workspace.workspace_id = 'ws_default'
                    AND workspace.organization_id = organization.organization_id
                    AND workspace.deleted_at IS NULL
                    AND workspace_membership.user_id = organization_membership.user_id
                    AND workspace_membership.role = 'owner'
              )
            """
        )
    )

    op.create_check_constraint(
        "ck_organization_memberships_role",
        "organization_memberships",
        "role IN ('owner', 'admin', 'member')",
    )
    op.alter_column(
        "organization_memberships",
        "role",
        existing_type=sa.String(length=30),
        existing_server_default="member",
        nullable=False,
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_organization_memberships_role",
        "organization_memberships",
        type_="check",
    )
    op.drop_column("organization_memberships", "role")
