"""bind Agent-created matching results to exact resources and Action

Revision ID: 20260820_0048
Revises: 20260819_0047
Create Date: 2026-08-20
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260820_0048"
down_revision: str | Sequence[str] | None = "20260819_0047"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_job_versions_workspace_job_version_id",
        "job_versions",
        ["workspace_id", "job_id", "job_version_id"],
    )
    op.create_unique_constraint(
        "uq_resume_parse_runs_workspace_resume_run",
        "resume_parse_runs",
        ["workspace_id", "resume_id", "parse_run_id"],
    )

    op.add_column(
        "match_results",
        sa.Column("job_version_id", sa.String(), nullable=True),
    )
    op.add_column(
        "match_results",
        sa.Column("resume_parse_run_id", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "match_results",
        sa.Column("agent_action_id", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "match_results",
        sa.Column("algorithm_version", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "match_results",
        sa.Column("origin_tool_name", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "match_results",
        sa.Column("origin_tool_version", sa.String(length=32), nullable=True),
    )
    op.create_foreign_key(
        "fk_match_results_workspace_job_version",
        "match_results",
        "job_versions",
        ["workspace_id", "target_job_id", "job_version_id"],
        ["workspace_id", "job_id", "job_version_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_match_results_workspace_resume_parse_run",
        "match_results",
        "resume_parse_runs",
        ["workspace_id", "resume_id", "resume_parse_run_id"],
        ["workspace_id", "resume_id", "parse_run_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_match_results_workspace_agent_action",
        "match_results",
        "agent_action_requests",
        ["workspace_id", "agent_action_id"],
        ["workspace_id", "action_id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_match_results_agent_provenance",
        "match_results",
        "(agent_action_id IS NULL AND origin_tool_name IS NULL AND "
        "origin_tool_version IS NULL) OR ("
        "agent_action_id IS NOT NULL AND job_version_id IS NOT NULL AND "
        "resume_id IS NOT NULL AND "
        "resume_parse_run_id IS NOT NULL AND "
        "algorithm_version IS NOT NULL AND "
        "origin_tool_name IS NOT NULL AND origin_tool_version IS NOT NULL AND "
        "origin_tool_name = 'matching.create_match' AND "
        "origin_tool_version = '1')",
    )
    op.create_index(
        "uq_match_results_agent_action",
        "match_results",
        ["workspace_id", "agent_action_id"],
        unique=True,
        postgresql_where=sa.text("agent_action_id IS NOT NULL"),
    )
    op.create_index(
        "ix_match_results_provenance",
        "match_results",
        [
            "workspace_id",
            "job_version_id",
            "resume_parse_run_id",
            "created_at",
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_match_results_provenance", table_name="match_results")
    op.drop_index("uq_match_results_agent_action", table_name="match_results")
    op.drop_constraint(
        "ck_match_results_agent_provenance",
        "match_results",
        type_="check",
    )
    op.drop_constraint(
        "fk_match_results_workspace_agent_action",
        "match_results",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_match_results_workspace_resume_parse_run",
        "match_results",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_match_results_workspace_job_version",
        "match_results",
        type_="foreignkey",
    )
    op.drop_column("match_results", "origin_tool_version")
    op.drop_column("match_results", "origin_tool_name")
    op.drop_column("match_results", "algorithm_version")
    op.drop_column("match_results", "agent_action_id")
    op.drop_column("match_results", "resume_parse_run_id")
    op.drop_column("match_results", "job_version_id")

    op.drop_constraint(
        "uq_resume_parse_runs_workspace_resume_run",
        "resume_parse_runs",
        type_="unique",
    )
    op.drop_constraint(
        "uq_job_versions_workspace_job_version_id",
        "job_versions",
        type_="unique",
    )
