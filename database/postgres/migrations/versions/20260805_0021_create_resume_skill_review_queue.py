"""create resume skill review queue

Revision ID: 20260805_0021
Revises: 20260804_0020
Create Date: 2026-08-05
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260805_0021"
down_revision: str | Sequence[str] | None = "20260804_0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "resume_skill_review_candidates",
        sa.Column("candidate_id", sa.String(length=64), nullable=False),
        sa.Column("proposed_name", sa.String(length=200), nullable=False),
        sa.Column("normalized_name", sa.String(length=200), nullable=False),
        sa.Column("proposed_category", sa.String(length=100)),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("approved_resume_skill_id", sa.String(length=64)),
        sa.Column("reviewed_by", sa.String(length=200)),
        sa.Column("review_note", sa.Text()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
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
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_resume_skill_review_candidates_status",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_resume_skill_review_candidates_confidence",
        ),
        sa.CheckConstraint(
            "(status = 'pending' AND approved_resume_skill_id IS NULL "
            "AND reviewed_by IS NULL AND reviewed_at IS NULL) OR "
            "(status = 'approved' AND approved_resume_skill_id IS NOT NULL "
            "AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL) OR "
            "(status = 'rejected' AND approved_resume_skill_id IS NULL "
            "AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL "
            "AND review_note IS NOT NULL)",
            name="ck_resume_skill_review_candidates_state",
        ),
        sa.ForeignKeyConstraint(
            ["approved_resume_skill_id"],
            ["resume_skills.resume_skill_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("candidate_id"),
        sa.UniqueConstraint(
            "normalized_name",
            name="uq_resume_skill_review_candidates_normalized_name",
        ),
    )
    op.create_index(
        "ix_resume_skill_review_candidates_status_created",
        "resume_skill_review_candidates",
        ["status", sa.text("created_at DESC"), "candidate_id"],
    )

    op.add_column(
        "resume_run_skills",
        sa.Column("review_candidate_id", sa.String(length=64)),
    )
    op.create_foreign_key(
        "fk_resume_run_skills_review_candidate_id",
        "resume_run_skills",
        "resume_skill_review_candidates",
        ["review_candidate_id"],
        ["candidate_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_resume_run_skills_review_candidate",
        "resume_run_skills",
        ["review_candidate_id", "created_at"],
        postgresql_where=sa.text("review_candidate_id IS NOT NULL"),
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
        "ck_resume_run_skills_resolution_method",
        "resume_run_skills",
        "resolution_method IS NULL OR resolution_method IN "
        "('exact_name', 'alias', 'normalized_name', 'fuzzy', 'manual_review')",
    )
    op.create_check_constraint(
        "ck_resume_run_skills_resolution_target",
        "resume_run_skills",
        "(resolution_status = 'resolved' AND resume_skill_id IS NOT NULL) OR "
        "resolution_status = 'needs_review' OR "
        "(resolution_status IN ('unresolved', 'ambiguous') "
        "AND resume_skill_id IS NULL)",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE resume_run_skills SET "
        "resolution_status = CASE "
        "WHEN resolution_status = 'needs_review' AND resume_skill_id IS NULL "
        "THEN 'unresolved' ELSE resolution_status END, "
        "resolution_method = CASE "
        "WHEN resolution_method = 'manual_review' THEN NULL ELSE resolution_method END"
    )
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

    op.drop_index(
        "ix_resume_run_skills_review_candidate",
        table_name="resume_run_skills",
    )
    op.drop_constraint(
        "fk_resume_run_skills_review_candidate_id",
        "resume_run_skills",
        type_="foreignkey",
    )
    op.drop_column("resume_run_skills", "review_candidate_id")
    op.drop_index(
        "ix_resume_skill_review_candidates_status_created",
        table_name="resume_skill_review_candidates",
    )
    op.drop_table("resume_skill_review_candidates")
