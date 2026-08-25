"""Persist version-bound candidate evidence and explainable match assessments."""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20260825_0068"
down_revision: str | Sequence[str] | None = (
    "20260824_0057",
    "20260824_0066",
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _workspace_column() -> sa.Column:
    return sa.Column(
        "workspace_id",
        sa.String(),
        sa.ForeignKey("workspaces.workspace_id", ondelete="RESTRICT"),
        nullable=False,
    )


def _created_column() -> sa.Column:
    return sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
    )


def _workspace_index(table_name: str) -> None:
    op.create_index(f"ix_{table_name}_workspace_id", table_name, ["workspace_id"])


def upgrade() -> None:
    op.add_column(
        "resume_run_skills", sa.Column("canonical_skill_id", sa.String(), nullable=True)
    )
    op.create_foreign_key(
        "fk_resume_run_skills_canonical_skill_id",
        "resume_run_skills",
        "skills",
        ["canonical_skill_id"],
        ["skill_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_resume_run_skills_canonical_skill",
        "resume_run_skills",
        ["canonical_skill_id", "parse_run_id"],
        postgresql_where=sa.text("canonical_skill_id IS NOT NULL"),
    )

    op.create_table(
        "candidate_evidence_build_runs",
        sa.Column("evidence_run_id", sa.String(length=64), primary_key=True),
        _workspace_column(),
        sa.Column("resume_id", sa.String(length=64), nullable=False),
        sa.Column("resume_parse_run_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("builder_version", sa.String(length=80), nullable=False),
        sa.Column("model_name", sa.String(length=200), nullable=True),
        sa.Column("prompt_version", sa.String(length=80), nullable=True),
        sa.Column("profile", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column(
            "warnings",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        _created_column(),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["workspace_id", "resume_id", "resume_parse_run_id"],
            [
                "resume_parse_runs.workspace_id",
                "resume_parse_runs.resume_id",
                "resume_parse_runs.parse_run_id",
            ],
            name="fk_candidate_evidence_run_workspace_parse",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "resume_parse_run_id",
            "builder_version",
            name="uq_candidate_evidence_run_parse_builder",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed')",
            name="ck_candidate_evidence_build_runs_status",
        ),
        sa.CheckConstraint(
            "status <> 'succeeded' OR profile IS NOT NULL",
            name="ck_candidate_evidence_build_runs_succeeded_profile",
        ),
    )
    _workspace_index("candidate_evidence_build_runs")
    op.create_index(
        "ix_candidate_evidence_build_runs_resume",
        "candidate_evidence_build_runs",
        ["workspace_id", "resume_id", "created_at"],
    )

    op.create_table(
        "candidate_experience_episodes",
        sa.Column("episode_id", sa.String(length=64), primary_key=True),
        _workspace_column(),
        sa.Column(
            "evidence_run_id",
            sa.String(length=64),
            sa.ForeignKey(
                "candidate_evidence_build_runs.evidence_run_id", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("episode_type", sa.String(length=30), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("organization", sa.String(length=300), nullable=True),
        sa.Column("role", sa.String(length=300), nullable=True),
        sa.Column("ownership", sa.String(length=30), nullable=False),
        sa.Column("evidence_segment_ids", postgresql.JSONB(), nullable=False),
        sa.Column("episode_data", postgresql.JSONB(), nullable=False),
        _created_column(),
        sa.CheckConstraint(
            "episode_type IN ('work', 'internship', 'project', 'research', "
            "'competition', 'open_source', 'freelance', 'academic_course')",
            name="ck_candidate_experience_episodes_type",
        ),
        sa.CheckConstraint(
            "ownership IN ('unknown', 'observer', 'contributor', "
            "'independent_contributor', 'module_owner', 'system_owner', "
            "'technical_lead')",
            name="ck_candidate_experience_episodes_ownership",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(evidence_segment_ids) = 'array' AND "
            "jsonb_array_length(evidence_segment_ids) > 0",
            name="ck_candidate_experience_episodes_evidence",
        ),
    )
    _workspace_index("candidate_experience_episodes")
    op.create_index(
        "ix_candidate_experience_episodes_run_type",
        "candidate_experience_episodes",
        ["evidence_run_id", "episode_type"],
    )

    op.create_table(
        "candidate_capability_claims",
        sa.Column("claim_id", sa.String(length=64), primary_key=True),
        _workspace_column(),
        sa.Column(
            "evidence_run_id",
            sa.String(length=64),
            sa.ForeignKey(
                "candidate_evidence_build_runs.evidence_run_id", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column(
            "episode_id",
            sa.String(length=64),
            sa.ForeignKey(
                "candidate_experience_episodes.episode_id", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("capability", sa.String(length=300), nullable=False),
        sa.Column("ownership", sa.String(length=30), nullable=False),
        sa.Column("depth", sa.Integer(), nullable=False),
        sa.Column("inference_state", sa.String(length=30), nullable=False),
        sa.Column("evidence_segment_ids", postgresql.JSONB(), nullable=False),
        sa.Column("claim_data", postgresql.JSONB(), nullable=False),
        _created_column(),
        sa.CheckConstraint(
            "depth >= 0 AND depth <= 5", name="ck_candidate_claims_depth"
        ),
        sa.CheckConstraint(
            "inference_state IN ('strongly_supported', 'supported', "
            "'plausible', 'unknown')",
            name="ck_candidate_claims_inference_state",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(evidence_segment_ids) = 'array' AND "
            "jsonb_array_length(evidence_segment_ids) > 0",
            name="ck_candidate_claims_evidence",
        ),
    )
    _workspace_index("candidate_capability_claims")
    op.create_index(
        "ix_candidate_claims_run_depth",
        "candidate_capability_claims",
        ["evidence_run_id", "depth"],
    )
    op.create_index(
        "ix_candidate_claims_episode", "candidate_capability_claims", ["episode_id"]
    )

    op.create_table(
        "job_success_profile_build_runs",
        sa.Column("job_profile_run_id", sa.String(length=64), primary_key=True),
        _workspace_column(),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("job_version_id", sa.String(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("builder_version", sa.String(length=80), nullable=False),
        sa.Column("profile", postgresql.JSONB(none_as_null=True), nullable=True),
        _created_column(),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["workspace_id", "job_id", "job_version_id"],
            [
                "job_versions.workspace_id",
                "job_versions.job_id",
                "job_versions.job_version_id",
            ],
            name="fk_job_success_profile_workspace_job_version",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "job_version_id",
            "builder_version",
            name="uq_job_success_profile_version_builder",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed')",
            name="ck_job_success_profile_build_runs_status",
        ),
        sa.CheckConstraint(
            "status <> 'succeeded' OR profile IS NOT NULL",
            name="ck_job_success_profile_build_runs_succeeded_profile",
        ),
    )
    _workspace_index("job_success_profile_build_runs")
    op.create_index(
        "ix_job_success_profile_build_runs_job",
        "job_success_profile_build_runs",
        ["workspace_id", "job_id"],
    )

    op.create_table(
        "job_match_requirements",
        sa.Column("requirement_id", sa.String(length=64), primary_key=True),
        _workspace_column(),
        sa.Column(
            "job_profile_run_id",
            sa.String(length=64),
            sa.ForeignKey(
                "job_success_profile_build_runs.job_profile_run_id", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("category", sa.String(length=30), nullable=False),
        sa.Column("necessity", sa.String(length=30), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column(
            "canonical_skill_id",
            sa.String(),
            sa.ForeignKey("skills.skill_id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("requirement_data", postgresql.JSONB(), nullable=False),
        _created_column(),
        sa.CheckConstraint(
            "category IN ('mission', 'responsibility', 'scenario', 'capability', "
            "'skill', 'eligibility')",
            name="ck_job_match_requirements_category",
        ),
        sa.CheckConstraint(
            "necessity IN ('hard_gate', 'core', 'required', 'preferred', "
            "'informational')",
            name="ck_job_match_requirements_necessity",
        ),
        sa.CheckConstraint(
            "priority >= 1 AND priority <= 5", name="ck_job_match_requirements_priority"
        ),
    )
    _workspace_index("job_match_requirements")
    op.create_index(
        "ix_job_match_requirements_profile_priority",
        "job_match_requirements",
        ["job_profile_run_id", "necessity", "priority"],
    )

    op.add_column(
        "match_results",
        sa.Column("interview_recommendation", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "match_results",
        sa.Column("eligibility_status", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "match_results",
        sa.Column(
            "evidence_report", postgresql.JSONB(none_as_null=True), nullable=True
        ),
    )
    op.add_column(
        "match_results",
        sa.Column("candidate_evidence_run_id", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "match_results",
        sa.Column("job_profile_run_id", sa.String(length=64), nullable=True),
    )

    op.create_table(
        "match_requirement_assessments",
        sa.Column("assessment_id", sa.String(length=64), primary_key=True),
        _workspace_column(),
        sa.Column(
            "match_id",
            sa.String(length=64),
            sa.ForeignKey("match_results.match_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "requirement_id",
            sa.String(length=64),
            sa.ForeignKey("job_match_requirements.requirement_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "evidence_run_id",
            sa.String(length=64),
            sa.ForeignKey(
                "candidate_evidence_build_runs.evidence_run_id", ondelete="SET NULL"
            ),
            nullable=True,
        ),
        sa.Column("verdict", sa.String(length=30), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("assessment_data", postgresql.JSONB(), nullable=False),
        _created_column(),
        sa.UniqueConstraint(
            "match_id",
            "requirement_id",
            name="uq_match_requirement_assessments_match_requirement",
        ),
        sa.CheckConstraint(
            "verdict IN ('direct', 'equivalent', 'transferable', 'potential', "
            "'mention_only', 'no_evidence', 'contradicted')",
            name="ck_match_requirement_assessments_verdict",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_match_requirement_assessments_confidence",
        ),
    )
    _workspace_index("match_requirement_assessments")
    op.create_index(
        "ix_match_requirement_assessments_match",
        "match_requirement_assessments",
        ["match_id", "verdict"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_match_requirement_assessments_match",
        table_name="match_requirement_assessments",
    )
    op.drop_index(
        "ix_match_requirement_assessments_workspace_id",
        table_name="match_requirement_assessments",
    )
    op.drop_table("match_requirement_assessments")

    for column in (
        "job_profile_run_id",
        "candidate_evidence_run_id",
        "evidence_report",
        "eligibility_status",
        "interview_recommendation",
    ):
        op.drop_column("match_results", column)

    op.drop_index(
        "ix_job_match_requirements_profile_priority",
        table_name="job_match_requirements",
    )
    op.drop_index(
        "ix_job_match_requirements_workspace_id", table_name="job_match_requirements"
    )
    op.drop_table("job_match_requirements")

    op.drop_index(
        "ix_job_success_profile_build_runs_job",
        table_name="job_success_profile_build_runs",
    )
    op.drop_index(
        "ix_job_success_profile_build_runs_workspace_id",
        table_name="job_success_profile_build_runs",
    )
    op.drop_table("job_success_profile_build_runs")

    op.drop_index(
        "ix_candidate_claims_episode", table_name="candidate_capability_claims"
    )
    op.drop_index(
        "ix_candidate_claims_run_depth", table_name="candidate_capability_claims"
    )
    op.drop_index(
        "ix_candidate_capability_claims_workspace_id",
        table_name="candidate_capability_claims",
    )
    op.drop_table("candidate_capability_claims")

    op.drop_index(
        "ix_candidate_experience_episodes_run_type",
        table_name="candidate_experience_episodes",
    )
    op.drop_index(
        "ix_candidate_experience_episodes_workspace_id",
        table_name="candidate_experience_episodes",
    )
    op.drop_table("candidate_experience_episodes")

    op.drop_index(
        "ix_candidate_evidence_build_runs_resume",
        table_name="candidate_evidence_build_runs",
    )
    op.drop_index(
        "ix_candidate_evidence_build_runs_workspace_id",
        table_name="candidate_evidence_build_runs",
    )
    op.drop_table("candidate_evidence_build_runs")

    op.drop_index(
        "ix_resume_run_skills_canonical_skill", table_name="resume_run_skills"
    )
    op.drop_constraint(
        "fk_resume_run_skills_canonical_skill_id",
        "resume_run_skills",
        type_="foreignkey",
    )
    op.drop_column("resume_run_skills", "canonical_skill_id")
