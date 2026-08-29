"""Index Agent Tool receipts by Run so the artifact projection stays bounded.

``listAgentRunArtifacts`` reads one Run's succeeded receipts in completion
order. ``agent_tool_receipts`` only carried ``ix_agent_tool_receipts_action_created``
(``workspace_id, action_id, ...``), which that query cannot use: it filters by
``run_id`` and ``status``. The table accumulates a row for every approved Tool
call in the Workspace, so each artifact-panel read degraded into a growing
scan.

Built ``CONCURRENTLY`` because the table is written on the Agent worker's hot
path; a plain ``CREATE INDEX`` would hold a write lock for the duration.

Revision ID: 20260829_0079
Revises: 20260830_0083
Create Date: 2026-08-29
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op


revision: str = "20260829_0079"
down_revision: str | Sequence[str] | None = "20260830_0083"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_INDEX_NAME = "ix_agent_tool_receipts_run_status"
_TABLE_NAME = "agent_tool_receipts"
_COLUMNS = ("workspace_id", "run_id", "status", "completed_at", "receipt_id")


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.create_index(
            _INDEX_NAME,
            _TABLE_NAME,
            _COLUMNS,
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(
            _INDEX_NAME,
            table_name=_TABLE_NAME,
            postgresql_concurrently=True,
        )
