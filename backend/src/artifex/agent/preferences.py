"""Durable user-facing Agent workbench preferences and notification inbox."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Mapping
from uuid import uuid4

from artifex.models.agent import (
    AgentNotification,
    AgentPushSubscription,
    AgentWorkbenchPreference,
)
from artifex.storage.postgres.agent import AgentControlRepository


DEFAULT_AGENT_NOTIFICATION_PREFERENCES: dict[str, bool] = {
    "desktop": False,
    "web_push": False,
    "email": False,
    "sound": False,
    "tab_badge": True,
    "waiting_input": True,
    "waiting_approval": True,
    "completed": True,
    "failed": True,
}
DEFAULT_AGENT_HISTORY_RETENTION_DAYS = 90


class AgentWorkbenchPreferenceRevisionConflictError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class AgentWorkbenchPreferencesResult:
    revision: int
    notifications: dict[str, bool]
    history_enabled: bool
    history_retention_days: int
    updated_at: datetime | None


@dataclass(frozen=True, slots=True)
class UpdateAgentWorkbenchPreferencesCommand:
    workspace_id: str
    actor_type: str
    actor_id: str
    expected_revision: int
    notifications: Mapping[str, bool]
    history_enabled: bool
    history_retention_days: int


@dataclass(frozen=True, slots=True)
class AgentNotificationResult:
    notification_id: str
    run_id: str
    session_id: str
    kind: str
    source_event_sequence: int
    title: str
    body: str
    read_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class AgentNotificationPageResult:
    items: tuple[AgentNotificationResult, ...]
    unread_count: int


@dataclass(frozen=True, slots=True)
class UpsertAgentPushSubscriptionCommand:
    workspace_id: str
    actor_type: str
    actor_id: str
    endpoint: str
    p256dh: str
    auth: str
    user_agent: str | None


class AgentWorkbenchPreferenceService:
    def __init__(self, repository: AgentControlRepository) -> None:
        self._repository = repository

    async def get(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
    ) -> AgentWorkbenchPreferencesResult:
        row = await self._repository.get_workbench_preference(
            workspace_id=workspace_id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
        return workbench_preferences_result(row)

    async def update(
        self,
        command: UpdateAgentWorkbenchPreferencesCommand,
    ) -> AgentWorkbenchPreferencesResult:
        current = await self._repository.get_workbench_preference(
            workspace_id=command.workspace_id,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            for_update=True,
        )
        current_revision = current.revision if current is not None else 0
        if command.expected_revision != current_revision:
            raise AgentWorkbenchPreferenceRevisionConflictError(
                "Agent 设置已在其他设备更新，请刷新后重试"
            )
        now = datetime.now(UTC)
        normalized_notifications = _notification_preferences(command.notifications)
        if current is None:
            current = AgentWorkbenchPreference(
                preference_id=f"agpref_{uuid4().hex}",
                workspace_id=command.workspace_id,
                actor_type=command.actor_type,
                actor_id=command.actor_id,
                revision=1,
                notifications=normalized_notifications,
                history_enabled=command.history_enabled,
                history_retention_days=command.history_retention_days,
                created_at=now,
                updated_at=now,
            )
            self._repository.add_workbench_preference(current)
        else:
            current.revision += 1
            current.notifications = normalized_notifications
            current.history_enabled = command.history_enabled
            current.history_retention_days = command.history_retention_days
            current.updated_at = now
        await self._repository.flush()
        return workbench_preferences_result(current)

    async def list_notifications(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        unread_only: bool,
        limit: int,
    ) -> AgentNotificationPageResult:
        rows = await self._repository.list_notifications(
            workspace_id=workspace_id,
            actor_type=actor_type,
            actor_id=actor_id,
            unread_only=unread_only,
            limit=limit,
        )
        unread_count = await self._repository.count_unread_notifications(
            workspace_id=workspace_id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
        return AgentNotificationPageResult(
            items=tuple(_notification_result(row) for row in rows),
            unread_count=unread_count,
        )

    async def mark_notification_read(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        notification_id: str,
    ) -> AgentNotificationResult | None:
        row = await self._repository.mark_notification_read(
            workspace_id=workspace_id,
            actor_type=actor_type,
            actor_id=actor_id,
            notification_id=notification_id,
            read_at=datetime.now(UTC),
        )
        if row is None:
            return None
        await self._repository.flush()
        return _notification_result(row)

    async def upsert_push_subscription(
        self,
        command: UpsertAgentPushSubscriptionCommand,
    ) -> str:
        endpoint_hash = sha256(command.endpoint.encode("utf-8")).hexdigest()
        row = await self._repository.get_push_subscription(
            workspace_id=command.workspace_id,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            endpoint_hash=endpoint_hash,
            for_update=True,
        )
        now = datetime.now(UTC)
        if row is None:
            row = AgentPushSubscription(
                subscription_id=f"agpush_{uuid4().hex}",
                workspace_id=command.workspace_id,
                actor_type=command.actor_type,
                actor_id=command.actor_id,
                endpoint=command.endpoint,
                endpoint_hash=endpoint_hash,
                p256dh=command.p256dh,
                auth=command.auth,
                user_agent=command.user_agent,
                created_at=now,
                updated_at=now,
            )
            self._repository.add_push_subscription(row)
        else:
            row.endpoint = command.endpoint
            row.p256dh = command.p256dh
            row.auth = command.auth
            row.user_agent = command.user_agent
            row.disabled_at = None
            row.updated_at = now
        await self._repository.flush()
        return row.subscription_id

    async def disable_push_subscription(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        endpoint: str,
    ) -> bool:
        disabled = await self._repository.disable_push_subscription(
            workspace_id=workspace_id,
            actor_type=actor_type,
            actor_id=actor_id,
            endpoint_hash=sha256(endpoint.encode("utf-8")).hexdigest(),
            disabled_at=datetime.now(UTC),
        )
        if disabled:
            await self._repository.flush()
        return disabled


def workbench_preferences_result(
    row: AgentWorkbenchPreference | None,
) -> AgentWorkbenchPreferencesResult:
    if row is None:
        return AgentWorkbenchPreferencesResult(
            revision=0,
            notifications=dict(DEFAULT_AGENT_NOTIFICATION_PREFERENCES),
            history_enabled=True,
            history_retention_days=DEFAULT_AGENT_HISTORY_RETENTION_DAYS,
            updated_at=None,
        )
    return AgentWorkbenchPreferencesResult(
        revision=row.revision,
        notifications=_notification_preferences(row.notifications),
        history_enabled=row.history_enabled,
        history_retention_days=row.history_retention_days,
        updated_at=row.updated_at,
    )


def _notification_preferences(values: Mapping[str, object]) -> dict[str, bool]:
    return {
        key: value if isinstance((value := values.get(key)), bool) else fallback
        for key, fallback in DEFAULT_AGENT_NOTIFICATION_PREFERENCES.items()
    }


def _notification_result(row: AgentNotification) -> AgentNotificationResult:
    return AgentNotificationResult(
        notification_id=row.notification_id,
        run_id=row.run_id,
        session_id=row.session_id,
        kind=row.kind,
        source_event_sequence=row.source_event_sequence,
        title=row.title,
        body=row.body,
        read_at=row.read_at,
        created_at=row.created_at,
    )


__all__ = [
    "AgentNotificationPageResult",
    "AgentNotificationResult",
    "AgentWorkbenchPreferenceRevisionConflictError",
    "AgentWorkbenchPreferenceService",
    "AgentWorkbenchPreferencesResult",
    "DEFAULT_AGENT_HISTORY_RETENTION_DAYS",
    "DEFAULT_AGENT_NOTIFICATION_PREFERENCES",
    "UpdateAgentWorkbenchPreferencesCommand",
    "UpsertAgentPushSubscriptionCommand",
    "workbench_preferences_result",
]
