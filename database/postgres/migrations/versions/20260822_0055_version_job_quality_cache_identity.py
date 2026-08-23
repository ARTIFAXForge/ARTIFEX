"""version JD quality cache identity

Revision ID: 20260822_0055
Revises: 20260822_0053
Create Date: 2026-08-22 17:30:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op


revision: str = "20260822_0055"
down_revision: str | Sequence[str] | None = "20260822_0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "uq_job_quality_evaluations_snapshot_extraction_rubric",
        "job_quality_evaluations",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_job_quality_evaluations_versioned_snapshot",
        "job_quality_evaluations",
        [
            "workspace_id",
            "raw_posting_id",
            "extraction_id",
            "rubric_version",
            "model_name",
            "prompt_version",
            "evaluator_version",
            "score_policy_version",
        ],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_job_quality_evaluations_versioned_snapshot",
        "job_quality_evaluations",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_job_quality_evaluations_snapshot_extraction_rubric",
        "job_quality_evaluations",
        [
            "workspace_id",
            "raw_posting_id",
            "extraction_id",
            "rubric_version",
        ],
    )
