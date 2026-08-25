"""merge ecosystem trend and evidence-grounded matching migrations

Revision ID: 20260825_0069
Revises: 20260825_0067, 20260825_0068
Create Date: 2026-08-25
"""

from __future__ import annotations

from collections.abc import Sequence


revision: str = "20260825_0069"
down_revision: str | Sequence[str] | None = (
    "20260825_0067",
    "20260825_0068",
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
