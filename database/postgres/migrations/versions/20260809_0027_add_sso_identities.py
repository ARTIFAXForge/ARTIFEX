"""add scoped SSO identities and one-time OAuth state

Revision ID: 20260809_0027
Revises: 20260809_0026
Create Date: 2026-08-09
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260809_0027"
down_revision: str | Sequence[str] | None = "20260809_0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "created_via",
            sa.String(length=30),
            server_default="password",
            nullable=False,
        ),
    )
    op.alter_column("users", "created_via", server_default=None)

    op.add_column(
        "auth_identities",
        sa.Column("provider_app_id", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "auth_identities",
        sa.Column("provider_user_id", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "auth_identities",
        sa.Column("provider_union_id", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "auth_identities",
        sa.Column("tenant_id", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "auth_identities",
        sa.Column("email_verified", sa.Boolean(), nullable=True),
    )
    op.add_column(
        "auth_identities",
        sa.Column("phone", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "auth_identities",
        sa.Column("phone_verified", sa.Boolean(), nullable=True),
    )
    op.add_column(
        "auth_identities",
        sa.Column("display_name", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "auth_identities",
        sa.Column("avatar_url", sa.Text(), nullable=True),
    )
    op.add_column(
        "auth_identities",
        sa.Column("raw_profile", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "auth_identities",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.drop_constraint(
        "uq_auth_identities_provider_subject",
        "auth_identities",
        type_="unique",
    )
    op.create_check_constraint(
        "ck_auth_identities_provider_fields",
        "auth_identities",
        "(provider = 'local' AND provider_app_id IS NULL "
        "AND provider_user_id IS NULL) OR "
        "(provider <> 'local' AND provider_app_id IS NOT NULL "
        "AND provider_user_id IS NOT NULL)",
    )
    op.create_index(
        "uq_auth_identities_local_subject",
        "auth_identities",
        ["provider", "subject"],
        unique=True,
        postgresql_where=sa.text("provider = 'local'"),
    )
    op.create_index(
        "uq_auth_identities_external_subject",
        "auth_identities",
        ["provider", "provider_app_id", "provider_user_id"],
        unique=True,
        postgresql_where=sa.text("provider <> 'local'"),
    )
    op.create_index(
        "uq_auth_identities_user_provider",
        "auth_identities",
        ["user_id", "provider"],
        unique=True,
    )

    op.create_table(
        "sso_oauth_states",
        sa.Column("state_id", sa.String(), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=30), nullable=False),
        sa.Column("operation", sa.String(length=20), nullable=False),
        sa.Column("user_id", sa.String(), nullable=True),
        sa.Column("redirect_target", sa.Text(), nullable=True),
        sa.Column("authorization_code_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "operation IN ('login', 'bind')",
            name="ck_sso_oauth_states_operation",
        ),
        sa.CheckConstraint(
            "(operation = 'login' AND user_id IS NULL) OR "
            "(operation = 'bind' AND user_id IS NOT NULL)",
            name="ck_sso_oauth_states_operation_user",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            name="fk_sso_oauth_states_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("state_id"),
        sa.UniqueConstraint("state_hash", name="uq_sso_oauth_states_state_hash"),
    )
    op.create_index(
        "ix_sso_oauth_states_user_id",
        "sso_oauth_states",
        ["user_id"],
    )
    op.create_index(
        "ix_sso_oauth_states_expires_at",
        "sso_oauth_states",
        ["expires_at"],
    )
    op.create_index(
        "uq_sso_oauth_states_provider_code",
        "sso_oauth_states",
        ["provider", "authorization_code_hash"],
        unique=True,
        postgresql_where=sa.text("authorization_code_hash IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_sso_oauth_states_provider_code",
        table_name="sso_oauth_states",
    )
    op.drop_index(
        "ix_sso_oauth_states_expires_at",
        table_name="sso_oauth_states",
    )
    op.drop_index(
        "ix_sso_oauth_states_user_id",
        table_name="sso_oauth_states",
    )
    op.drop_table("sso_oauth_states")

    op.drop_index(
        "uq_auth_identities_user_provider",
        table_name="auth_identities",
    )
    op.drop_index(
        "uq_auth_identities_external_subject",
        table_name="auth_identities",
    )
    op.drop_index(
        "uq_auth_identities_local_subject",
        table_name="auth_identities",
    )
    op.drop_constraint(
        "ck_auth_identities_provider_fields",
        "auth_identities",
        type_="check",
    )
    op.create_unique_constraint(
        "uq_auth_identities_provider_subject",
        "auth_identities",
        ["provider", "subject"],
    )
    op.drop_column("auth_identities", "updated_at")
    op.drop_column("auth_identities", "raw_profile")
    op.drop_column("auth_identities", "avatar_url")
    op.drop_column("auth_identities", "display_name")
    op.drop_column("auth_identities", "phone_verified")
    op.drop_column("auth_identities", "phone")
    op.drop_column("auth_identities", "email_verified")
    op.drop_column("auth_identities", "tenant_id")
    op.drop_column("auth_identities", "provider_union_id")
    op.drop_column("auth_identities", "provider_user_id")
    op.drop_column("auth_identities", "provider_app_id")
    op.drop_column("users", "created_via")
