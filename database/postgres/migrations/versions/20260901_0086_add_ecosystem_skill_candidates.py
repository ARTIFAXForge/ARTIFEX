"""add evidence-gated ecosystem skill candidates and JobVersion lineage

Revision ID: 20260901_0086
Revises: 20260901_0085
Create Date: 2026-09-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "20260901_0086"
down_revision: str | Sequence[str] | None = "20260901_0085"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_SKILL_CATEGORIES = (
    "software_development",
    "data_ai",
    "digital_tools",
    "infrastructure_network",
    "cybersecurity_privacy",
    "hardware_automation",
    "science_engineering",
    "quantitative_methods",
    "business_finance",
    "sales_marketing",
    "operations_supply_chain",
    "service_customer",
    "law_policy_compliance",
    "quality_safety",
    "domain_knowledge",
    "design_creative",
    "education_training",
    "language_communication",
    "interpersonal",
    "management_leadership",
    "physical_practical",
)
_LIFECYCLE_STATES = (
    "discovered",
    "emerging",
    "rising",
    "established",
    "stable",
    "declining",
    "dormant",
    "obsolete",
)


def _quoted(values: tuple[str, ...]) -> str:
    return ", ".join(repr(value) for value in values)


def upgrade() -> None:
    op.create_table(
        "ecosystem_skill_candidates",
        sa.Column("candidate_id", sa.String(length=100), nullable=False),
        sa.Column("capability_id", sa.String(length=150), nullable=False),
        sa.Column("normalized_name", sa.String(length=300), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column(
            "description",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column("lifecycle_state", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=7, scale=6), nullable=False),
        sa.Column(
            "independent_event_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "source_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "source_role_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "entity_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "practice_source_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "evidence_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "aliases",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "verification_reasons",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('observed', 'verified', 'rejected', 'merged')",
            name="ck_ecosystem_skill_candidates_status",
        ),
        sa.CheckConstraint(
            f"lifecycle_state IN ({_quoted(_LIFECYCLE_STATES)})",
            name="ck_ecosystem_skill_candidates_lifecycle",
        ),
        sa.CheckConstraint(
            f"category IN ({_quoted(_SKILL_CATEGORIES)})",
            name="ck_ecosystem_skill_candidates_category",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="ck_ecosystem_skill_candidates_confidence",
        ),
        sa.CheckConstraint(
            "independent_event_count >= 0 AND source_count >= 0 "
            "AND source_role_count >= 0 "
            "AND entity_count >= 0 AND practice_source_count >= 0 "
            "AND evidence_count >= 0",
            name="ck_ecosystem_skill_candidates_metrics",
        ),
        sa.PrimaryKeyConstraint("candidate_id"),
        sa.UniqueConstraint(
            "capability_id",
            name="uq_ecosystem_skill_candidates_capability",
        ),
        sa.UniqueConstraint(
            "normalized_name",
            name="uq_ecosystem_skill_candidates_normalized_name",
        ),
    )
    op.create_index(
        "ix_ecosystem_skill_candidates_status_confidence",
        "ecosystem_skill_candidates",
        ["status", "confidence"],
    )
    op.create_index(
        "ix_ecosystem_skill_candidates_capability_status",
        "ecosystem_skill_candidates",
        ["capability_id", "status"],
    )

    op.create_table(
        "ecosystem_skill_candidate_evidence",
        sa.Column("candidate_id", sa.String(length=100), nullable=False),
        sa.Column("evidence_id", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["ecosystem_skill_candidates.candidate_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["ecosystem_trend_evidence.evidence_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("candidate_id", "evidence_id"),
    )
    op.create_index(
        "ix_ecosystem_skill_candidate_evidence_evidence",
        "ecosystem_skill_candidate_evidence",
        ["evidence_id"],
    )

    op.create_table(
        "ecosystem_skill_candidate_topics",
        sa.Column("candidate_id", sa.String(length=100), nullable=False),
        sa.Column("topic_id", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["ecosystem_skill_candidates.candidate_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"],
            ["ecosystem_trend_topics.topic_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("candidate_id", "topic_id"),
    )
    op.create_index(
        "ix_ecosystem_skill_candidate_topics_topic",
        "ecosystem_skill_candidate_topics",
        ["topic_id"],
    )

    op.create_table(
        "job_version_skill_ecosystem_evidence",
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("job_version_skill_id", sa.String(), nullable=False),
        sa.Column("evidence_id", sa.String(length=64), nullable=False),
        sa.Column("candidate_id", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["job_version_skill_id"],
            ["job_version_skills.job_version_skill_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id", "evidence_id"],
            [
                "ecosystem_skill_candidate_evidence.candidate_id",
                "ecosystem_skill_candidate_evidence.evidence_id",
            ],
            name="fk_job_version_skill_ecosystem_evidence_candidate_binding",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("job_version_skill_id", "evidence_id"),
    )
    op.create_index(
        "ix_job_version_skill_ecosystem_evidence_evidence",
        "job_version_skill_ecosystem_evidence",
        ["evidence_id"],
    )
    op.create_index(
        "ix_job_version_skill_ecosystem_evidence_candidate",
        "job_version_skill_ecosystem_evidence",
        ["candidate_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_job_version_skill_ecosystem_evidence_candidate",
        table_name="job_version_skill_ecosystem_evidence",
    )
    op.drop_index(
        "ix_job_version_skill_ecosystem_evidence_evidence",
        table_name="job_version_skill_ecosystem_evidence",
    )
    op.drop_table("job_version_skill_ecosystem_evidence")
    op.drop_index(
        "ix_ecosystem_skill_candidate_topics_topic",
        table_name="ecosystem_skill_candidate_topics",
    )
    op.drop_table("ecosystem_skill_candidate_topics")
    op.drop_index(
        "ix_ecosystem_skill_candidate_evidence_evidence",
        table_name="ecosystem_skill_candidate_evidence",
    )
    op.drop_table("ecosystem_skill_candidate_evidence")
    op.drop_index(
        "ix_ecosystem_skill_candidates_capability_status",
        table_name="ecosystem_skill_candidates",
    )
    op.drop_index(
        "ix_ecosystem_skill_candidates_status_confidence",
        table_name="ecosystem_skill_candidates",
    )
    op.drop_table("ecosystem_skill_candidates")
