from datetime import UTC, datetime, timedelta

from artifex.agent.authorization import (
    permissions_for_role,
    positive_timestamp_revision,
)
from artifex.identity.permissions import Permission, WorkspaceRole


def test_reviewer_agent_permission_respects_workspace_flag() -> None:
    disabled = permissions_for_role(
        WorkspaceRole.REVIEWER,
        reviewer_can_run_agent=False,
    )
    enabled = permissions_for_role(
        WorkspaceRole.REVIEWER,
        reviewer_can_run_agent=True,
    )

    assert Permission.AGENT_RUN not in disabled
    assert Permission.AGENT_RUN in enabled
    assert set(disabled) < set(enabled)


def test_positive_timestamp_revision_uses_latest_timestamp() -> None:
    earlier = datetime(2026, 8, 19, 8, 0, tzinfo=UTC)
    later = earlier + timedelta(seconds=2)

    assert positive_timestamp_revision(None) == 1
    assert positive_timestamp_revision(earlier, later) == int(
        later.timestamp() * 1_000_000
    )


def test_positive_timestamp_revision_treats_naive_timestamp_as_utc() -> None:
    aware = datetime(2026, 8, 19, 8, 0, tzinfo=UTC)

    assert positive_timestamp_revision(aware.replace(tzinfo=None)) == (
        positive_timestamp_revision(aware)
    )
