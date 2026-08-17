"""bound graph projection retries with terminal states

Revision ID: 20260816_0037
Revises: 20260816_0036
Create Date: 2026-08-16
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260816_0037"
down_revision: str | Sequence[str] | None = "20260816_0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "graph_projection_states",
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="pending",
            nullable=False,
        ),
    )
    op.execute(
        """
        UPDATE graph_projection_states
        SET status = CASE
            WHEN desired_revision_no = synced_revision_no THEN 'synced'
            ELSE 'pending'
        END
        """
    )
    op.create_check_constraint(
        "ck_graph_projection_states_status",
        "graph_projection_states",
        "status IN ('pending', 'synced', 'failed')",
    )
    op.create_index(
        "ix_graph_projection_states_status_due",
        "graph_projection_states",
        [
            "status",
            "desired_revision_no",
            "synced_revision_no",
            "next_retry_at",
            "locked_until",
            "updated_at",
        ],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_graph_projection_states_status_due",
        table_name="graph_projection_states",
    )
    op.drop_constraint(
        "ck_graph_projection_states_status",
        "graph_projection_states",
        type_="check",
    )
    op.drop_column("graph_projection_states", "status")
