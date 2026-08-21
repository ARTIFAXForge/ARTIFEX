"""create dynamic knowledge ingestion jobs with worker leases"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260819_0047"
down_revision: str | Sequence[str] | None = "20260819_0046"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dynamic_knowledge_ingestion_jobs",
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("workspaces.workspace_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("job_id", sa.String(120), primary_key=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("metrics", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("error_message", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("document_id", sa.String(120), sa.ForeignKey("dynamic_knowledge_documents.document_id", ondelete="RESTRICT")),
        sa.Column("version_id", sa.String(120), sa.ForeignKey("dynamic_knowledge_versions.version_id", ondelete="RESTRICT")),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked_by", sa.String(200)),
        sa.Column("locked_until", sa.DateTime(timezone=True)),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("workspace_id", "version_id", name="uq_dynamic_knowledge_ingestion_jobs_version"),
        sa.CheckConstraint("status IN ('pending', 'running', 'succeeded', 'failed')", name="ck_dynamic_knowledge_ingestion_jobs_status"),
    )
    op.create_index(
        "ix_dynamic_knowledge_ingestion_jobs_claim",
        "dynamic_knowledge_ingestion_jobs",
        ["status", "next_attempt_at", "locked_until"],
    )


def downgrade() -> None:
    op.drop_index("ix_dynamic_knowledge_ingestion_jobs_claim", table_name="dynamic_knowledge_ingestion_jobs")
    op.drop_table("dynamic_knowledge_ingestion_jobs")
