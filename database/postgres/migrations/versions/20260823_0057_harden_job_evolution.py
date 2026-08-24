"""强化岗位演化就绪度、幂等审批与证据语义

Revision ID: 20260823_0057
Revises: 20260822_0056
Create Date: 2026-08-23 09:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260823_0057"
down_revision = "20260822_0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "job_evolution_runs",
        sa.Column("base_job_version", sa.Integer(), nullable=True),
    )
    op.execute(
        "UPDATE job_evolution_runs AS run "
        "SET base_job_version = job.current_version "
        "FROM jobs AS job WHERE job.job_id = run.job_id"
    )
    op.alter_column(
        "job_evolution_runs",
        "base_job_version",
        nullable=False,
    )
    op.add_column(
        "job_evolution_runs",
        sa.Column(
            "analysis_version",
            sa.String(length=50),
            nullable=False,
            server_default="job-evolution/1.0",
        ),
    )
    # 旧记录明确标记为 1.0；新写入必须显式声明实际运行的算法版本。
    op.alter_column(
        "job_evolution_runs",
        "analysis_version",
        server_default=None,
    )
    op.add_column(
        "job_evolution_runs",
        sa.Column("input_digest", sa.String(length=64), nullable=True),
    )
    op.execute(
        "UPDATE job_evolution_runs "
        "SET input_digest = md5(evolution_id) || md5(evolution_id || '_v1') "
        "WHERE input_digest IS NULL"
    )
    op.alter_column("job_evolution_runs", "input_digest", nullable=False)
    op.add_column(
        "job_evolution_runs",
        sa.Column(
            "readiness",
            sa.JSON(),
            nullable=True,
        ),
    )
    # 旧运行缺少可复现 cohort/来源/日期诊断，回填为结构完整但明确不可应用的状态。
    op.execute(
        """
        UPDATE job_evolution_runs
           SET readiness = json_build_object(
               'ready', false,
               'reason_codes', json_build_array('legacy_run_missing_readiness'),
               'selected_cohort', NULL,
               'linked_posting_count', 0,
               'missing_published_at_count', 0,
               'published_at_coverage', 0.0,
               'source_mix_overlap', 0.0,
               'baseline', json_build_object(
                   'raw_posting_count', baseline_posting_count,
                   'deduplicated_posting_count', baseline_posting_count,
                   'selected_posting_count', 0,
                   'duplicate_posting_count', 0,
                   'missing_extraction_count', baseline_posting_count,
                   'grounded_posting_count', 0,
                   'selected_cohort_coverage', 0.0,
                   'grounded_posting_share', 0.0,
                   'cohort_counts', json_build_array(),
                   'source_counts', json_build_array()
               ),
               'current', json_build_object(
                   'raw_posting_count', current_posting_count,
                   'deduplicated_posting_count', current_posting_count,
                   'selected_posting_count', 0,
                   'duplicate_posting_count', 0,
                   'missing_extraction_count', current_posting_count,
                   'grounded_posting_count', 0,
                   'selected_cohort_coverage', 0.0,
                   'grounded_posting_share', 0.0,
                   'cohort_counts', json_build_array(),
                   'source_counts', json_build_array()
               )
           )
         WHERE readiness IS NULL
        """
    )
    op.alter_column("job_evolution_runs", "readiness", nullable=False)
    op.add_column(
        "job_evolution_runs",
        sa.Column("approval_digest", sa.String(length=64), nullable=True),
    )
    op.create_check_constraint(
        "ck_job_evolution_runs_status",
        "job_evolution_runs",
        "status IN ('no_change', 'needs_review', 'approved', 'rejected')",
    )
    op.create_unique_constraint(
        "uq_job_evolution_runs_workspace_job_input",
        "job_evolution_runs",
        ["workspace_id", "job_id", "input_digest"],
    )
    op.add_column(
        "job_evolution_changes",
        sa.Column(
            "evidence_ids",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
    )
    op.create_index(
        "ix_raw_job_postings_workspace_published_source",
        "raw_job_postings",
        ["workspace_id", "published_at", "source_id", "content_hash"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_raw_job_postings_workspace_published_source",
        table_name="raw_job_postings",
    )
    op.drop_column("job_evolution_changes", "evidence_ids")
    op.drop_constraint(
        "uq_job_evolution_runs_workspace_job_input",
        "job_evolution_runs",
        type_="unique",
    )
    op.drop_constraint(
        "ck_job_evolution_runs_status",
        "job_evolution_runs",
        type_="check",
    )
    op.drop_column("job_evolution_runs", "approval_digest")
    op.drop_column("job_evolution_runs", "readiness")
    op.drop_column("job_evolution_runs", "input_digest")
    op.drop_column("job_evolution_runs", "analysis_version")
    op.drop_column("job_evolution_runs", "base_job_version")


__all__ = ["downgrade", "upgrade"]
