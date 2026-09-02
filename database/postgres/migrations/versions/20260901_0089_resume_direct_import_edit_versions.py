"""Make successful resume parses directly available and version resume edits.

Revision ID: 20260901_0089
Revises: 20260901_0088
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260901_0089"
down_revision: str | Sequence[str] | None = "20260901_0088"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "resume_parse_runs",
        sa.Column("change_reason", sa.String(length=500), nullable=True),
    )
    op.drop_constraint(
        "ck_resume_parse_runs_trigger",
        "resume_parse_runs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_resume_parse_runs_trigger",
        "resume_parse_runs",
        "trigger IN ('upload', 'retry', 'reparse', 'edit', 'restore')",
    )

    # The former confidence gate kept successful parses out of the talent
    # library. Existing successful rows become published versions as part of
    # the migration; low confidence remains visible metadata, not admission
    # control.
    op.execute(
        sa.text(
            """
            UPDATE resume_reviews AS review
            SET status = 'confirmed',
                confirmation_source = 'auto',
                confirmed_by_actor_id = NULL,
                confirmed_at = COALESCE(run.finished_at, run.updated_at, NOW()),
                revision = review.revision + 1,
                updated_at = NOW()
            FROM resume_parse_runs AS run
            WHERE run.parse_run_id = review.parse_run_id
              AND run.status = 'succeeded'
              AND review.status <> 'confirmed'
            """
        )
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_resume_parse_runs_trigger",
        "resume_parse_runs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_resume_parse_runs_trigger",
        "resume_parse_runs",
        "trigger IN ('upload', 'retry', 'reparse')",
    )
    op.drop_column("resume_parse_runs", "change_reason")
