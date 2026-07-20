"""create occupation fields

Revision ID: 20260720_0008
Revises: 20260719_0007
Create Date: 2026-07-20
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260720_0008"
down_revision: str | None = "20260719_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_LEGACY_FIELDS = (
    ("artificial_intelligence", "人工智能"),
    ("big_data", "大数据"),
    ("intelligent_system", "智能系统"),
    ("iot", "物联网"),
    ("cloud_computing", "云计算"),
    ("software_engineering", "软件工程"),
)


def upgrade() -> None:
    op.create_table(
        "occupation_fields",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=30),
            server_default="draft",
            nullable=False,
        ),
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
        sa.CheckConstraint(
            "code ~ '^[a-z][a-z0-9_]*$'",
            name="ck_occupation_fields_code",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'needs_review', 'published', 'archived', "
            "'approved', 'rejected')",
            name="ck_occupation_fields_status",
        ),
        sa.PrimaryKeyConstraint("code"),
    )

    fields_table = sa.table(
        "occupation_fields",
        sa.column("code", sa.String()),
        sa.column("display_name", sa.String()),
        sa.column("description", sa.Text()),
        sa.column("status", sa.String()),
    )
    op.bulk_insert(
        fields_table,
        [
            {
                "code": code,
                "display_name": display_name,
                "description": None,
                "status": "published",
            }
            for code, display_name in _LEGACY_FIELDS
        ],
    )

    op.alter_column(
        "jobs",
        "field",
        existing_type=sa.String(length=50),
        type_=sa.String(length=64),
        existing_nullable=False,
    )
    op.drop_constraint("ck_jobs_field", "jobs", type_="check")
    op.create_foreign_key(
        "fk_jobs_field_occupation_fields",
        "jobs",
        "occupation_fields",
        ["field"],
        ["code"],
        onupdate="RESTRICT",
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    legacy_values = ", ".join(f"'{code}'" for code, _ in _LEGACY_FIELDS)
    op.execute(
        sa.text(
            f"""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM occupation_fields
                    WHERE code NOT IN ({legacy_values})
                ) THEN
                    RAISE EXCEPTION
                        'cannot downgrade while dynamic occupation fields exist';
                END IF;
            END
            $$
            """
        )
    )
    op.drop_constraint(
        "fk_jobs_field_occupation_fields",
        "jobs",
        type_="foreignkey",
    )
    op.create_check_constraint(
        "ck_jobs_field",
        "jobs",
        "field IN ('artificial_intelligence', 'big_data', "
        "'intelligent_system', 'iot', 'cloud_computing', "
        "'software_engineering')",
    )
    op.alter_column(
        "jobs",
        "field",
        existing_type=sa.String(length=64),
        type_=sa.String(length=50),
        existing_nullable=False,
    )
    op.drop_table("occupation_fields")
