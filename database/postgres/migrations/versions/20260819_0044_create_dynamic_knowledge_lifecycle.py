"""create isolated dynamic knowledge document lifecycle tables"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260819_0044"
down_revision: str | Sequence[str] | None = "20260819_0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _workspace() -> sa.Column:
    return sa.Column(
        "workspace_id",
        sa.String(),
        sa.ForeignKey("workspaces.workspace_id", ondelete="RESTRICT"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "dynamic_knowledge_documents",
        _workspace(),
        sa.Column("document_id", sa.String(120), primary_key=True),
        sa.Column("source_id", sa.String(100), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("content_location", sa.Text()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("workspace_id", "canonical_url", name="uq_dynamic_knowledge_documents_workspace_url"),
        sa.CheckConstraint(
            "status IN ('active', 'superseded', 'review', 'deleted', 'failed')",
            name="ck_dynamic_knowledge_documents_status",
        ),
    )
    op.create_index(
        "ix_dynamic_knowledge_documents_content_hash",
        "dynamic_knowledge_documents",
        ["workspace_id", "content_hash"],
    )

    op.create_table(
        "dynamic_knowledge_versions",
        _workspace(),
        sa.Column(
            "document_id",
            sa.String(120),
            sa.ForeignKey("dynamic_knowledge_documents.document_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version_id", sa.String(120), primary_key=True),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("quality_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("extraction_model", sa.String(200)),
        sa.Column("prompt_version", sa.String(100)),
        sa.Column("schema_version", sa.String(100), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("valid_to", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "workspace_id",
            "document_id",
            "version_no",
            name="uq_dynamic_knowledge_versions_document_version",
        ),
        sa.CheckConstraint(
            "quality_score >= 0 AND quality_score <= 1",
            name="ck_dynamic_knowledge_versions_quality_score",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'superseded', 'review', 'deleted', 'failed')",
            name="ck_dynamic_knowledge_versions_status",
        ),
    )
    op.create_index(
        "ix_dynamic_knowledge_versions_document_id",
        "dynamic_knowledge_versions",
        ["workspace_id", "document_id"],
    )

    op.create_table(
        "dynamic_knowledge_extraction_cache",
        _workspace(),
        sa.Column("cache_id", sa.String(120), primary_key=True),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("prompt_version", sa.String(100), nullable=False),
        sa.Column("schema_version", sa.String(100), nullable=False),
        sa.Column("extraction_payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "workspace_id",
            "content_hash",
            "model",
            "prompt_version",
            "schema_version",
            name="uq_dynamic_knowledge_extraction_cache_fingerprint",
        ),
    )


def downgrade() -> None:
    op.drop_table("dynamic_knowledge_extraction_cache")
    op.drop_index("ix_dynamic_knowledge_versions_document_id", table_name="dynamic_knowledge_versions")
    op.drop_table("dynamic_knowledge_versions")
    op.drop_index("ix_dynamic_knowledge_documents_content_hash", table_name="dynamic_knowledge_documents")
    op.drop_table("dynamic_knowledge_documents")
