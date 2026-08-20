"""Shared helpers for building live Agent authorization snapshots."""

from datetime import UTC, datetime

from artifex.identity.permissions import Permission, WorkspaceRole, role_has_permission


def permissions_for_role(
    role: WorkspaceRole,
    *,
    reviewer_can_run_agent: bool,
) -> tuple[Permission, ...]:
    return tuple(
        permission
        for permission in Permission
        if role_has_permission(
            role,
            permission,
            reviewer_can_run_agent=reviewer_can_run_agent,
        )
    )


def positive_timestamp_revision(*values: datetime | None) -> int:
    revisions = [1]
    for value in values:
        if value is None:
            continue
        aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        revisions.append(max(1, int(aware.timestamp() * 1_000_000)))
    return max(revisions)


__all__ = ["permissions_for_role", "positive_timestamp_revision"]
