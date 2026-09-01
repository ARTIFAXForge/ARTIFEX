"""Durable delivery worker for Agent Web Push and email notifications."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
import smtplib
import socket
from uuid import uuid4

import httpx2
from loguru import logger
from sqlalchemy import or_, select

from artifex.agent.preferences import DEFAULT_AGENT_NOTIFICATION_PREFERENCES
from artifex.core.settings import Settings
from artifex.models.agent import (
    AgentNotification,
    AgentPushSubscription,
    AgentWorkbenchPreference,
)
from artifex.models.identity import User
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)


@dataclass(frozen=True, slots=True)
class NotificationDeliveryClaim:
    notification_id: str
    workspace_id: str
    actor_type: str
    actor_id: str
    run_id: str
    session_id: str
    title: str
    body: str
    attempt_count: int
    web_push_delivered_at: datetime | None
    email_delivered_at: datetime | None


@dataclass(frozen=True, slots=True)
class NotificationDeliveryContext:
    notifications: dict[str, bool]
    subscriptions: tuple[AgentPushSubscription, ...]
    email: str | None


class AgentNotificationDeliveryWorker:
    """Claims durable inbox rows and delivers enabled external channels."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
        *,
        worker_id: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{uuid4().hex[:8]}:agent-notifications"
        )
        self._stop_event = asyncio.Event()

    def stop(self) -> None:
        self._stop_event.set()

    async def run(self) -> None:
        poll_interval = self._settings.agent_notification_poll_interval_seconds
        while not self._stop_event.is_set():
            try:
                processed = await self.deliver_one()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Agent notification delivery iteration failed")
                processed = False
            if processed:
                continue
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=poll_interval)
            except TimeoutError:
                pass

    async def deliver_one(self) -> bool:
        claim = await self._claim_one()
        if claim is None:
            return False
        context = await self._load_context(claim)
        push_delivered = claim.web_push_delivered_at is not None
        email_delivered = claim.email_delivered_at is not None
        errors: list[str] = []

        if not push_delivered:
            if context.notifications["web_push"] and self._web_push_configured():
                try:
                    await self._deliver_web_push(claim, context.subscriptions)
                    push_delivered = True
                except Exception as error:
                    errors.append(f"web_push: {_safe_error(error)}")
            else:
                push_delivered = True

        if not email_delivered:
            if (
                context.notifications["email"]
                and context.email is not None
                and self._email_configured()
            ):
                try:
                    await asyncio.to_thread(
                        self._deliver_email,
                        claim,
                        context.email,
                    )
                    email_delivered = True
                except Exception as error:
                    errors.append(f"email: {_safe_error(error)}")
            else:
                email_delivered = True

        await self._settle(
            claim,
            push_delivered=push_delivered,
            email_delivered=email_delivered,
            error="; ".join(errors) if errors else None,
        )
        return True

    async def _claim_one(self) -> NotificationDeliveryClaim | None:
        now = datetime.now(UTC)
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            row = await session.scalar(
                select(AgentNotification)
                .where(
                    AgentNotification.delivery_completed_at.is_(None),
                    AgentNotification.delivery_attempt_count
                    < self._settings.agent_notification_max_delivery_attempts,
                    or_(
                        AgentNotification.delivery_next_attempt_at.is_(None),
                        AgentNotification.delivery_next_attempt_at <= now,
                    ),
                    or_(
                        AgentNotification.delivery_locked_until.is_(None),
                        AgentNotification.delivery_locked_until <= now,
                    ),
                )
                .order_by(
                    AgentNotification.created_at,
                    AgentNotification.notification_id,
                )
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if row is None:
                await session.rollback()
                return None
            row.delivery_attempt_count += 1
            row.delivery_locked_by = self._worker_id
            row.delivery_locked_until = now + timedelta(seconds=60)
            row.delivery_next_attempt_at = None
            await session.commit()
            return NotificationDeliveryClaim(
                notification_id=row.notification_id,
                workspace_id=row.workspace_id,
                actor_type=row.actor_type,
                actor_id=row.actor_id,
                run_id=row.run_id,
                session_id=row.session_id,
                title=row.title,
                body=row.body,
                attempt_count=row.delivery_attempt_count,
                web_push_delivered_at=row.web_push_delivered_at,
                email_delivered_at=row.email_delivered_at,
            )

    async def _load_context(
        self,
        claim: NotificationDeliveryClaim,
    ) -> NotificationDeliveryContext:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            preference = await session.scalar(
                select(AgentWorkbenchPreference).where(
                    AgentWorkbenchPreference.workspace_id == claim.workspace_id,
                    AgentWorkbenchPreference.actor_type == claim.actor_type,
                    AgentWorkbenchPreference.actor_id == claim.actor_id,
                )
            )
            values = preference.notifications if preference is not None else {}
            notifications = {
                key: value if isinstance((value := values.get(key)), bool) else fallback
                for key, fallback in DEFAULT_AGENT_NOTIFICATION_PREFERENCES.items()
            }
            subscriptions = tuple(
                (
                    await session.scalars(
                        select(AgentPushSubscription).where(
                            AgentPushSubscription.workspace_id == claim.workspace_id,
                            AgentPushSubscription.actor_type == claim.actor_type,
                            AgentPushSubscription.actor_id == claim.actor_id,
                            AgentPushSubscription.disabled_at.is_(None),
                        )
                    )
                ).all()
            )
            email: str | None = None
            if claim.actor_type == "user":
                user = await session.get(User, claim.actor_id)
                if user is not None and user.status == "active":
                    email = user.email
            await session.rollback()
            return NotificationDeliveryContext(
                notifications=notifications,
                subscriptions=subscriptions,
                email=email,
            )

    async def _deliver_web_push(
        self,
        claim: NotificationDeliveryClaim,
        subscriptions: tuple[AgentPushSubscription, ...],
    ) -> None:
        if not subscriptions:
            return
        gateway_url = self._settings.agent_notification_webpush_gateway_url
        assert gateway_url is not None
        token = self._settings.agent_notification_webpush_gateway_token
        headers: dict[str, str] = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token.get_secret_value()}"
        notification = {
            "title": claim.title,
            "body": claim.body,
            "tag": f"artifex-agent-{claim.notification_id}",
            "data": {
                "notification_id": claim.notification_id,
                "run_id": claim.run_id,
                "session_id": claim.session_id,
                "url": f"/app/agent?session={claim.session_id}&run={claim.run_id}",
            },
        }
        async with httpx2.AsyncClient(timeout=10.0) as client:
            responses = await asyncio.gather(
                *(
                    client.post(
                        gateway_url,
                        headers=headers,
                        json={
                            "subscription": {
                                "endpoint": subscription.endpoint,
                                "keys": {
                                    "p256dh": subscription.p256dh,
                                    "auth": subscription.auth,
                                },
                            },
                            "notification": notification,
                        },
                    )
                    for subscription in subscriptions
                )
            )
        failures = [response for response in responses if response.status_code >= 300]
        if failures:
            raise RuntimeError(
                "gateway returned "
                + ", ".join(str(response.status_code) for response in failures)
            )

    def _deliver_email(
        self,
        claim: NotificationDeliveryClaim,
        recipient: str,
    ) -> None:
        host = self._settings.agent_notification_smtp_host
        sender = self._settings.agent_notification_smtp_from
        assert host is not None and sender is not None
        message = EmailMessage()
        message["Subject"] = f"[ARTIFEX] {claim.title}"
        message["From"] = sender
        message["To"] = recipient
        message.set_content(
            f"{claim.body}\n\n请打开 ARTIFEX Agent 工作台查看详情。\n"
            f"会话：{claim.session_id}\n运行：{claim.run_id}"
        )
        with smtplib.SMTP(
            host,
            self._settings.agent_notification_smtp_port,
            timeout=10,
        ) as client:
            if self._settings.agent_notification_smtp_starttls:
                client.starttls()
            username = self._settings.agent_notification_smtp_username
            password = self._settings.agent_notification_smtp_password
            if username and password is not None:
                client.login(username, password.get_secret_value())
            client.send_message(message)

    async def _settle(
        self,
        claim: NotificationDeliveryClaim,
        *,
        push_delivered: bool,
        email_delivered: bool,
        error: str | None,
    ) -> None:
        now = datetime.now(UTC)
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            row = await session.scalar(
                select(AgentNotification)
                .where(
                    AgentNotification.notification_id == claim.notification_id,
                    AgentNotification.delivery_locked_by == self._worker_id,
                )
                .with_for_update()
            )
            if row is None:
                await session.rollback()
                return
            if push_delivered and row.web_push_delivered_at is None:
                row.web_push_delivered_at = now
            if email_delivered and row.email_delivered_at is None:
                row.email_delivered_at = now
            row.delivery_locked_by = None
            row.delivery_locked_until = None
            row.delivery_last_error = error
            if push_delivered and email_delivered:
                row.delivery_completed_at = now
            elif (
                row.delivery_attempt_count
                >= self._settings.agent_notification_max_delivery_attempts
            ):
                row.delivery_completed_at = now
            else:
                delay = min(300, 2 ** row.delivery_attempt_count)
                row.delivery_next_attempt_at = now + timedelta(seconds=delay)
            await session.commit()

    def _web_push_configured(self) -> bool:
        return bool(
            self._settings.agent_notification_webpush_gateway_url
            and self._settings.agent_notification_webpush_public_key
        )

    def _email_configured(self) -> bool:
        return bool(
            self._settings.agent_notification_smtp_host
            and self._settings.agent_notification_smtp_from
        )


def _safe_error(error: Exception) -> str:
    return str(error).replace("\n", " ")[:500] or error.__class__.__name__


__all__ = ["AgentNotificationDeliveryWorker", "NotificationDeliveryClaim"]
