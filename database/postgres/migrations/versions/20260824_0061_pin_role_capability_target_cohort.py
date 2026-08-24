"""pin role capability supplementation to one extraction cohort

Revision ID: 20260824_0061
Revises: 20260824_0060
Create Date: 2026-08-24
"""

from __future__ import annotations

from importlib import util
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260824_0061"
down_revision = "20260824_0060"
branch_labels = None
depends_on = None


def _ensure_reconciled_predecessors() -> None:
    path = Path(__file__).with_name(
        "20260824_0060_add_role_capability_web_supplement.py"
    )
    spec = util.spec_from_file_location(f"_artifex_reconcile_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载迁移脚本: {path}")
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    revision_upgrade = getattr(module, "upgrade", None)
    if not callable(revision_upgrade):
        raise RuntimeError(f"迁移脚本缺少 upgrade(): {path}")
    revision_upgrade()


def upgrade() -> None:
    # A deployed source-discovery migration also used revision 0060 before the
    # branch merge. Alembic therefore skips the new 0059/0060 files on those
    # databases. The idempotent predecessor upgrade repairs that collision.
    _ensure_reconciled_predecessors()

    op.add_column(
        "role_capability_supplement_runs",
        sa.Column(
            "target_cohort",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )
    # Existing 0060 rows are retained. Their selected model/prompt/schema remain
    # stable, while the normalizer is advanced so a replay cannot silently reuse
    # the old cohort. Runs created after this migration always provide all fields.
    op.execute(
        """
        UPDATE role_capability_supplement_runs AS supplement
        SET target_cohort = CASE
            WHEN jsonb_typeof(run.analysis_diagnostics -> 'selected_cohort') = 'object'
            THEN (run.analysis_diagnostics -> 'selected_cohort') ||
                 '{"normalizer_version":"extraction-normalizer/1.2"}'::jsonb
            ELSE '{
                "model_name":"legacy-unpinned",
                "prompt_version":"1.3.2",
                "schema_version":"1.3.0",
                "normalizer_version":"extraction-normalizer/1.2"
            }'::jsonb
        END
        FROM job_evolution_runs AS run
        WHERE run.evolution_id = supplement.source_evolution_id
        """
    )
    op.alter_column(
        "role_capability_supplement_runs",
        "target_cohort",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
    )
    op.create_check_constraint(
        "ck_role_capability_supplement_runs_target_cohort",
        "role_capability_supplement_runs",
        "jsonb_typeof(target_cohort) = 'object' "
        "AND target_cohort ? 'model_name' "
        "AND target_cohort ? 'prompt_version' "
        "AND target_cohort ? 'schema_version' "
        "AND target_cohort ? 'normalizer_version'",
    )

    op.add_column(
        "role_capability_web_retrievals",
        sa.Column(
            "origin",
            sa.String(length=20),
            server_default="websearch",
            nullable=False,
        ),
    )
    op.add_column(
        "role_capability_web_retrievals",
        sa.Column(
            "extraction_cohort",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.create_check_constraint(
        "ck_role_capability_web_retrievals_origin",
        "role_capability_web_retrievals",
        "origin IN ('websearch', 'corpus_replay')",
    )
    op.create_check_constraint(
        "ck_role_capability_web_retrievals_extraction_cohort",
        "role_capability_web_retrievals",
        "extraction_cohort IS NULL OR ("
        "jsonb_typeof(extraction_cohort) = 'object' "
        "AND extraction_cohort ? 'model_name' "
        "AND extraction_cohort ? 'prompt_version' "
        "AND extraction_cohort ? 'schema_version' "
        "AND extraction_cohort ? 'normalizer_version')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_role_capability_web_retrievals_extraction_cohort",
        "role_capability_web_retrievals",
        type_="check",
    )
    op.drop_constraint(
        "ck_role_capability_web_retrievals_origin",
        "role_capability_web_retrievals",
        type_="check",
    )
    op.drop_column("role_capability_web_retrievals", "extraction_cohort")
    op.drop_column("role_capability_web_retrievals", "origin")
    op.drop_constraint(
        "ck_role_capability_supplement_runs_target_cohort",
        "role_capability_supplement_runs",
        type_="check",
    )
    op.drop_column("role_capability_supplement_runs", "target_cohort")
