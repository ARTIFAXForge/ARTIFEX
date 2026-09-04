"""评测页改接真实验收管线：新增 ``evaluation_acceptance_runs``。

原评测页接的是 ``evaluation_runs``：对已登记数据集里写死的 actual 重算分，零模型
调用、毫秒级结束，而且真实库里 ``evaluation_datasets`` 是空表。改版后的评测页
三个按钮（JD 解析 / 简历解析 / 人岗匹配）直接驱动 XH-202621 验收 runner，真调
生产抽取器逐条跑冻结金标，再用冻结语义评分器判分。这类运行有排队、逐条进度、
每次可选模型和抽样标注等状态，与旧表差异太大，单独建表而不改旧契约。

- ``phase`` / ``status`` 用 CHECK 约束收口；``status`` 与 ``created_at`` 的联合索引
  供 worker 认领 pending 行；
- ``completed_cases`` / ``failed_cases`` / ``progress`` 由 worker 逐条回写；
- ``requested_model`` / ``effective_model`` 记录本次运行选择的 LLM（同 Agent Run）；
- ``is_sampled`` 明确标注抽样运行，抽样成绩不能当正式成绩引用；
- ``locked_by`` / ``locked_until`` / ``attempt_count`` 是 worker 租约，runner 本身
  按 state 文件断点续跑，租约过期的运行会被重新排队。

Revision ID: 20260904_0098
Revises: 20260904_0097
Create Date: 2026-09-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "20260904_0098"
down_revision: str | Sequence[str] | None = "20260904_0097"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _jsonb_object_column(name: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(
        name,
        postgresql.JSONB(astext_type=sa.Text()),
        nullable=nullable,
        server_default=None if nullable else sa.text("'{}'::jsonb"),
    )


def upgrade() -> None:
    op.create_table(
        "evaluation_acceptance_runs",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("phase", sa.String(length=20), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("sample_limit", sa.Integer(), nullable=True),
        sa.Column(
            "is_sampled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "total_cases", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "completed_cases",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "failed_cases", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        _jsonb_object_column("progress"),
        sa.Column("profile_scenario", sa.String(length=64), nullable=False),
        sa.Column("requested_model", sa.String(length=300), nullable=True),
        sa.Column("effective_model", sa.String(length=300), nullable=True),
        sa.Column("dataset_id", sa.String(length=200), nullable=False),
        sa.Column("dataset_version", sa.String(length=100), nullable=False),
        sa.Column("taxonomy_sha256", sa.String(length=64), nullable=False),
        sa.Column("run_dir", sa.Text(), nullable=False),
        sa.Column("primary_metric", sa.String(length=100), nullable=False),
        sa.Column("metric_policy_version", sa.String(length=100), nullable=False),
        _jsonb_object_column("metrics"),
        _jsonb_object_column("thresholds"),
        sa.Column("passed", sa.Boolean(), nullable=True),
        _jsonb_object_column("report", nullable=True),
        _jsonb_object_column("prediction_sha256"),
        _jsonb_object_column("llm_profile"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("locked_by", sa.String(length=200), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("requested_by", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("run_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "run_id",
            name="uq_evaluation_acceptance_runs_workspace_run",
        ),
        sa.CheckConstraint(
            "phase IN ('jd', 'resume', 'matching')",
            name="ck_evaluation_acceptance_runs_phase",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed')",
            name="ck_evaluation_acceptance_runs_status",
        ),
        sa.CheckConstraint(
            "sample_limit IS NULL OR sample_limit > 0",
            name="ck_evaluation_acceptance_runs_sample_limit",
        ),
        sa.CheckConstraint(
            "total_cases >= 0 AND completed_cases >= 0 AND failed_cases >= 0",
            name="ck_evaluation_acceptance_runs_counts",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_evaluation_acceptance_runs_attempt_count",
        ),
    )
    op.create_index(
        "ix_evaluation_acceptance_runs_workspace_id",
        "evaluation_acceptance_runs",
        ["workspace_id"],
    )
    op.create_index(
        "ix_evaluation_acceptance_runs_workspace_created",
        "evaluation_acceptance_runs",
        ["workspace_id", "created_at"],
    )
    op.create_index(
        "ix_evaluation_acceptance_runs_status_created",
        "evaluation_acceptance_runs",
        ["status", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_evaluation_acceptance_runs_status_created",
        table_name="evaluation_acceptance_runs",
    )
    op.drop_index(
        "ix_evaluation_acceptance_runs_workspace_created",
        table_name="evaluation_acceptance_runs",
    )
    op.drop_index(
        "ix_evaluation_acceptance_runs_workspace_id",
        table_name="evaluation_acceptance_runs",
    )
    op.drop_table("evaluation_acceptance_runs")
