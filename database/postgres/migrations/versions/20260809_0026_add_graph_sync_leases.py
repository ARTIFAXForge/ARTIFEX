"""add graph sync outbox leases and aggregate ordering indexes

Revision ID: 20260809_0026
Revises: 20260808_0025
Create Date: 2026-08-09
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260809_0026"
down_revision: str | Sequence[str] | None = "20260808_0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "outbox_events",
        sa.Column("locked_by", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "outbox_events",
        sa.Column(
            "attempt_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_outbox_events_attempt_count",
        "outbox_events",
        "attempt_count >= 0",
    )
    op.create_check_constraint(
        "ck_outbox_events_lease_pair",
        "outbox_events",
        "(locked_by IS NULL) = (locked_until IS NULL)",
    )

    op.execute(
        sa.text(
            "UPDATE outbox_events AS event "
            "SET aggregate_type = 'job', "
            "aggregate_id = version.job_id, "
            "payload = event.payload || jsonb_build_object('job_id', version.job_id) "
            "FROM job_versions AS version "
            "WHERE event.event_type = 'job.published' "
            "AND version.workspace_id = event.workspace_id "
            "AND version.job_version_id = event.payload ->> 'job_version_id'"
        )
    )

    op.drop_index("ix_outbox_events_pending", table_name="outbox_events")
    op.create_index(
        "ix_outbox_events_pending",
        "outbox_events",
        ["status", "locked_until", "available_at", "created_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.drop_index("ix_outbox_events_aggregate", table_name="outbox_events")
    op.create_index(
        "ix_outbox_events_aggregate",
        "outbox_events",
        [
            "workspace_id",
            "aggregate_type",
            "aggregate_id",
            "status",
            "created_at",
            "event_id",
        ],
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE outbox_events "
            "SET aggregate_type = 'job_version', "
            "aggregate_id = payload ->> 'job_version_id', "
            "payload = payload - 'job_id' "
            "WHERE event_type = 'job.published'"
        )
    )

    op.drop_index("ix_outbox_events_aggregate", table_name="outbox_events")
    op.create_index(
        "ix_outbox_events_aggregate",
        "outbox_events",
        ["aggregate_type", "aggregate_id", "created_at"],
    )
    op.drop_index("ix_outbox_events_pending", table_name="outbox_events")
    op.create_index(
        "ix_outbox_events_pending",
        "outbox_events",
        ["status", "available_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.drop_constraint(
        "ck_outbox_events_lease_pair",
        "outbox_events",
        type_="check",
    )
    op.drop_constraint(
        "ck_outbox_events_attempt_count",
        "outbox_events",
        type_="check",
    )
    op.drop_column("outbox_events", "attempt_count")
    op.drop_column("outbox_events", "locked_until")
    op.drop_column("outbox_events", "locked_by")
