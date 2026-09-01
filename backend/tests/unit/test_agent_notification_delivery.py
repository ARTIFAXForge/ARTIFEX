from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from artifex.agent.notification_delivery import (
    AgentNotificationDeliveryWorker,
    NotificationDeliveryClaim,
    NotificationDeliveryContext,
)


def _settings() -> SimpleNamespace:
    return SimpleNamespace(
        agent_notification_poll_interval_seconds=0.01,
        agent_notification_max_delivery_attempts=5,
        agent_notification_webpush_gateway_url="https://push.example/deliver",
        agent_notification_webpush_gateway_token=None,
        agent_notification_webpush_public_key="public-key",
        agent_notification_smtp_host="smtp.example",
        agent_notification_smtp_port=587,
        agent_notification_smtp_username=None,
        agent_notification_smtp_password=None,
        agent_notification_smtp_from="agent@example.com",
        agent_notification_smtp_starttls=True,
    )


def _claim() -> NotificationDeliveryClaim:
    return NotificationDeliveryClaim(
        notification_id="agn_1",
        workspace_id="ws_1",
        actor_type="user",
        actor_id="usr_1",
        run_id="run_1",
        session_id="session_1",
        title="运行已完成",
        body="Agent 已完成本次任务。",
        attempt_count=1,
        web_push_delivered_at=None,
        email_delivered_at=None,
    )


def test_delivery_worker_skips_unselected_external_channels() -> None:
    worker = AgentNotificationDeliveryWorker(AsyncMock(), _settings())  # type: ignore[arg-type]
    worker._claim_one = AsyncMock(return_value=_claim())  # type: ignore[method-assign]
    worker._load_context = AsyncMock(  # type: ignore[method-assign]
        return_value=NotificationDeliveryContext(
            notifications={"web_push": False, "email": False},
            subscriptions=(),
            email="user@example.com",
        )
    )
    worker._deliver_web_push = AsyncMock()  # type: ignore[method-assign]
    worker._settle = AsyncMock()  # type: ignore[method-assign]

    assert asyncio.run(worker.deliver_one()) is True

    worker._deliver_web_push.assert_not_awaited()  # type: ignore[attr-defined]
    worker._settle.assert_awaited_once_with(  # type: ignore[attr-defined]
        _claim(),
        push_delivered=True,
        email_delivered=True,
        error=None,
    )


def test_delivery_worker_keeps_failed_channel_retryable() -> None:
    worker = AgentNotificationDeliveryWorker(AsyncMock(), _settings())  # type: ignore[arg-type]
    worker._claim_one = AsyncMock(return_value=_claim())  # type: ignore[method-assign]
    worker._load_context = AsyncMock(  # type: ignore[method-assign]
        return_value=NotificationDeliveryContext(
            notifications={"web_push": True, "email": False},
            subscriptions=(),
            email=None,
        )
    )
    worker._deliver_web_push = AsyncMock(  # type: ignore[method-assign]
        side_effect=RuntimeError("gateway unavailable")
    )
    worker._settle = AsyncMock()  # type: ignore[method-assign]

    assert asyncio.run(worker.deliver_one()) is True

    settled = worker._settle.await_args.kwargs  # type: ignore[attr-defined]
    assert settled["push_delivered"] is False
    assert settled["email_delivered"] is True
    assert settled["error"] == "web_push: gateway unavailable"
