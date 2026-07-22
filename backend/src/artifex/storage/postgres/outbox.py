from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.outbox import OutboxEvent, OutboxEventType, OutboxStatus


_MAX_ERROR_LENGTH = 4000


class OutboxRepository:
    """Persist and consume transactional outbox events.

    ``claim_next_event`` deliberately keeps the selected row locked in the
    caller's PostgreSQL transaction. The worker commits only after the
    idempotent Neo4j write succeeds. A crash between the two commits therefore
    leaves the event pending and safe to replay.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def enqueue_job_published(self, job_version_id: str) -> OutboxEvent:
        return self.enqueue(
            event_type=OutboxEventType.JOB_PUBLISHED,
            aggregate_type="job_version",
            aggregate_id=job_version_id,
            payload={"job_version_id": job_version_id},
        )

    def enqueue_job_archived(
        self,
        *,
        job_id: str,
        job_version_id: str,
    ) -> OutboxEvent:
        return self.enqueue(
            event_type=OutboxEventType.JOB_ARCHIVED,
            aggregate_type="job",
            aggregate_id=job_id,
            payload={
                "job_id": job_id,
                "job_version_id": job_version_id,
            },
        )

    def enqueue_skill_published(self, skill_id: str) -> OutboxEvent:
        return self.enqueue(
            event_type=OutboxEventType.SKILL_PUBLISHED,
            aggregate_type="skill",
            aggregate_id=skill_id,
            payload={"skill_id": skill_id},
        )

    def enqueue_skill_archived(self, skill_id: str) -> OutboxEvent:
        return self.enqueue(
            event_type=OutboxEventType.SKILL_ARCHIVED,
            aggregate_type="skill",
            aggregate_id=skill_id,
            payload={"skill_id": skill_id},
        )

    def enqueue_skill_merged(
        self,
        *,
        target_skill_id: str,
        merged_skill_ids: list[str],
        reason: str,
    ) -> OutboxEvent:
        return self.enqueue(
            event_type=OutboxEventType.SKILL_MERGED,
            aggregate_type="skill",
            aggregate_id=target_skill_id,
            payload={
                "target_skill_id": target_skill_id,
                "merged_skill_ids": sorted(merged_skill_ids),
                "reason": reason,
            },
        )

    def enqueue(
        self,
        *,
        event_type: OutboxEventType | str,
        aggregate_type: str,
        aggregate_id: str,
        payload: dict[str, Any],
    ) -> OutboxEvent:
        event = OutboxEvent(
            event_type=str(event_type),
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            payload=payload,
            status=OutboxStatus.PENDING.value,
            retry_count=0,
            available_at=datetime.now(UTC),
        )
        self._session.add(event)
        return event

    async def claim_next_event(
        self,
        *,
        now: datetime | None = None,
    ) -> OutboxEvent | None:
        claimed_at = now or datetime.now(UTC)
        statement = (
            select(OutboxEvent)
            .where(
                OutboxEvent.status == OutboxStatus.PENDING.value,
                OutboxEvent.available_at <= claimed_at,
            )
            .order_by(OutboxEvent.available_at, OutboxEvent.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        return await self._session.scalar(statement)

    @staticmethod
    def mark_processed(
        event: OutboxEvent,
        *,
        now: datetime | None = None,
    ) -> None:
        event.status = OutboxStatus.PROCESSED.value
        event.processed_at = now or datetime.now(UTC)
        event.last_error = None

    @staticmethod
    def mark_retry_or_failed(
        event: OutboxEvent,
        *,
        error: BaseException,
        max_retries: int,
        retry_delay: timedelta,
        now: datetime | None = None,
    ) -> None:
        failed_at = now or datetime.now(UTC)
        event.retry_count += 1
        event.last_error = (
            f"{type(error).__name__}: {error}"
        )[:_MAX_ERROR_LENGTH]
        event.processed_at = None
        if event.retry_count >= max_retries:
            event.status = OutboxStatus.FAILED.value
            return

        event.status = OutboxStatus.PENDING.value
        event.available_at = failed_at + retry_delay

    async def flush(self) -> None:
        await self._session.flush()


__all__ = ["OutboxRepository"]
