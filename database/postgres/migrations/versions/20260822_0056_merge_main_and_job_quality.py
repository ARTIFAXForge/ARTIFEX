"""merge main and JD quality migration branches

Revision ID: 20260822_0056
Revises: 20260822_0052, 20260822_0055
Create Date: 2026-08-22

The JD v3 chain was deployed while main independently added the emerging-role
and job-evolution migrations after their shared 0051 ancestor. Keeping both
parents lets Alembic apply whichever sibling branch is missing before merging.
"""

from collections.abc import Sequence


revision: str = "20260822_0056"
down_revision: str | Sequence[str] | None = (
    "20260822_0052",
    "20260822_0055",
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
