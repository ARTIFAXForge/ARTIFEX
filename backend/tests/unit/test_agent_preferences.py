from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.agent.preferences import (
    AgentWorkbenchPreferenceRevisionConflictError,
    AgentWorkbenchPreferenceService,
    UpdateAgentWorkbenchPreferencesCommand,
    UpsertAgentPushSubscriptionCommand,
)
from artifex.models.agent import AgentPushSubscription, AgentWorkbenchPreference
from artifex.storage.postgres.agent import AgentControlRepository


NOW = datetime(2026, 9, 1, tzinfo=UTC)


def _repository() -> MagicMock:
    repository = MagicMock(spec=AgentControlRepository)
    repository.get_workbench_preference = AsyncMock(return_value=None)
    repository.get_push_subscription = AsyncMock(return_value=None)
    repository.disable_push_subscription = AsyncMock(return_value=False)
    repository.flush = AsyncMock()
    return repository


def _command(**overrides: object) -> UpdateAgentWorkbenchPreferencesCommand:
    values: dict[str, object] = {
        "workspace_id": "ws_1",
        "actor_type": "user",
        "actor_id": "usr_1",
        "expected_revision": 0,
        "notifications": {
            "desktop": True,
            "web_push": True,
            "email": False,
            "sound": False,
            "tab_badge": True,
            "waiting_input": True,
            "waiting_approval": True,
            "completed": True,
            "failed": True,
        },
        "history_enabled": False,
        "history_retention_days": 30,
    }
    values.update(overrides)
    return UpdateAgentWorkbenchPreferencesCommand(**values)  # type: ignore[arg-type]


def test_default_preferences_are_safe_server_values() -> None:
    repository = _repository()
    result = asyncio.run(
        AgentWorkbenchPreferenceService(repository).get(
            workspace_id="ws_1",
            actor_type="user",
            actor_id="usr_1",
        )
    )

    assert result.revision == 0
    assert result.notifications["web_push"] is False
    assert result.notifications["email"] is False
    assert result.history_enabled is True
    assert result.history_retention_days == 90


def test_update_creates_revisioned_server_preference() -> None:
    repository = _repository()
    result = asyncio.run(
        AgentWorkbenchPreferenceService(repository).update(_command())
    )

    row = repository.add_workbench_preference.call_args.args[0]
    assert isinstance(row, AgentWorkbenchPreference)
    assert row.revision == result.revision == 1
    assert row.notifications["web_push"] is True
    assert row.history_enabled is False
    assert row.history_retention_days == 30
    repository.flush.assert_awaited_once()


def test_update_rejects_stale_revision() -> None:
    repository = _repository()
    repository.get_workbench_preference.return_value = AgentWorkbenchPreference(
        preference_id="agpref_1",
        workspace_id="ws_1",
        actor_type="user",
        actor_id="usr_1",
        revision=3,
        notifications={},
        history_enabled=True,
        history_retention_days=90,
        created_at=NOW,
        updated_at=NOW,
    )

    with pytest.raises(AgentWorkbenchPreferenceRevisionConflictError):
        asyncio.run(
            AgentWorkbenchPreferenceService(repository).update(
                _command(expected_revision=2)
            )
        )


def test_push_subscription_is_upserted_for_actor_and_endpoint() -> None:
    repository = _repository()
    subscription_id = asyncio.run(
        AgentWorkbenchPreferenceService(repository).upsert_push_subscription(
            UpsertAgentPushSubscriptionCommand(
                workspace_id="ws_1",
                actor_type="user",
                actor_id="usr_1",
                endpoint="https://push.example/subscription",
                p256dh="public-key",
                auth="auth-secret",
                user_agent="test-browser",
            )
        )
    )

    row = repository.add_push_subscription.call_args.args[0]
    assert isinstance(row, AgentPushSubscription)
    assert subscription_id == row.subscription_id
    assert row.endpoint_hash != row.endpoint
    assert len(row.endpoint_hash) == 64
    repository.flush.assert_awaited_once()
