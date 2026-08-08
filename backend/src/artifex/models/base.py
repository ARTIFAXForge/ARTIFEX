from __future__ import annotations

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column


DEFAULT_ORGANIZATION_ID = "org_default"
DEFAULT_WORKSPACE_ID = "ws_default"


class Base(DeclarativeBase):
    """Base class for PostgreSQL ORM models."""


class WorkspaceScoped:
    """Marker and shared column for records owned by one workspace."""

    @declared_attr
    def workspace_id(cls) -> Mapped[str]:
        return mapped_column(
            String,
            ForeignKey("workspaces.workspace_id", ondelete="RESTRICT"),
            nullable=False,
            default=DEFAULT_WORKSPACE_ID,
            index=True,
        )


__all__ = [
    "Base",
    "DEFAULT_ORGANIZATION_ID",
    "DEFAULT_WORKSPACE_ID",
    "WorkspaceScoped",
]
