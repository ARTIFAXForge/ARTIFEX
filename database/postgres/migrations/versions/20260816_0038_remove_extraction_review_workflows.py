"""make extracted catalog entries effective without approval workflows

Revision ID: 20260816_0038
Revises: 20260816_0037
Create Date: 2026-08-16
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260816_0038"
down_revision: str | Sequence[str] | None = "20260816_0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing catalog rows must not become unreachable after the review API is
    # removed. Archived and merged rows remain archived; all other legacy
    # review states become effective catalog data.
    op.execute(
        sa.text(
            "UPDATE skills SET status = 'published' "
            "WHERE status IN ('draft', 'needs_review', 'approved', 'rejected') "
            "AND merged_into_skill_id IS NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE occupation_fields SET status = 'published' "
            "WHERE status IN ('draft', 'needs_review', 'approved', 'rejected')"
        )
    )
    op.execute(
        sa.text(
            "UPDATE job_versions SET review_status = 'archived' "
            "WHERE review_status <> 'archived' AND version NOT IN ("
            "SELECT current_version FROM jobs WHERE jobs.job_id = job_versions.job_id"
            ")"
        )
    )
    op.execute(
        sa.text(
            "UPDATE job_versions SET review_status = 'published', "
            "published_at = COALESCE(published_at, now()) "
            "WHERE (job_id, version) IN ("
            "SELECT job_id, current_version FROM jobs"
            ")"
        )
    )
    op.execute(
        sa.text(
            "UPDATE jobs SET status = 'published', published_version = current_version "
            "WHERE status IN ('draft', 'needs_review', 'approved', 'rejected')"
        )
    )
    op.drop_constraint(
        "ck_resume_parse_runs_skill_review_mode",
        "resume_parse_runs",
        type_="check",
    )
    op.execute(sa.text("UPDATE resume_parse_runs SET skill_review_mode = 'auto'"))
    op.create_check_constraint(
        "ck_resume_parse_runs_skill_review_mode",
        "resume_parse_runs",
        "skill_review_mode IN ('auto', 'manual', 'skip')",
    )

    op.drop_constraint(
        "ck_resume_run_skills_resolution_method",
        "resume_run_skills",
        type_="check",
    )

    # Pending resume-skill candidates are materialized as ordinary active
    # resume skills before their legacy rows are removed. This is a data
    # migration, not an approval or auto-approval transition.
    op.execute(
        sa.text(
            """
            DO $$
            DECLARE candidate RECORD;
            DECLARE materialized_skill_id TEXT;
            BEGIN
                FOR candidate IN
                    SELECT workspace_id, candidate_id, proposed_name,
                           normalized_name, proposed_category
                    FROM resume_skill_review_candidates
                    WHERE status = 'pending'
                LOOP
                    materialized_skill_id :=
                        'rskill_legacy_' || md5(candidate.candidate_id);
                    INSERT INTO resume_skills (
                        workspace_id, resume_skill_id, name, normalized_name,
                        category, source, is_active
                    ) VALUES (
                        candidate.workspace_id, materialized_skill_id,
                        candidate.proposed_name, candidate.normalized_name,
                        COALESCE(candidate.proposed_category, 'other'),
                        'resume_extraction_auto', true
                    )
                    ON CONFLICT (workspace_id, normalized_name) DO NOTHING;

                    SELECT resume_skill_id
                    INTO materialized_skill_id
                    FROM resume_skills
                    WHERE workspace_id = candidate.workspace_id
                      AND normalized_name = candidate.normalized_name;

                    UPDATE resume_run_skills
                    SET resume_skill_id = materialized_skill_id,
                        resolution_status = 'resolved',
                        resolution_method = 'auto_created',
                        review_candidate_id = NULL
                    WHERE workspace_id = candidate.workspace_id
                      AND review_candidate_id = candidate.candidate_id;

                    DELETE FROM resume_skill_review_candidates AS legacy_candidate
                    WHERE legacy_candidate.workspace_id = candidate.workspace_id
                      AND legacy_candidate.candidate_id = candidate.candidate_id;
                END LOOP;
            END $$;
            """
        )
    )

    op.create_check_constraint(
        "ck_resume_run_skills_resolution_method",
        "resume_run_skills",
        "resolution_method IS NULL OR resolution_method IN "
        "('exact_name', 'alias', 'normalized_name', 'fuzzy', 'manual_review', "
        "'auto_created')",
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE resume_parse_runs SET skill_review_mode = 'skip' "
            "WHERE skill_review_mode = 'auto'"
        )
    )
    op.drop_constraint(
        "ck_resume_parse_runs_skill_review_mode",
        "resume_parse_runs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_resume_parse_runs_skill_review_mode",
        "resume_parse_runs",
        "skill_review_mode IN ('manual', 'skip')",
    )
    op.execute(
        sa.text(
            "UPDATE resume_run_skills SET resolution_method = 'normalized_name' "
            "WHERE resolution_method = 'auto_created'"
        )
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
        "('exact_name', 'alias', 'normalized_name', 'fuzzy', 'manual_review')",
    )
