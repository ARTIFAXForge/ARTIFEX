"""enhance resume skill candidate resolution

Revision ID: 20260804_0020
Revises: 20260803_0019
Create Date: 2026-08-04
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260804_0020"
down_revision: str | Sequence[str] | None = "20260803_0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "resume_skill_relations",
        sa.Column("source_skill_id", sa.String(length=64), nullable=False),
        sa.Column("target_skill_id", sa.String(length=64), nullable=False),
        sa.Column("relation_type", sa.String(length=30), nullable=False),
        sa.Column("source", sa.String(length=100), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source_skill_id <> target_skill_id",
            name="ck_resume_skill_relations_not_self",
        ),
        sa.CheckConstraint(
            "relation_type IN ('broader', 'narrower', 'related', "
            "'forbidden_equivalence')",
            name="ck_resume_skill_relations_type",
        ),
        sa.ForeignKeyConstraint(
            ["source_skill_id"],
            ["resume_skills.resume_skill_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["target_skill_id"],
            ["resume_skills.resume_skill_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("source_skill_id", "target_skill_id", "relation_type"),
    )
    op.create_index(
        "ix_resume_skill_relations_target",
        "resume_skill_relations",
        ["target_skill_id", "relation_type"],
    )

    op.drop_constraint(
        "ck_resume_run_skills_resolution_status",
        "resume_run_skills",
        type_="check",
    )
    op.drop_constraint(
        "ck_resume_run_skills_resolution_method",
        "resume_run_skills",
        type_="check",
    )
    op.drop_constraint(
        "ck_resume_run_skills_resolution_target",
        "resume_run_skills",
        type_="check",
    )
    op.create_check_constraint(
        "ck_resume_run_skills_resolution_status",
        "resume_run_skills",
        "resolution_status IN ('resolved', 'needs_review', 'unresolved', 'ambiguous')",
    )
    op.create_check_constraint(
        "ck_resume_run_skills_resolution_method",
        "resume_run_skills",
        "resolution_method IS NULL OR resolution_method IN "
        "('exact_name', 'alias', 'normalized_name', 'fuzzy')",
    )
    op.create_check_constraint(
        "ck_resume_run_skills_resolution_target",
        "resume_run_skills",
        "(resolution_status IN ('resolved', 'needs_review') "
        "AND resume_skill_id IS NOT NULL) OR "
        "(resolution_status IN ('unresolved', 'ambiguous') "
        "AND resume_skill_id IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_resume_run_skills_resolution_target",
        "resume_run_skills",
        type_="check",
    )
    op.drop_constraint(
        "ck_resume_run_skills_resolution_method",
        "resume_run_skills",
        type_="check",
    )
    op.drop_constraint(
        "ck_resume_run_skills_resolution_status",
        "resume_run_skills",
        type_="check",
    )
    op.execute(
        "UPDATE resume_run_skills SET resolution_status = 'unresolved', "
        "resume_skill_id = NULL, resolution_method = NULL "
        "WHERE resolution_status = 'needs_review'"
    )
    op.execute(
        "UPDATE resume_run_skills SET resolution_method = NULL "
        "WHERE resolution_method IN ('normalized_name', 'fuzzy')"
    )
    op.create_check_constraint(
        "ck_resume_run_skills_resolution_status",
        "resume_run_skills",
        "resolution_status IN ('resolved', 'unresolved', 'ambiguous')",
    )
    op.create_check_constraint(
        "ck_resume_run_skills_resolution_method",
        "resume_run_skills",
        "resolution_method IS NULL OR resolution_method IN ('exact_name', 'alias')",
    )
    op.create_check_constraint(
        "ck_resume_run_skills_resolution_target",
        "resume_run_skills",
        "(resolution_status = 'resolved' AND resume_skill_id IS NOT NULL) OR "
        "(resolution_status <> 'resolved' AND resume_skill_id IS NULL)",
    )
    op.drop_table("resume_skill_relations")
