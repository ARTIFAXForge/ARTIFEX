"""create identity, workspace, session, and rbac foundation

Revision ID: 20260807_0023
Revises: 20260805_0022
Create Date: 2026-08-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260807_0023"
down_revision: str | Sequence[str] | None = "20260805_0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_WORKSPACE_TABLES = (
    "data_sources",
    "import_tasks",
    "raw_job_postings",
    "cleaned_job_postings",
    "import_task_items",
    "extraction_runs",
    "evidences",
    "occupation_fields",
    "jobs",
    "job_versions",
    "job_version_sources",
    "job_responsibilities",
    "job_scenarios",
    "skills",
    "skill_aliases",
    "job_version_skills",
    "job_skill_evidences",
    "graph_snapshots",
    "outbox_events",
    "skill_pair_reviews",
    "resumes",
    "resume_parse_runs",
    "resume_skills",
    "resume_skill_aliases",
    "resume_skill_relations",
    "resume_skill_review_candidates",
    "resume_run_skills",
    "resume_job_skill_mappings",
    "audit_logs",
)

_WORKSPACE_UNIQUE_CONSTRAINTS = (
    (
        "data_sources",
        "uq_data_sources_name_type",
        ("name", "source_type"),
    ),
    (
        "skills",
        "uq_skills_normalized_name",
        ("normalized_name",),
    ),
    (
        "skill_aliases",
        "uq_skill_aliases_normalized_alias",
        ("normalized_alias",),
    ),
    (
        "skill_pair_reviews",
        "uq_skill_pair_reviews_input_policy_fingerprint",
        ("input_fingerprint", "policy_fingerprint"),
    ),
    (
        "resume_skills",
        "uq_resume_skills_normalized_name",
        ("normalized_name",),
    ),
    (
        "resume_skill_review_candidates",
        "uq_resume_skill_review_candidates_normalized_name",
        ("normalized_name",),
    ),
)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("email_normalized", sa.String(length=320), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="active", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('active', 'disabled')",
            name="ck_users_status",
        ),
        sa.PrimaryKeyConstraint("user_id"),
        sa.UniqueConstraint("email_normalized", name="uq_users_email_normalized"),
    )
    op.create_table(
        "organizations",
        sa.Column("organization_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("created_by_user_id", sa.String(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.user_id"],
            name="fk_organizations_created_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("organization_id"),
        sa.UniqueConstraint("slug", name="uq_organizations_slug"),
    )
    op.create_table(
        "workspaces",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("organization_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column(
            "reviewer_can_run_agent",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.organization_id"],
            name="fk_workspaces_organization_id_organizations",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id"),
        sa.UniqueConstraint(
            "organization_id",
            "slug",
            name="uq_workspaces_organization_slug",
        ),
    )
    op.create_index(
        "ix_workspaces_organization_id",
        "workspaces",
        ["organization_id"],
    )
    op.create_table(
        "auth_identities",
        sa.Column("identity_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=False),
        sa.Column("subject", sa.String(length=500), nullable=False),
        sa.Column("email_at_link", sa.String(length=320), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_auth_identities_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("identity_id"),
        sa.UniqueConstraint(
            "provider",
            "subject",
            name="uq_auth_identities_provider_subject",
        ),
    )
    op.create_index("ix_auth_identities_user_id", "auth_identities", ["user_id"])
    op.create_table(
        "local_password_credentials",
        sa.Column("identity_id", sa.String(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column(
            "bootstrap", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("bootstrap_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("bootstrap_consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "password_changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["identity_id"],
            ["auth_identities.identity_id"],
            name="fk_local_password_credentials_identity_id_auth_identities",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("identity_id"),
    )
    op.create_table(
        "organization_memberships",
        sa.Column("organization_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column(
            "joined_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.organization_id"],
            name="fk_organization_memberships_organization_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_organization_memberships_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id", "user_id"),
    )
    op.create_table(
        "workspace_memberships",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("role", sa.String(length=30), nullable=False),
        sa.Column(
            "joined_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "role IN ('owner', 'admin', 'data_manager', 'reviewer', 'analyst', 'viewer')",
            name="ck_workspace_memberships_role",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            name="fk_workspace_memberships_workspace_id_workspaces",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_workspace_memberships_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "user_id"),
    )
    op.create_index(
        "uq_workspace_memberships_one_owner",
        "workspace_memberships",
        ["workspace_id"],
        unique=True,
        postgresql_where=sa.text("role = 'owner'"),
    )
    op.create_table(
        "auth_sessions",
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("csrf_token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "bootstrap_restricted",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_auth_sessions_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("session_id"),
        sa.UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])
    op.create_table(
        "workspace_invitations",
        sa.Column("invitation_id", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("email_normalized", sa.String(length=320), nullable=False),
        sa.Column("role", sa.String(length=30), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("invited_by_user_id", sa.String(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "role IN ('admin', 'data_manager', 'reviewer', 'analyst', 'viewer')",
            name="ck_workspace_invitations_role",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            name="fk_workspace_invitations_workspace_id_workspaces",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["invited_by_user_id"],
            ["users.user_id"],
            name="fk_workspace_invitations_invited_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("invitation_id"),
        sa.UniqueConstraint("token_hash", name="uq_workspace_invitations_token_hash"),
    )
    op.create_index(
        "ix_workspace_invitations_workspace_id",
        "workspace_invitations",
        ["workspace_id"],
    )
    op.create_table(
        "workspace_api_keys",
        sa.Column("api_key_id", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("token_prefix", sa.String(length=24), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("role", sa.String(length=30), nullable=False),
        sa.Column("created_by_user_id", sa.String(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "role IN ('data_manager', 'reviewer', 'analyst', 'viewer')",
            name="ck_workspace_api_keys_role",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            name="fk_workspace_api_keys_workspace_id_workspaces",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.user_id"],
            name="fk_workspace_api_keys_created_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("api_key_id"),
        sa.UniqueConstraint("token_hash", name="uq_workspace_api_keys_token_hash"),
    )
    op.create_index(
        "ix_workspace_api_keys_workspace_id",
        "workspace_api_keys",
        ["workspace_id"],
    )
    op.create_index(
        "ix_workspace_api_keys_token_prefix",
        "workspace_api_keys",
        ["token_prefix"],
    )

    op.execute(
        sa.text(
            "INSERT INTO organizations (organization_id, name, slug) "
            "VALUES ('org_default', 'ARTIFEX', 'default')"
        )
    )
    op.execute(
        sa.text(
            "INSERT INTO workspaces (workspace_id, organization_id, name, slug) "
            "VALUES ('ws_default', 'org_default', 'Default Workspace', 'default')"
        )
    )

    for table_name in _WORKSPACE_TABLES:
        op.add_column(
            table_name,
            sa.Column(
                "workspace_id",
                sa.String(),
                server_default="ws_default",
                nullable=False,
            ),
        )
        op.create_foreign_key(
            f"fk_{table_name}_workspace_id_workspaces",
            table_name,
            "workspaces",
            ["workspace_id"],
            ["workspace_id"],
            ondelete="RESTRICT",
        )
        op.create_index(
            f"ix_{table_name}_workspace_id",
            table_name,
            ["workspace_id"],
        )
        op.alter_column(table_name, "workspace_id", server_default=None)

    op.drop_constraint(
        "fk_jobs_field_occupation_fields",
        "jobs",
        type_="foreignkey",
    )
    op.drop_constraint(
        "occupation_fields_pkey",
        "occupation_fields",
        type_="primary",
    )
    op.create_primary_key(
        "occupation_fields_pkey",
        "occupation_fields",
        ["workspace_id", "code"],
    )
    op.create_foreign_key(
        "fk_jobs_workspace_field_occupation_fields",
        "jobs",
        "occupation_fields",
        ["workspace_id", "field"],
        ["workspace_id", "code"],
        onupdate="RESTRICT",
        ondelete="RESTRICT",
    )

    for table_name, constraint_name, columns in _WORKSPACE_UNIQUE_CONSTRAINTS:
        op.drop_constraint(constraint_name, table_name, type_="unique")
        op.create_unique_constraint(
            constraint_name,
            table_name,
            ["workspace_id", *columns],
        )

    op.drop_index(
        "uq_cleaned_job_postings_canonical_content_hash",
        table_name="cleaned_job_postings",
    )
    op.create_index(
        "uq_cleaned_job_postings_canonical_content_hash",
        "cleaned_job_postings",
        ["workspace_id", "content_hash"],
        unique=True,
        postgresql_where=sa.text("canonical_raw_posting_id IS NULL"),
    )
    op.drop_index(
        "uq_extraction_runs_succeeded_fingerprint",
        table_name="extraction_runs",
    )
    op.create_index(
        "uq_extraction_runs_succeeded_fingerprint",
        "extraction_runs",
        ["workspace_id", "extraction_fingerprint"],
        unique=True,
        postgresql_where=sa.text(
            "status = 'succeeded' AND extraction_fingerprint <> 'legacy'"
        ),
    )
    op.drop_index(
        "uq_jobs_concept_normalized_name",
        table_name="jobs",
    )
    op.create_index(
        "uq_jobs_concept_normalized_name",
        "jobs",
        ["workspace_id", "normalized_name"],
        unique=True,
        postgresql_where=sa.text("identity_type = 'concept'"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_non_default_workspace = bool(
        bind.scalar(
            sa.text(
                "SELECT EXISTS ("
                "SELECT 1 FROM workspaces "
                "WHERE workspace_id <> 'ws_default'"
                ")"
            )
        )
    )
    if has_non_default_workspace:
        raise RuntimeError(
            "不能降级 20260807_0023：数据库包含非默认 Workspace；"
            "恢复全局唯一约束会丢失或冲突租户数据"
        )

    op.drop_index("uq_jobs_concept_normalized_name", table_name="jobs")
    op.create_index(
        "uq_jobs_concept_normalized_name",
        "jobs",
        ["normalized_name"],
        unique=True,
        postgresql_where=sa.text("identity_type = 'concept'"),
    )
    op.drop_index(
        "uq_extraction_runs_succeeded_fingerprint",
        table_name="extraction_runs",
    )
    op.create_index(
        "uq_extraction_runs_succeeded_fingerprint",
        "extraction_runs",
        ["extraction_fingerprint"],
        unique=True,
        postgresql_where=sa.text(
            "status = 'succeeded' AND extraction_fingerprint <> 'legacy'"
        ),
    )
    op.drop_index(
        "uq_cleaned_job_postings_canonical_content_hash",
        table_name="cleaned_job_postings",
    )
    op.create_index(
        "uq_cleaned_job_postings_canonical_content_hash",
        "cleaned_job_postings",
        ["content_hash"],
        unique=True,
        postgresql_where=sa.text("canonical_raw_posting_id IS NULL"),
    )

    for table_name, constraint_name, columns in reversed(
        _WORKSPACE_UNIQUE_CONSTRAINTS
    ):
        op.drop_constraint(constraint_name, table_name, type_="unique")
        op.create_unique_constraint(
            constraint_name,
            table_name,
            list(columns),
        )

    op.drop_constraint(
        "fk_jobs_workspace_field_occupation_fields",
        "jobs",
        type_="foreignkey",
    )
    op.drop_constraint(
        "occupation_fields_pkey",
        "occupation_fields",
        type_="primary",
    )
    op.create_primary_key(
        "occupation_fields_pkey",
        "occupation_fields",
        ["code"],
    )
    op.create_foreign_key(
        "fk_jobs_field_occupation_fields",
        "jobs",
        "occupation_fields",
        ["field"],
        ["code"],
        onupdate="RESTRICT",
        ondelete="RESTRICT",
    )

    for table_name in reversed(_WORKSPACE_TABLES):
        op.drop_index(f"ix_{table_name}_workspace_id", table_name=table_name)
        op.drop_constraint(
            f"fk_{table_name}_workspace_id_workspaces",
            table_name,
            type_="foreignkey",
        )
        op.drop_column(table_name, "workspace_id")

    op.drop_index("ix_workspace_api_keys_token_prefix", table_name="workspace_api_keys")
    op.drop_index("ix_workspace_api_keys_workspace_id", table_name="workspace_api_keys")
    op.drop_table("workspace_api_keys")
    op.drop_index(
        "ix_workspace_invitations_workspace_id", table_name="workspace_invitations"
    )
    op.drop_table("workspace_invitations")
    op.drop_index("ix_auth_sessions_expires_at", table_name="auth_sessions")
    op.drop_index("ix_auth_sessions_user_id", table_name="auth_sessions")
    op.drop_table("auth_sessions")
    op.drop_index(
        "uq_workspace_memberships_one_owner", table_name="workspace_memberships"
    )
    op.drop_table("workspace_memberships")
    op.drop_table("organization_memberships")
    op.drop_table("local_password_credentials")
    op.drop_index("ix_auth_identities_user_id", table_name="auth_identities")
    op.drop_table("auth_identities")
    op.drop_index("ix_workspaces_organization_id", table_name="workspaces")
    op.drop_table("workspaces")
    op.drop_table("organizations")
    op.drop_table("users")
