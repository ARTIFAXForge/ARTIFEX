"""Reconcile resume parse status and stage state.

Revision ID: 20260827_0077
Revises: 20260827_0076
Create Date: 2026-08-27

The development database received these state columns outside the checked-in
Alembic chain.  This migration is intentionally reconciliation-safe: it adds
the canonical columns and checks to clean databases while accepting the exact
objects when they are already present.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "20260827_0077"
down_revision: str | Sequence[str] | None = "20260827_0076"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_TABLE = "resume_parse_runs"
_CHECK_CONSTRAINTS = {
    "ck_resume_parse_runs_stage": (
        "stage IN ("
        "'queued', 'source_loading', 'text_extraction', 'cleaning', "
        "'skill_recall', 'llm_extraction', 'post_processing', 'persisting', "
        "'completed', 'cancelled', 'failed'"
        ")"
    ),
    "ck_resume_parse_runs_progress": "progress >= 0 AND progress <= 1",
    "ck_resume_parse_runs_completed_stages": (
        "jsonb_typeof(completed_stages) = 'array'"
    ),
    "ck_resume_parse_runs_state_version": "state_version >= 0",
    "ck_resume_parse_runs_status_stage": (
        "(status = 'succeeded' AND stage = 'completed' AND progress = 1) OR "
        "(status = 'failed' AND stage = 'failed') OR "
        "(status = 'cancelled' AND stage = 'cancelled') OR "
        "(status IN ('pending', 'running') AND "
        "stage NOT IN ('completed', 'cancelled', 'failed'))"
    ),
}


def _column_names() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {column["name"] for column in inspector.get_columns(_TABLE)}


def _check_constraint_names() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {
        constraint["name"]
        for constraint in inspector.get_check_constraints(_TABLE)
        if constraint["name"] is not None
    }


def upgrade() -> None:
    columns = _column_names()
    additions = (
        sa.Column(
            "stage",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'queued'"),
        ),
        sa.Column(
            "progress",
            sa.Numeric(precision=5, scale=4),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "completed_stages",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "stage_updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "state_version",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    missing_columns = {column.name for column in additions} - columns
    for column in additions:
        if column.name in missing_columns:
            op.add_column(_TABLE, column)

    op.get_bind().execute(
        sa.text(
            """
            UPDATE resume_parse_runs
            SET stage = CASE
                    WHEN status = 'succeeded' THEN 'completed'
                    WHEN status = 'failed' THEN 'failed'
                    WHEN status = 'cancelled' THEN 'cancelled'
                    WHEN stage IN ('completed', 'cancelled', 'failed') THEN 'queued'
                    ELSE stage
                END,
                progress = CASE
                    WHEN status = 'succeeded' THEN 1
                    ELSE LEAST(GREATEST(progress, 0), 1)
                END,
                completed_stages = CASE
                    WHEN :backfill_completed_stages
                        AND status = 'succeeded'
                        AND completed_stages = '[]'::jsonb
                    THEN '["queued", "source_loading", "text_extraction", "cleaning", "skill_recall", "llm_extraction", "post_processing", "persisting"]'::jsonb
                    ELSE completed_stages
                END,
                stage_updated_at = COALESCE(
                    finished_at,
                    started_at,
                    updated_at,
                    created_at,
                    now()
                ),
                state_version = COALESCE(state_version, 0)
            WHERE (status = 'succeeded' AND (
                    stage <> 'completed'
                    OR progress <> 1
                    OR (
                        :backfill_completed_stages
                        AND completed_stages = '[]'::jsonb
                    )
                ))
                OR (status = 'failed' AND stage <> 'failed')
                OR (status = 'cancelled' AND stage <> 'cancelled')
                OR (
                    status IN ('pending', 'running')
                    AND stage IN ('completed', 'cancelled', 'failed')
                )
            """
        ),
        {"backfill_completed_stages": bool(missing_columns)},
    )

    existing_constraints = _check_constraint_names()
    for name, condition in _CHECK_CONSTRAINTS.items():
        if name not in existing_constraints:
            op.create_check_constraint(name, _TABLE, condition)


def downgrade() -> None:
    constraints = _check_constraint_names()
    for name in reversed(tuple(_CHECK_CONSTRAINTS)):
        if name in constraints:
            op.drop_constraint(name, _TABLE, type_="check")

    columns = _column_names()
    for name in (
        "state_version",
        "stage_updated_at",
        "completed_stages",
        "progress",
        "stage",
    ):
        if name in columns:
            op.drop_column(_TABLE, name)
