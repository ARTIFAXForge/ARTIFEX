"""reconcile JD quality validity-window semantics

Revision ID: 20260828_0082
Revises: 20260828_0081
Create Date: 2026-08-28

Some databases reached the current migration head with the legacy constraint
that only accepted a future ``valid_until``. Current immutable score snapshots
also preserve expired evidence, where ``valid_until <= score_as_of``. Recreate
the constraint so persisted rows match the model and evaluation contract.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260828_0082"
down_revision: str | Sequence[str] | None = "20260828_0081"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_QUALITY_TABLE = "job_quality_evaluations"
_CHECK_NAME = "ck_job_quality_evaluations_validity_window"
_CURRENT_CHECK = (
    "valid_until IS NULL OR "
    "(score_as_of IS NOT NULL AND "
    "((score_status = 'expired' AND valid_until <= score_as_of) OR "
    "(score_status <> 'expired' AND valid_until > score_as_of)))"
)
_LEGACY_CHECK = (
    "valid_until IS NULL OR "
    "(score_as_of IS NOT NULL AND valid_until > score_as_of)"
)


def upgrade() -> None:
    op.drop_constraint(_CHECK_NAME, _QUALITY_TABLE, type_="check")
    op.create_check_constraint(_CHECK_NAME, _QUALITY_TABLE, _CURRENT_CHECK)


def downgrade() -> None:
    bind = op.get_bind()
    expired_count = bind.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM job_quality_evaluations
            WHERE score_status = 'expired'
              AND valid_until IS NOT NULL
              AND valid_until <= score_as_of
            """
        )
    )
    if expired_count:
        raise RuntimeError(
            "job_quality_evaluations 已存在过期快照，拒绝恢复旧有效期约束"
        )

    op.drop_constraint(_CHECK_NAME, _QUALITY_TABLE, type_="check")
    op.create_check_constraint(_CHECK_NAME, _QUALITY_TABLE, _LEGACY_CHECK)
