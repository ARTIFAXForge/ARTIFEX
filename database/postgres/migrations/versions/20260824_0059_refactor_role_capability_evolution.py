"""separate role capability profiles from raw Skill extraction

Revision ID: 20260824_0059
Revises: 5cc2f6fc2da3
Create Date: 2026-08-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260824_0059"
down_revision = "5cc2f6fc2da3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "job_evolution_runs",
        "analysis_version",
        existing_type=sa.String(length=50),
        type_=sa.String(length=100),
        existing_nullable=False,
    )
    op.drop_constraint(
        "ck_job_evolution_runs_status",
        "job_evolution_runs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_job_evolution_runs_status",
        "job_evolution_runs",
        "status IN ('no_change', 'needs_review', 'approved', 'rejected', "
        "'blocked')",
    )
    op.add_column(
        "job_evolution_runs",
        sa.Column(
            "analysis_config",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "job_evolution_runs",
        sa.Column(
            "analysis_diagnostics",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "job_evolution_runs",
        sa.Column(
            "analysis_events",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "job_evolution_runs",
        sa.Column("analysis_profile_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "job_evolution_runs",
        sa.Column(
            "ready", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.create_check_constraint(
        "ck_job_evolution_runs_profile_hash",
        "job_evolution_runs",
        "analysis_profile_hash IS NULL OR char_length(analysis_profile_hash) = 64",
    )

    op.create_table(
        "role_capability_candidates",
        sa.Column("candidate_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("evolution_id", sa.String(length=64), nullable=False),
        sa.Column("item_type", sa.String(length=30), nullable=False),
        sa.Column("item_id", sa.String(length=200), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("requirement_level", sa.String(length=20), nullable=False),
        sa.Column("trend_state", sa.String(length=20), nullable=False),
        sa.Column("scope", sa.String(length=30), nullable=False),
        sa.Column("confidence", sa.Numeric(7, 6), nullable=False),
        sa.Column("publishable", sa.Boolean(), nullable=False),
        sa.Column(
            "decision",
            sa.String(length=20),
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "item_type IN ('skill', 'derived_capability')",
            name="ck_role_capability_candidates_item_type",
        ),
        sa.CheckConstraint(
            "requirement_level IN ('core', 'common', 'optional', 'excluded')",
            name="ck_role_capability_candidates_requirement_level",
        ),
        sa.CheckConstraint(
            "trend_state IN ('emerging', 'stable', 'declining')",
            name="ck_role_capability_candidates_trend_state",
        ),
        sa.CheckConstraint(
            "scope IN ('exact_role', 'child_specialization', 'context_only', "
            "'parent_generalized')",
            name="ck_role_capability_candidates_scope",
        ),
        sa.CheckConstraint(
            "decision IN ('pending', 'approved', 'rejected')",
            name="ck_role_capability_candidates_decision",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_role_capability_candidates_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["evolution_id"],
            ["job_evolution_runs.evolution_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("candidate_id"),
        sa.UniqueConstraint(
            "evolution_id",
            "item_type",
            "item_id",
            name="uq_role_capability_candidates_run_item",
        ),
    )
    op.create_index(
        "ix_role_capability_candidates_workspace_run",
        "role_capability_candidates",
        ["workspace_id", "evolution_id"],
    )
    op.create_index(
        "ix_role_capability_candidates_workspace_id",
        "role_capability_candidates",
        ["workspace_id"],
    )

    op.create_table(
        "role_capability_profile_versions",
        sa.Column("profile_version_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("source_evolution_id", sa.String(length=64), nullable=False),
        sa.Column(
            "previous_profile_version_id", sa.String(length=64), nullable=True
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("profile_hash", sa.String(length=64), nullable=False),
        sa.Column("algorithm_version", sa.String(length=100), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default="published", nullable=False
        ),
        sa.Column("published_by", sa.String(length=200), nullable=False),
        sa.Column("publish_note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "published_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "version > 0", name="ck_role_capability_profiles_version"
        ),
        sa.CheckConstraint(
            "status = 'published'", name="ck_role_capability_profiles_status"
        ),
        sa.CheckConstraint(
            "char_length(profile_hash) = 64",
            name="ck_role_capability_profiles_hash",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.job_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_evolution_id"],
            ["job_evolution_runs.evolution_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["previous_profile_version_id"],
            ["role_capability_profile_versions.profile_version_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("profile_version_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "job_id",
            "version",
            name="uq_role_capability_profiles_workspace_job_version",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "source_evolution_id",
            name="uq_role_capability_profiles_workspace_evolution",
        ),
    )
    op.create_index(
        "ix_role_capability_profiles_workspace_job_published",
        "role_capability_profile_versions",
        ["workspace_id", "job_id", "published_at"],
    )
    op.create_index(
        "ix_role_capability_profile_versions_workspace_id",
        "role_capability_profile_versions",
        ["workspace_id"],
    )

    op.create_table(
        "role_capability_profile_items",
        sa.Column("profile_item_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("profile_version_id", sa.String(length=64), nullable=False),
        sa.Column("item_type", sa.String(length=30), nullable=False),
        sa.Column("item_id", sa.String(length=200), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("requirement_level", sa.String(length=20), nullable=False),
        sa.Column("trend_state", sa.String(length=20), nullable=False),
        sa.Column("scope", sa.String(length=30), nullable=False),
        sa.Column("confidence", sa.Numeric(7, 6), nullable=False),
        sa.Column(
            "payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "item_type IN ('skill', 'derived_capability')",
            name="ck_role_capability_profile_items_item_type",
        ),
        sa.CheckConstraint(
            "requirement_level IN ('core', 'common', 'optional')",
            name="ck_role_capability_profile_items_requirement_level",
        ),
        sa.CheckConstraint(
            "trend_state IN ('emerging', 'stable', 'declining')",
            name="ck_role_capability_profile_items_trend_state",
        ),
        sa.CheckConstraint(
            "scope IN ('exact_role', 'parent_generalized')",
            name="ck_role_capability_profile_items_scope",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_role_capability_profile_items_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["profile_version_id"],
            ["role_capability_profile_versions.profile_version_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("profile_item_id"),
        sa.UniqueConstraint(
            "profile_version_id",
            "item_type",
            "item_id",
            name="uq_role_capability_profile_items_profile_item",
        ),
    )
    op.create_index(
        "ix_role_capability_profile_items_workspace_profile",
        "role_capability_profile_items",
        ["workspace_id", "profile_version_id"],
    )
    op.create_index(
        "ix_role_capability_profile_items_workspace_id",
        "role_capability_profile_items",
        ["workspace_id"],
    )

    op.create_table(
        "skill_profile_policies",
        sa.Column("policy_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("skill_id", sa.String(), nullable=False),
        sa.Column(
            "semantic_class",
            sa.String(length=30),
            server_default="specific_technology",
            nullable=False,
        ),
        sa.Column(
            "generic_context",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "profile_eligible",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "requires_context_resolution",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("context_family", sa.String(length=100), nullable=True),
        sa.Column(
            "rule_version",
            sa.String(length=100),
            server_default="skill-policy/1.0",
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "semantic_class IN ('specific_technology', 'knowledge', 'tool', "
            "'broad_topic', 'generic_context')",
            name="ck_skill_profile_policies_semantic_class",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["skill_id"], ["skills.skill_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("policy_id"),
        sa.UniqueConstraint(
            "workspace_id", "skill_id", name="uq_skill_profile_policies_skill"
        ),
    )
    op.create_index(
        "ix_skill_profile_policies_workspace_id",
        "skill_profile_policies",
        ["workspace_id"],
    )

    op.create_table(
        "role_taxonomy_relations",
        sa.Column("relation_id", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("parent_job_id", sa.String(), nullable=False),
        sa.Column("child_job_id", sa.String(), nullable=False),
        sa.Column(
            "relation_type",
            sa.String(length=30),
            server_default="specialization",
            nullable=False,
        ),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "parent_job_id <> child_job_id",
            name="ck_role_taxonomy_relations_no_self",
        ),
        sa.CheckConstraint(
            "relation_type = 'specialization'",
            name="ck_role_taxonomy_relations_type",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_role_taxonomy_relations_confidence",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.workspace_id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["parent_job_id"], ["jobs.job_id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["child_job_id"], ["jobs.job_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("relation_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "parent_job_id",
            "child_job_id",
            name="uq_role_taxonomy_relations_parent_child",
        ),
    )
    op.create_index(
        "ix_role_taxonomy_relations_workspace_id",
        "role_taxonomy_relations",
        ["workspace_id"],
    )

    op.add_column(
        "job_evolution_runs",
        sa.Column("applied_profile_version_id", sa.String(length=64), nullable=True),
    )
    op.create_foreign_key(
        "fk_job_evolution_runs_applied_profile_version",
        "job_evolution_runs",
        "role_capability_profile_versions",
        ["applied_profile_version_id"],
        ["profile_version_id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_job_evolution_runs_applied_profile_version",
        "job_evolution_runs",
        type_="foreignkey",
    )
    op.drop_column("job_evolution_runs", "applied_profile_version_id")
    op.drop_table("role_taxonomy_relations")
    op.drop_table("skill_profile_policies")
    op.drop_table("role_capability_profile_items")
    op.drop_table("role_capability_profile_versions")
    op.drop_table("role_capability_candidates")
    op.drop_constraint(
        "ck_job_evolution_runs_profile_hash",
        "job_evolution_runs",
        type_="check",
    )
    op.drop_column("job_evolution_runs", "ready")
    op.drop_column("job_evolution_runs", "analysis_profile_hash")
    op.drop_column("job_evolution_runs", "analysis_events")
    op.drop_column("job_evolution_runs", "analysis_diagnostics")
    op.drop_column("job_evolution_runs", "analysis_config")
    op.drop_constraint(
        "ck_job_evolution_runs_status",
        "job_evolution_runs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_job_evolution_runs_status",
        "job_evolution_runs",
        "status IN ('no_change', 'needs_review', 'approved', 'rejected')",
    )
    op.alter_column(
        "job_evolution_runs",
        "analysis_version",
        existing_type=sa.String(length=100),
        type_=sa.String(length=50),
        existing_nullable=False,
    )
