"""expand occupation function fields

Revision ID: 20260724_0013
Revises: 20260722_0012
Create Date: 2026-07-24
"""

from collections.abc import Sequence
from pathlib import Path

from alembic import op
import sqlalchemy as sa
import yaml


revision: str = "20260724_0013"
down_revision: str | Sequence[str] | None = "20260722_0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_LEGACY_CODES = (
    "artificial_intelligence",
    "big_data",
    "intelligent_system",
    "iot",
    "cloud_computing",
    "software_engineering",
)


def _catalog() -> list[dict[str, str]]:
    path = Path(__file__).parents[4] / "configs" / "occupation_fields.yaml"
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    return list(value["fields"])


def upgrade() -> None:
    connection = op.get_bind()
    for field in _catalog():
        connection.execute(
            sa.text(
                """
                INSERT INTO occupation_fields
                    (code, display_name, description, status)
                VALUES (:code, :display_name, :description, 'published')
                ON CONFLICT (code) DO UPDATE
                SET display_name = EXCLUDED.display_name,
                    description = EXCLUDED.description,
                    status = 'published',
                    updated_at = now()
                """
            ),
            field,
        )
    connection.execute(
        sa.text(
            """
            UPDATE occupation_fields
            SET status = 'archived', updated_at = now()
            WHERE code = ANY(:legacy_codes)
              AND code <> 'artificial_intelligence'
            """
        ),
        {"legacy_codes": list(_LEGACY_CODES)},
    )


def downgrade() -> None:
    catalog_codes = [field["code"] for field in _catalog()]
    connection = op.get_bind()
    connection.execute(
        sa.text(
            """
            UPDATE occupation_fields
            SET status = 'published', updated_at = now()
            WHERE code = ANY(:legacy_codes)
            """
        ),
        {"legacy_codes": list(_LEGACY_CODES)},
    )
    connection.execute(
        sa.text(
            """
            DELETE FROM occupation_fields
            WHERE code = ANY(:catalog_codes)
              AND code <> 'artificial_intelligence'
              AND NOT EXISTS (
                  SELECT 1 FROM jobs WHERE jobs.field = occupation_fields.code
              )
            """
        ),
        {"catalog_codes": catalog_codes},
    )
