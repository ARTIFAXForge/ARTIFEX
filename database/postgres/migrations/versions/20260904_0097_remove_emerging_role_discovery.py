"""remove emerging role discovery (链路 A 分析候选池) tables

新兴岗位发现仅保留定向生成链路（POST /emerging-jobs/generate），
分析发现链路的四张候选表随之移除；downgrade 复现
20260820_0042 建表、20260824_0057 与 20260904_0096 扩列后的完整 DDL。

Revision ID: 20260904_0097
Revises: 20260904_0096
Create Date: 2026-09-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20260904_0097"
down_revision: str | Sequence[str] | None = "20260904_0096"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("emerging_role_skills")
    op.drop_table("emerging_role_members")
    op.drop_table("emerging_role_candidates")
    op.drop_table("emerging_role_discovery_runs")


def downgrade() -> None:
    op.create_table(
        "emerging_role_discovery_runs",
        sa.Column("discovery_run_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("analysis_version", sa.String(length=64), nullable=False),
        sa.Column("novelty_threshold", sa.Numeric(5, 4), nullable=False),
        sa.Column("min_cluster_members", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("listed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("novel_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cluster_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("candidate_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "novelty_threshold >= 0 AND novelty_threshold <= 1",
            name="ck_emerging_runs_novelty_threshold",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("discovery_run_id"),
    )
    op.create_index(
        "ix_emerging_runs_workspace_created",
        "emerging_role_discovery_runs",
        ["workspace_id", "created_at"],
    )

    op.create_table(
        "emerging_role_candidates",
        sa.Column("candidate_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("discovery_run_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("field_hint", sa.String(length=64), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("novelty_score", sa.Numeric(5, 4), nullable=False, server_default="0"),
        sa.Column("coherence_score", sa.Numeric(5, 4), nullable=False, server_default="0"),
        sa.Column("member_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="needs_review"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("growing_share", sa.Numeric(5, 4), nullable=False, server_default="0"),
        sa.Column(
            "dynamic_evaluated_skills",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "dynamic_sample_available",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "core_responsibilities",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "application_scenarios",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.CheckConstraint(
            "novelty_score >= 0 AND novelty_score <= 1",
            name="ck_emerging_candidates_novelty",
        ),
        sa.CheckConstraint(
            "coherence_score >= 0 AND coherence_score <= 1",
            name="ck_emerging_candidates_coherence",
        ),
        sa.CheckConstraint("member_count > 0", name="ck_emerging_candidates_member_count"),
        sa.CheckConstraint(
            "status IN ('draft', 'needs_review', 'approved', 'rejected', 'published')",
            name="ck_emerging_candidates_status",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["discovery_run_id"],
            ["emerging_role_discovery_runs.discovery_run_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("candidate_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "candidate_id",
            name="uq_emerging_candidates_workspace_candidate",
        ),
    )
    op.create_index(
        "ix_emerging_candidates_run",
        "emerging_role_candidates",
        ["discovery_run_id"],
    )
    op.create_index(
        "ix_emerging_candidates_workspace",
        "emerging_role_candidates",
        ["workspace_id"],
    )
    op.create_index(
        "ix_emerging_candidates_status_novelty",
        "emerging_role_candidates",
        ["status", "novelty_score"],
    )

    op.create_table(
        "emerging_role_members",
        sa.Column("candidate_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("job_version_id", sa.String(), nullable=True),
        sa.Column("member_name", sa.String(length=300), nullable=False),
        sa.Column("field", sa.String(length=64), nullable=False),
        sa.Column("novelty_score", sa.Numeric(5, 4), nullable=False, server_default="0"),
        sa.Column("weight", sa.Numeric(5, 4), nullable=False, server_default="0"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "novelty_score >= 0 AND novelty_score <= 1",
            name="ck_emerging_members_novelty",
        ),
        sa.CheckConstraint(
            "weight >= 0 AND weight <= 1",
            name="ck_emerging_members_weight",
        ),
        sa.CheckConstraint("sort_order > 0", name="ck_emerging_members_sort_order"),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["emerging_role_candidates.candidate_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.job_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("candidate_id", "job_id"),
    )
    op.create_index(
        "ix_emerging_members_job",
        "emerging_role_members",
        ["job_id"],
    )
    op.create_index(
        "ix_emerging_members_workspace_member",
        "emerging_role_members",
        ["workspace_id", "candidate_id"],
    )

    op.create_table(
        "emerging_role_skills",
        sa.Column("candidate_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("skill_id", sa.String(), nullable=False),
        sa.Column("skill_name", sa.String(length=200), nullable=False),
        sa.Column("requirement_type", sa.String(length=20), nullable=False),
        sa.Column("weight", sa.Numeric(5, 4), nullable=False, server_default="0"),
        sa.Column("member_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "requirement_type IN ('required', 'preferred')",
            name="ck_emerging_skills_requirement_type",
        ),
        sa.CheckConstraint(
            "weight >= 0 AND weight <= 1",
            name="ck_emerging_skills_weight",
        ),
        sa.CheckConstraint("member_count > 0", name="ck_emerging_skills_member_count"),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["emerging_role_candidates.candidate_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["skill_id"], ["skills.skill_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("candidate_id", "skill_id"),
    )
    op.create_index(
        "ix_emerging_skills_skill",
        "emerging_role_skills",
        ["skill_id"],
    )
    op.create_index(
        "ix_emerging_skills_workspace_candidate",
        "emerging_role_skills",
        ["workspace_id", "candidate_id"],
    )
