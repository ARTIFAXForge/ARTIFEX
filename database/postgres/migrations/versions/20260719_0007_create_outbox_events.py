"""create outbox events

Revision ID: 20260719_0007
Revises: 20260719_0006
Create Date: 2026-07-19
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260719_0007"
down_revision: str | None = "20260719_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "outbox_events",
        sa.Column("event_id", sa.String(), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("aggregate_type", sa.String(length=50), nullable=False),
        sa.Column("aggregate_id", sa.String(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "retry_count",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "retry_count >= 0",
            name="ck_outbox_events_retry_count",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processed', 'failed')",
            name="ck_outbox_events_status",
        ),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_outbox_events_aggregate",
        "outbox_events",
        ["aggregate_type", "aggregate_id", "created_at"],
    )
    op.create_index(
        "ix_outbox_events_pending",
        "outbox_events",
        ["status", "available_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )

    # Existing published versions must not be skipped when an installation first
    # adopts the outbox. Only the latest published version of each job is queued.
    op.execute(
        """
        INSERT INTO outbox_events (
            event_id,
            event_type,
            aggregate_type,
            aggregate_id,
            payload,
            status,
            retry_count,
            available_at,
            created_at
        )
        SELECT
            'evt_backfill_' || md5(version.job_version_id),
            'job.published',
            'job_version',
            version.job_version_id,
            jsonb_build_object('job_version_id', version.job_version_id),
            'pending',
            0,
            now(),
            now()
        FROM (
            SELECT DISTINCT ON (job_id)
                job_id,
                job_version_id,
                version
            FROM job_versions
            WHERE review_status = 'published'
            ORDER BY job_id, version DESC
        ) AS version
        """
    )


def downgrade() -> None:
    op.drop_index("ix_outbox_events_pending", table_name="outbox_events")
    op.drop_index("ix_outbox_events_aggregate", table_name="outbox_events")
    op.drop_table("outbox_events")
