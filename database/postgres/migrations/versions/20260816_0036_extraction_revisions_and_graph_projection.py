"""make extraction revisions effective and add desired-state graph projection

Revision ID: 20260816_0036
Revises: 20260816_0035
Create Date: 2026-08-16
"""

from collections.abc import Sequence
import hashlib
import json

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision: str = "20260816_0036"
down_revision: str | Sequence[str] | None = "20260816_0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ExtractionRun keeps its operational state; approval statuses remain
    # available for the shared concept/skill review workflow only.
    op.add_column(
        "extraction_runs",
        sa.Column("base_revision_id", sa.String(), nullable=True),
    )
    op.add_column(
        "extraction_runs",
        sa.Column("source_revision_id", sa.String(), nullable=True),
    )
    op.add_column(
        "extraction_runs",
        sa.Column("source_content_digest", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "extraction_runs",
        sa.Column("normalizer_version", sa.String(length=50), nullable=True),
    )
    op.drop_constraint(
        "ck_extraction_runs_status",
        "extraction_runs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_extraction_runs_status",
        "extraction_runs",
        "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
    )

    op.create_table(
        "extraction_revisions",
        sa.Column("revision_id", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column(
            "resource_type",
            sa.String(length=30),
            server_default="job",
            nullable=False,
        ),
        sa.Column("resource_id", sa.String(), nullable=False),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("parent_revision_id", sa.String(), nullable=True),
        sa.Column("restored_from_revision_id", sa.String(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("run_id", sa.String(), nullable=True),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("change_reason", sa.Text(), nullable=True),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("payload_digest", sa.String(length=64), nullable=False),
        sa.Column("schema_version", sa.String(length=50), nullable=False),
        sa.Column("normalizer_version", sa.String(length=50), nullable=False),
        sa.Column("diff_version", sa.String(length=50), nullable=False),
        sa.Column("source_revision_id", sa.String(), nullable=True),
        sa.Column("source_content_digest", sa.String(length=64), nullable=True),
        sa.Column(
            "diff_from_parent",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("diff_summary", sa.Text(), server_default="", nullable=False),
        sa.CheckConstraint(
            "resource_type = 'job'",
            name="ck_extraction_revisions_resource_type",
        ),
        sa.CheckConstraint(
            "revision_no > 0",
            name="ck_extraction_revisions_revision_no",
        ),
        sa.CheckConstraint(
            "source IN ('ai', 'human', 'import', 'restore')",
            name="ck_extraction_revisions_source",
        ),
        sa.CheckConstraint(
            "char_length(payload_digest) = 64",
            name="ck_extraction_revisions_payload_digest",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.job_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["extraction_runs.extraction_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("revision_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "resource_type",
            "resource_id",
            "revision_no",
            name="uq_extraction_revisions_workspace_job_revision",
        ),
    )
    op.create_index(
        "ix_extraction_revisions_workspace_job_created",
        "extraction_revisions",
        ["workspace_id", "resource_type", "resource_id", "created_at"],
    )
    op.create_index(
        "ix_extraction_revisions_workspace_job_digest",
        "extraction_revisions",
        ["workspace_id", "resource_type", "resource_id", "payload_digest"],
    )

    op.create_table(
        "extraction_revision_idempotency",
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column("revision_id", sa.String(), nullable=True),
        sa.Column("changed", sa.Boolean(), nullable=False),
        sa.Column(
            "response",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.job_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("request_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "job_id",
            "idempotency_key",
            name="uq_extraction_revision_idempotency_workspace_job_key",
        ),
    )
    op.create_index(
        "ix_extraction_revision_idempotency_revision",
        "extraction_revision_idempotency",
        ["revision_id"],
    )

    op.create_table(
        "graph_projection_states",
        sa.Column("state_id", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column(
            "resource_type",
            sa.String(length=30),
            server_default="job",
            nullable=False,
        ),
        sa.Column("resource_id", sa.String(), nullable=False),
        sa.Column(
            "desired_revision_no",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "synced_revision_no",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("desired_revision_id", sa.String(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "retry_count",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=4000), nullable=True),
        sa.Column("locked_by", sa.String(length=200), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "resource_type = 'job'",
            name="ck_graph_projection_states_resource_type",
        ),
        sa.CheckConstraint(
            "desired_revision_no >= 0 AND synced_revision_no >= 0",
            name="ck_graph_projection_states_revision_numbers",
        ),
        sa.CheckConstraint(
            "retry_count >= 0 AND attempt_count >= 0",
            name="ck_graph_projection_states_counters",
        ),
        sa.CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name="ck_graph_projection_states_lease_pair",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.workspace_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("state_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "resource_type",
            "resource_id",
            name="uq_graph_projection_states_resource",
        ),
    )
    op.create_index(
        "ix_graph_projection_states_due",
        "graph_projection_states",
        [
            "desired_revision_no",
            "synced_revision_no",
            "next_retry_at",
            "locked_until",
            "updated_at",
        ],
    )

    op.add_column(
        "jobs",
        sa.Column("current_extraction_revision_id", sa.String(), nullable=True),
    )
    op.add_column(
        "jobs",
        sa.Column("extraction_revision_no", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_jobs_current_extraction_revision",
        "jobs",
        "extraction_revisions",
        ["current_extraction_revision_id"],
        ["revision_id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_jobs_current_extraction_revision_id",
        "jobs",
        ["current_extraction_revision_id"],
    )

    # Baseline existing source-posting jobs as one complete import revision per
    # JD. The payload is reconstructed from the already-effective relational
    # projection; no old ReviewItem status is copied into the new contract.
    op.execute(
        sa.text(
            """
            UPDATE job_versions AS version
            SET review_status = 'published',
                published_at = COALESCE(version.published_at, now())
            FROM jobs AS job
            WHERE job.job_id = version.job_id
              AND job.identity_type = 'source_posting'
              AND version.version = job.current_version
              AND version.review_status <> 'rejected'
              AND job.status <> 'rejected'
              AND btrim(version.job_name) <> ''
              AND btrim(version.definition) <> ''
              AND NOT EXISTS (
                  SELECT 1
                  FROM job_version_skills AS relation
                  WHERE relation.job_version_id = version.job_version_id
                    AND NOT EXISTS (
                        SELECT 1
                        FROM job_skill_evidences AS link
                        WHERE link.job_version_skill_id = relation.job_version_skill_id
                    )
              )
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE jobs
            SET status = 'published',
                published_version = current_version
            WHERE identity_type = 'source_posting'
              AND status <> 'rejected'
              AND EXISTS (
                  SELECT 1
                  FROM job_versions AS current_version_row
                  WHERE current_version_row.job_id = jobs.job_id
                    AND current_version_row.version = jobs.current_version
                    AND current_version_row.review_status <> 'rejected'
                    AND btrim(current_version_row.job_name) <> ''
                    AND btrim(current_version_row.definition) <> ''
                    AND NOT EXISTS (
                        SELECT 1
                        FROM job_version_skills AS relation
                        WHERE relation.job_version_id = current_version_row.job_version_id
                          AND NOT EXISTS (
                              SELECT 1
                              FROM job_skill_evidences AS link
                              WHERE link.job_version_skill_id = relation.job_version_skill_id
                          )
                    )
              )
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO extraction_revisions (
                revision_id, workspace_id, job_id, resource_type, resource_id,
                revision_no, source, created_at, change_reason, payload,
                payload_digest, schema_version, normalizer_version, diff_version,
                diff_from_parent, diff_summary
            )
            SELECT
                'exrev_baseline_' || md5(job.workspace_id || ':' || job.job_id),
                job.workspace_id,
                job.job_id,
                'job',
                job.job_id,
                1,
                'import',
                now(),
                '历史关系投影基线',
                jsonb_build_object(
                    'title', version.job_name,
                    'field', job.field,
                    'level', job.level,
                    'definition', jsonb_build_object(
                        'text', version.definition,
                        'confidence', version.confidence,
                        'evidence_ids', '[]'::jsonb
                    ),
                    'responsibilities', COALESCE((
                        SELECT jsonb_agg(
                            jsonb_build_object(
                                'text', responsibility.content,
                                'confidence', responsibility.confidence,
                                'evidence_ids', '[]'::jsonb
                            ) ORDER BY responsibility.sort_order
                        )
                        FROM job_responsibilities AS responsibility
                        WHERE responsibility.job_version_id = version.job_version_id
                    ), '[]'::jsonb),
                    'application_scenarios', COALESCE((
                        SELECT jsonb_agg(
                            jsonb_build_object(
                                'text', scenario.content,
                                'confidence', 1,
                                'evidence_ids', '[]'::jsonb
                            ) ORDER BY scenario.sort_order
                        )
                        FROM job_scenarios AS scenario
                        WHERE scenario.job_version_id = version.job_version_id
                    ), '[]'::jsonb),
                    'skills', COALESCE((
                        SELECT jsonb_agg(
                            jsonb_build_object(
                                'skill_id', skill.skill_id,
                                'name', skill.name,
                                'required', relation.requirement_type = 'required',
                                'weight', relation.weight,
                                'confidence', relation.confidence,
                                'evidence_ids', COALESCE((
                                    SELECT jsonb_agg(link.evidence_id ORDER BY link.evidence_id)
                                    FROM job_skill_evidences AS link
                                    WHERE link.job_version_skill_id = relation.job_version_skill_id
                                ), '[]'::jsonb),
                                'category', skill.category
                            ) ORDER BY skill.skill_id
                        )
                        FROM job_version_skills AS relation
                        JOIN skills AS skill ON skill.skill_id = relation.skill_id
                        WHERE relation.job_version_id = version.job_version_id
                    ), '[]'::jsonb),
                    'overall_confidence', version.confidence,
                    'warnings', '[]'::jsonb
                ),
                md5(
                    job.workspace_id || chr(58) || job.job_id || chr(58) || 'baseline'
                )
                    || md5(
                        job.workspace_id || chr(58) || job.job_id || chr(58) || 'payload'
                    ),
                '1.3.0',
                'extraction-normalizer/1.0',
                'extraction-diff/1.0',
                jsonb_build_object(
                    'version', 'extraction-diff/1.0',
                    'changes', '[]'::jsonb,
                    'skills', jsonb_build_object(
                        'added', '[]'::jsonb,
                        'removed', '[]'::jsonb,
                        'updated', '[]'::jsonb
                    )
                ),
                '从既有 PostgreSQL 岗位关系生成抽取基线'
            FROM jobs AS job
            JOIN job_versions AS version
              ON version.job_id = job.job_id
             AND version.version = job.current_version
            WHERE job.identity_type = 'source_posting'
              AND job.status <> 'rejected'
              AND version.review_status <> 'rejected'
              AND btrim(version.job_name) <> ''
              AND btrim(version.definition) <> ''
              AND NOT EXISTS (
                  SELECT 1
                  FROM job_version_skills AS relation
                  WHERE relation.job_version_id = version.job_version_id
                    AND NOT EXISTS (
                        SELECT 1
                        FROM job_skill_evidences AS link
                        WHERE link.job_version_skill_id = relation.job_version_skill_id
                    )
              )
            ON CONFLICT (workspace_id, resource_type, resource_id, revision_no)
            DO NOTHING
            """
        )
    )
    # PostgreSQL core has md5() but not a portable SHA-256 text function.  The
    # online migration replaces the deterministic SQL fallback with the same
    # canonical JSON SHA-256 used by the application.  Keeping the fallback
    # makes --sql output self-contained for environments that apply it later.
    # In Alembic offline mode get_bind() returns a mock bind whose execute()
    # does not produce result rows. Only the online path can repair the
    # deterministic SQL fallback with the application's canonical SHA-256.
    if not context.is_offline_mode():
        connection = op.get_bind()
        baseline_rows = list(
            connection.execute(
                sa.text(
                    """
                    SELECT revision_id, payload
                    FROM extraction_revisions
                    WHERE source = 'import' AND change_reason = '历史关系投影基线'
                    """
                )
            ).mappings()
        )
        for row in baseline_rows:
            payload = row["payload"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            digest = hashlib.sha256(
                json.dumps(
                    payload,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    default=float,
                ).encode("utf-8")
            ).hexdigest()
            connection.execute(
                sa.text(
                    """
                    UPDATE extraction_revisions
                    SET payload_digest = :payload_digest
                    WHERE revision_id = :revision_id
                    """
                ),
                {
                    "payload_digest": digest,
                    "revision_id": row["revision_id"],
                },
            )

    op.execute(
        sa.text(
            """
            UPDATE jobs AS job
            SET current_extraction_revision_id = revision.revision_id,
                extraction_revision_no = revision.revision_no
            FROM extraction_revisions AS revision
            WHERE revision.job_id = job.job_id
              AND revision.revision_no = 1
              AND revision.resource_type = 'job'
              AND job.identity_type = 'source_posting'
              AND job.status <> 'rejected'
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO graph_projection_states (
                state_id, workspace_id, resource_type, resource_id,
                desired_revision_no, synced_revision_no, desired_revision_id,
                updated_at
            )
            SELECT
                'gproj_baseline_' || md5(revision.workspace_id || ':' || revision.job_id),
                revision.workspace_id,
                'job',
                revision.job_id,
                revision.revision_no,
                0,
                revision.revision_id,
                now()
            FROM extraction_revisions AS revision
            WHERE revision.source = 'import'
              AND revision.change_reason = '历史关系投影基线'
            ON CONFLICT (workspace_id, resource_type, resource_id)
            DO UPDATE SET
                desired_revision_no = EXCLUDED.desired_revision_no,
                desired_revision_id = EXCLUDED.desired_revision_id,
                updated_at = now()
            """
        )
    )
    op.execute(
        sa.text(
            """
            DO $$
            DECLARE
                migrated_resources bigint;
                baseline_revisions bigint;
                skipped_rejected bigint;
                skipped_invalid bigint;
                initialized_states bigint;
            BEGIN
                SELECT count(*) INTO migrated_resources
                FROM extraction_revisions
                WHERE source = 'import'
                  AND change_reason = '历史关系投影基线';
                baseline_revisions := migrated_resources;
                SELECT count(*) INTO skipped_rejected
                FROM jobs AS job
                LEFT JOIN job_versions AS version
                  ON version.job_id = job.job_id
                 AND version.version = job.current_version
                WHERE job.identity_type = 'source_posting'
                  AND (job.status = 'rejected' OR version.review_status = 'rejected');
                SELECT count(*) INTO skipped_invalid
                FROM jobs AS job
                JOIN job_versions AS version
                  ON version.job_id = job.job_id
                 AND version.version = job.current_version
                WHERE job.identity_type = 'source_posting'
                  AND job.status <> 'rejected'
                  AND version.review_status <> 'rejected'
                  AND NOT EXISTS (
                      SELECT 1
                      FROM extraction_revisions AS revision
                      WHERE revision.job_id = job.job_id
                        AND revision.revision_no = 1
                  );
                SELECT count(*) INTO initialized_states
                FROM graph_projection_states;
                RAISE NOTICE
                    'extraction baseline resources_migrated=%, baseline_revisions_created=%, records_skipped=%, skip_rejected=%, skip_invalid_or_incomplete=%, graph_projection_states_initialized=%',
                    migrated_resources,
                    baseline_revisions,
                    skipped_rejected + skipped_invalid,
                    skipped_rejected,
                    skipped_invalid,
                    initialized_states;
            END $$;
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_jobs_current_extraction_revision_id", table_name="jobs")
    op.drop_constraint(
        "fk_jobs_current_extraction_revision",
        "jobs",
        type_="foreignkey",
    )
    op.drop_column("jobs", "extraction_revision_no")
    op.drop_column("jobs", "current_extraction_revision_id")

    op.drop_index("ix_graph_projection_states_due", table_name="graph_projection_states")
    op.drop_table("graph_projection_states")
    op.drop_index(
        "ix_extraction_revision_idempotency_revision",
        table_name="extraction_revision_idempotency",
    )
    op.drop_table("extraction_revision_idempotency")
    op.drop_index(
        "ix_extraction_revisions_workspace_job_digest",
        table_name="extraction_revisions",
    )
    op.drop_index(
        "ix_extraction_revisions_workspace_job_created",
        table_name="extraction_revisions",
    )
    op.drop_table("extraction_revisions")

    op.drop_constraint(
        "ck_extraction_runs_status",
        "extraction_runs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_extraction_runs_status",
        "extraction_runs",
        "status IN ('running', 'succeeded', 'failed')",
    )
    op.drop_column("extraction_runs", "normalizer_version")
    op.drop_column("extraction_runs", "source_content_digest")
    op.drop_column("extraction_runs", "source_revision_id")
    op.drop_column("extraction_runs", "base_revision_id")
