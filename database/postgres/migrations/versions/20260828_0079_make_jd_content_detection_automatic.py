"""make JD content detection automatic only

Revision ID: 20260828_0079
Revises: 20260828_0078
Create Date: 2026-08-28

JD content relations are plagiarism-detection evidence, not an approval queue.
The migration narrows persisted decisions to rule-generated outcomes and removes
unused reviewer metadata.  It refuses to discard any pre-existing manual data.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260828_0079"
down_revision: str | Sequence[str] | None = "20260828_0078"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_RELATION_TABLE = "job_content_relations"
_QUALITY_TABLE = "job_quality_evaluations"

_LEGACY_STATUS_SCORE_SHAPE = (
    "((score_status = 'scored' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND temporal_score IS NOT NULL "
    "AND content_independence_score IS NOT NULL "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NOT NULL) OR "
    "(score_status = 'partial' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND (temporal_score IS NULL OR content_independence_score IS NULL) "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NULL) OR "
    "(score_status = 'not_assessed' "
    "AND (data_record_score IS NULL OR content_quality_score IS NULL "
    "OR extraction_evidence_score IS NULL) "
    "AND jd_overall_score IS NULL) OR "
    "(score_status = 'expired' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND temporal_score IS NOT NULL "
    "AND content_independence_score IS NOT NULL "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NULL))"
)

_CURRENT_STATUS_SCORE_SHAPE = (
    "((score_status = 'scored' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND temporal_score IS NOT NULL "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NOT NULL) OR "
    "(score_status = 'partial' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND temporal_score IS NULL "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NULL) OR "
    "(score_status = 'not_assessed' "
    "AND (data_record_score IS NULL OR content_quality_score IS NULL "
    "OR extraction_evidence_score IS NULL) "
    "AND jd_overall_score IS NULL) OR "
    "(score_status = 'expired' AND data_record_score IS NOT NULL "
    "AND content_quality_score IS NOT NULL "
    "AND extraction_evidence_score IS NOT NULL "
    "AND temporal_score IS NOT NULL "
    "AND jd_snapshot_quality_score IS NOT NULL "
    "AND jd_overall_score IS NULL))"
)

_POLICY_AWARE_STATUS_SCORES_CHECK = (
    "score_scope != 'as_of_comprehensive' OR "
    "(score_policy_version IS NOT NULL AND score_as_of IS NOT NULL AND "
    "((score_policy_version = 'jd-overall-policy-v2' AND "
    + _LEGACY_STATUS_SCORE_SHAPE
    + ") OR (score_policy_version = 'jd-overall-policy-v3' AND "
    + _CURRENT_STATUS_SCORE_SHAPE
    + ")))"
)

_LEGACY_STATUS_SCORES_CHECK = (
    "score_scope != 'as_of_comprehensive' OR "
    "(score_policy_version IS NOT NULL AND score_as_of IS NOT NULL AND "
    + _LEGACY_STATUS_SCORE_SHAPE
    + ")"
)


def upgrade() -> None:
    bind = op.get_bind()
    unsupported_count = bind.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM job_content_relations
            WHERE review_status NOT IN ('candidate', 'auto_supported')
               OR decision_source <> 'rule'
               OR reviewer_id IS NOT NULL
               OR reviewed_at IS NOT NULL
               OR review_reason IS NOT NULL
            """
        )
    )
    if unsupported_count:
        raise RuntimeError(
            "job_content_relations 已存在人工决策数据，拒绝自动删除"
        )

    op.drop_constraint(
        "ck_job_content_relations_review_status",
        _RELATION_TABLE,
        type_="check",
    )
    op.drop_constraint(
        "ck_job_content_relations_decision_source",
        _RELATION_TABLE,
        type_="check",
    )
    op.create_check_constraint(
        "ck_job_content_relations_review_status",
        _RELATION_TABLE,
        "review_status IN ('candidate', 'auto_supported')",
    )
    op.create_check_constraint(
        "ck_job_content_relations_decision_source",
        _RELATION_TABLE,
        "decision_source = 'rule'",
    )
    op.drop_column(_RELATION_TABLE, "review_reason")
    op.drop_column(_RELATION_TABLE, "reviewed_at")
    op.drop_column(_RELATION_TABLE, "reviewer_id")

    op.drop_constraint(
        "ck_job_quality_evaluations_status_scores",
        _QUALITY_TABLE,
        type_="check",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_status_scores",
        _QUALITY_TABLE,
        _POLICY_AWARE_STATUS_SCORES_CHECK,
    )


def downgrade() -> None:
    bind = op.get_bind()
    incompatible_count = bind.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM job_quality_evaluations
            WHERE score_scope = 'as_of_comprehensive'
              AND score_policy_version = 'jd-overall-policy-v3'
              AND NOT (
                (score_status = 'scored'
                 AND data_record_score IS NOT NULL
                 AND content_quality_score IS NOT NULL
                 AND extraction_evidence_score IS NOT NULL
                 AND temporal_score IS NOT NULL
                 AND content_independence_score IS NOT NULL
                 AND jd_snapshot_quality_score IS NOT NULL
                 AND jd_overall_score IS NOT NULL)
                OR (score_status = 'partial'
                    AND data_record_score IS NOT NULL
                    AND content_quality_score IS NOT NULL
                    AND extraction_evidence_score IS NOT NULL
                    AND (temporal_score IS NULL
                         OR content_independence_score IS NULL)
                    AND jd_snapshot_quality_score IS NOT NULL
                    AND jd_overall_score IS NULL)
                OR (score_status = 'not_assessed'
                    AND (data_record_score IS NULL
                         OR content_quality_score IS NULL
                         OR extraction_evidence_score IS NULL)
                    AND jd_overall_score IS NULL)
                OR (score_status = 'expired'
                    AND data_record_score IS NOT NULL
                    AND content_quality_score IS NOT NULL
                    AND extraction_evidence_score IS NOT NULL
                    AND temporal_score IS NOT NULL
                    AND content_independence_score IS NOT NULL
                    AND jd_snapshot_quality_score IS NOT NULL
                    AND jd_overall_score IS NULL)
              )
            """
        )
    )
    if incompatible_count:
        raise RuntimeError(
            "job_quality_evaluations 已存在无法按旧策略表达的 v3 数据，拒绝降级"
        )

    op.drop_constraint(
        "ck_job_quality_evaluations_status_scores",
        _QUALITY_TABLE,
        type_="check",
    )
    op.create_check_constraint(
        "ck_job_quality_evaluations_status_scores",
        _QUALITY_TABLE,
        _LEGACY_STATUS_SCORES_CHECK,
    )

    op.add_column(
        _RELATION_TABLE,
        sa.Column("reviewer_id", sa.String(), nullable=True),
    )
    op.add_column(
        _RELATION_TABLE,
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        _RELATION_TABLE,
        sa.Column("review_reason", sa.Text(), nullable=True),
    )
    op.create_foreign_key(
        "job_content_relations_reviewer_id_fkey",
        _RELATION_TABLE,
        "users",
        ["reviewer_id"],
        ["user_id"],
        ondelete="SET NULL",
    )

    op.drop_constraint(
        "ck_job_content_relations_decision_source",
        _RELATION_TABLE,
        type_="check",
    )
    op.drop_constraint(
        "ck_job_content_relations_review_status",
        _RELATION_TABLE,
        type_="check",
    )
    op.create_check_constraint(
        "ck_job_content_relations_decision_source",
        _RELATION_TABLE,
        "decision_source IN ('rule', 'llm_candidate', 'human')",
    )
    op.create_check_constraint(
        "ck_job_content_relations_review_status",
        _RELATION_TABLE,
        "review_status IN ('candidate', 'auto_supported', 'human_supported', "
        "'disputed', 'rejected')",
    )
