"""add dashboard evaluation and learning progress persistence"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260825_0069_dashboard"
down_revision: str | Sequence[str] | None = "20260825_0069"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _workspace_column() -> sa.Column[str]:
    return sa.Column("workspace_id", sa.String(), nullable=False)


def _created_at_column() -> sa.Column[sa.DateTime]:
    return sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_match_results_workspace_match",
        "match_results",
        ["workspace_id", "match_id"],
    )

    op.create_table(
        "evaluation_datasets",
        _workspace_column(),
        sa.Column("dataset_id", sa.String(length=64), nullable=False),
        sa.Column("dataset_name", sa.String(length=300), nullable=False),
        sa.Column("evaluation_type", sa.String(length=40), nullable=False),
        sa.Column("dataset_version", sa.String(length=100), nullable=False),
        sa.Column("prediction_model_version", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'ready'"),
            nullable=False,
        ),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        _created_at_column(),
        sa.CheckConstraint(
            "evaluation_type IN ('jd_parsing', 'resume_extraction', 'matching', "
            "'graph_schema', 'evolution')",
            name="ck_evaluation_datasets_type",
        ),
        sa.CheckConstraint(
            "status IN ('ready', 'archived')",
            name="ck_evaluation_datasets_status",
        ),
        sa.CheckConstraint(
            "sample_count > 0",
            name="ck_evaluation_datasets_sample_count",
        ),
        sa.CheckConstraint(
            "char_length(content_sha256) = 64",
            name="ck_evaluation_datasets_content_sha256",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            name="fk_evaluation_datasets_workspace",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("dataset_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "dataset_id",
            name="uq_evaluation_datasets_workspace_dataset",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "evaluation_type",
            "dataset_name",
            "dataset_version",
            "content_sha256",
            name="uq_evaluation_datasets_identity",
        ),
    )
    op.create_index(
        "ix_evaluation_datasets_workspace_id",
        "evaluation_datasets",
        ["workspace_id"],
    )
    op.create_index(
        "ix_evaluation_datasets_type_created",
        "evaluation_datasets",
        ["workspace_id", "evaluation_type", "created_at"],
    )

    op.create_table(
        "evaluation_cases",
        _workspace_column(),
        sa.Column("case_id", sa.String(length=64), nullable=False),
        sa.Column("dataset_id", sa.String(length=64), nullable=False),
        sa.Column("external_case_id", sa.String(length=100), nullable=False),
        sa.Column("input_summary", sa.String(length=1000), nullable=False),
        sa.Column("expected", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("actual", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            name="fk_evaluation_cases_workspace",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "dataset_id"],
            ["evaluation_datasets.workspace_id", "evaluation_datasets.dataset_id"],
            name="fk_evaluation_cases_workspace_dataset",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("case_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "case_id",
            name="uq_evaluation_cases_workspace_case",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "dataset_id",
            "external_case_id",
            name="uq_evaluation_cases_dataset_external",
        ),
    )
    op.create_index(
        "ix_evaluation_cases_workspace_id",
        "evaluation_cases",
        ["workspace_id"],
    )
    op.create_index(
        "ix_evaluation_cases_dataset",
        "evaluation_cases",
        ["workspace_id", "dataset_id", "external_case_id"],
    )

    op.create_table(
        "evaluation_runs",
        _workspace_column(),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("dataset_id", sa.String(length=64), nullable=False),
        sa.Column("evaluation_type", sa.String(length=40), nullable=False),
        sa.Column("model_version", sa.String(length=200), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "metrics",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "thresholds",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("primary_metric", sa.String(length=100), nullable=False),
        sa.Column("metric_policy_version", sa.String(length=100), nullable=False),
        sa.Column(
            "sample_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        _created_at_column(),
        sa.CheckConstraint(
            "evaluation_type IN ('jd_parsing', 'resume_extraction', 'matching', "
            "'graph_schema', 'evolution')",
            name="ck_evaluation_runs_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_evaluation_runs_status",
        ),
        sa.CheckConstraint(
            "sample_count >= 0",
            name="ck_evaluation_runs_sample_count",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            name="fk_evaluation_runs_workspace",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "dataset_id"],
            ["evaluation_datasets.workspace_id", "evaluation_datasets.dataset_id"],
            name="fk_evaluation_runs_workspace_dataset",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("run_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "run_id",
            name="uq_evaluation_runs_workspace_run",
        ),
    )
    op.create_index(
        "ix_evaluation_runs_workspace_id",
        "evaluation_runs",
        ["workspace_id"],
    )
    op.create_index(
        "ix_evaluation_runs_type_finished",
        "evaluation_runs",
        ["workspace_id", "evaluation_type", "finished_at", "created_at"],
    )
    op.create_index(
        "ix_evaluation_runs_dataset_created",
        "evaluation_runs",
        ["workspace_id", "dataset_id", "created_at"],
    )

    op.create_table(
        "evaluation_failures",
        _workspace_column(),
        sa.Column("failure_id", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("case_id", sa.String(length=64), nullable=False),
        sa.Column("input_summary", sa.String(length=1000), nullable=False),
        sa.Column("expected", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("actual", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error_type", sa.String(length=100), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        _created_at_column(),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            name="fk_evaluation_failures_workspace",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["evaluation_runs.workspace_id", "evaluation_runs.run_id"],
            name="fk_evaluation_failures_workspace_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "case_id"],
            ["evaluation_cases.workspace_id", "evaluation_cases.case_id"],
            name="fk_evaluation_failures_workspace_case",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("failure_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "failure_id",
            name="uq_evaluation_failures_workspace_failure",
        ),
    )
    op.create_index(
        "ix_evaluation_failures_workspace_id",
        "evaluation_failures",
        ["workspace_id"],
    )
    op.create_index(
        "ix_evaluation_failures_run_created",
        "evaluation_failures",
        ["workspace_id", "run_id", "created_at"],
    )

    op.create_table(
        "learning_path_progress_events",
        _workspace_column(),
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("learning_path_id", sa.String(length=64), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column(
            "evidence_refs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("assessment_match_id", sa.String(length=64), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        _created_at_column(),
        sa.CheckConstraint(
            "step_order > 0",
            name="ck_learning_path_progress_events_step_order",
        ),
        sa.CheckConstraint(
            "status IN ('not_started', 'in_progress', 'completed', 'blocked')",
            name="ck_learning_path_progress_events_status",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            name="fk_learning_path_progress_events_workspace",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "learning_path_id"],
            ["learning_paths.workspace_id", "learning_paths.learning_path_id"],
            name="fk_learning_path_progress_events_workspace_path",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "assessment_match_id"],
            ["match_results.workspace_id", "match_results.match_id"],
            name="fk_learning_path_progress_events_workspace_match",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("event_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "event_id",
            name="uq_learning_path_progress_events_workspace_event",
        ),
    )
    op.create_index(
        "ix_learning_path_progress_events_workspace_id",
        "learning_path_progress_events",
        ["workspace_id"],
    )
    op.create_index(
        "ix_learning_path_progress_events_path_observed",
        "learning_path_progress_events",
        [
            "workspace_id",
            "learning_path_id",
            "observed_at",
            "created_at",
            "event_id",
        ],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_learning_path_progress_events_path_observed",
        table_name="learning_path_progress_events",
    )
    op.drop_index(
        "ix_learning_path_progress_events_workspace_id",
        table_name="learning_path_progress_events",
    )
    op.drop_table("learning_path_progress_events")

    op.drop_index(
        "ix_evaluation_failures_run_created", table_name="evaluation_failures"
    )
    op.drop_index(
        "ix_evaluation_failures_workspace_id", table_name="evaluation_failures"
    )
    op.drop_table("evaluation_failures")

    op.drop_index("ix_evaluation_runs_dataset_created", table_name="evaluation_runs")
    op.drop_index("ix_evaluation_runs_type_finished", table_name="evaluation_runs")
    op.drop_index("ix_evaluation_runs_workspace_id", table_name="evaluation_runs")
    op.drop_table("evaluation_runs")

    op.drop_index("ix_evaluation_cases_dataset", table_name="evaluation_cases")
    op.drop_index("ix_evaluation_cases_workspace_id", table_name="evaluation_cases")
    op.drop_table("evaluation_cases")

    op.drop_index(
        "ix_evaluation_datasets_type_created", table_name="evaluation_datasets"
    )
    op.drop_index(
        "ix_evaluation_datasets_workspace_id", table_name="evaluation_datasets"
    )
    op.drop_table("evaluation_datasets")

    op.drop_constraint(
        "uq_match_results_workspace_match",
        "match_results",
        type_="unique",
    )
