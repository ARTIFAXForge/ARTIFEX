"""enforce one active version per dynamic document"""

from collections.abc import Sequence

from alembic import op


revision: str = "20260819_0045"
down_revision: str | Sequence[str] | None = "20260819_0044"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "uq_dynamic_knowledge_versions_one_active",
        "dynamic_knowledge_versions",
        ["workspace_id", "document_id"],
        unique=True,
        postgresql_where="status = 'active'",
    )


def downgrade() -> None:
    op.drop_index("uq_dynamic_knowledge_versions_one_active", table_name="dynamic_knowledge_versions")
