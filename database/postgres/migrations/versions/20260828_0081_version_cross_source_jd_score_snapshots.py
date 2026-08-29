"""version JD score snapshots for the cross-source reuse boundary

Revision ID: 20260828_0081
Revises: 20260828_0080
Create Date: 2026-08-28

Policy v4 keeps the v3 aggregate formula but changes the content-independence
population: same-source duplicates, reposts, and revisions are excluded. A new
policy identity is required so immutable v3 evaluations are not mistaken for
current cross-source-only results.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260828_0081"
down_revision: str | Sequence[str] | None = "20260828_0080"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_QUALITY_TABLE = "job_quality_evaluations"
_CHECK_NAME = "ck_job_quality_evaluations_status_scores"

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


def _policy_check(*, include_v4: bool) -> str:
    current_versions = (
        "(score_policy_version = 'jd-overall-policy-v3' OR "
        "score_policy_version = 'jd-overall-policy-v4')"
        if include_v4
        else "score_policy_version = 'jd-overall-policy-v3'"
    )
    return (
        "score_scope != 'as_of_comprehensive' OR "
        "(score_policy_version IS NOT NULL AND score_as_of IS NOT NULL AND "
        "((score_policy_version = 'jd-overall-policy-v2' AND "
        + _LEGACY_STATUS_SCORE_SHAPE
        + ") OR ("
        + current_versions
        + " AND "
        + _CURRENT_STATUS_SCORE_SHAPE
        + ")))"
    )


def upgrade() -> None:
    op.drop_constraint(_CHECK_NAME, _QUALITY_TABLE, type_="check")
    op.create_check_constraint(
        _CHECK_NAME,
        _QUALITY_TABLE,
        _policy_check(include_v4=True),
    )


def downgrade() -> None:
    bind = op.get_bind()
    v4_count = bind.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM job_quality_evaluations
            WHERE score_scope = 'as_of_comprehensive'
              AND score_policy_version = 'jd-overall-policy-v4'
            """
        )
    )
    if v4_count:
        raise RuntimeError(
            "job_quality_evaluations 已存在 v4 不可变评分，拒绝降级"
        )

    op.drop_constraint(_CHECK_NAME, _QUALITY_TABLE, type_="check")
    op.create_check_constraint(
        _CHECK_NAME,
        _QUALITY_TABLE,
        _policy_check(include_v4=False),
    )
