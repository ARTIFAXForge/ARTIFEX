from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from artifex.models.outbox import (
    RESUME_FILE_DELETION_MAX_OBJECT_KEYS,
    OutboxEvent,
    OutboxEventType,
    OutboxStatus,
)


_MAX_ERROR_LENGTH = 4000


@dataclass(frozen=True, slots=True)
class OutboxEventClaim:
    """Detached event data and fencing identity for one leased attempt."""

    event_id: str
    event_type: str
    aggregate_type: str
    aggregate_id: str
    payload: dict[str, Any]
    workspace_id: str
    retry_count: int
    attempt_count: int
    reclaimed: bool


class OutboxRepository:
    """Persist and consume transactional outbox events.

    Consumers that perform external work must use ``claim_next_event_with_lease``
    and commit the claim before leaving PostgreSQL. Short in-transaction
    consumers may continue to use the row-locking batch methods.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def enqueue_job_published(
        self,
        *,
        job_id: str,
        job_version_id: str,
    ) -> OutboxEvent:
        event = self.enqueue(
            event_type=OutboxEventType.JOB_PUBLISHED,
            aggregate_type="job",
            aggregate_id=job_id,
            payload={"job_id": job_id, "job_version_id": job_version_id},
        )
        self.enqueue(
            event_type=OutboxEventType.JOB_RETRIEVAL_UPDATED,
            aggregate_type="job",
            aggregate_id=job_id,
            payload={"job_id": job_id, "job_version_id": job_version_id},
        )
        return event

    def enqueue_job_quality_scoring_requested(
        self,
        *,
        job_id: str,
        job_version_id: str,
        revision_id: str,
    ) -> OutboxEvent:
        return self.enqueue(
            event_type=OutboxEventType.JOB_QUALITY_SCORING_REQUESTED,
            aggregate_type="job",
            aggregate_id=job_id,
            payload={
                "job_id": job_id,
                "job_version_id": job_version_id,
                "revision_id": revision_id,
            },
        )

    def enqueue_extraction_revision_changed(
        self,
        *,
        job_id: str,
        revision_id: str,
        revision_no: int,
    ) -> OutboxEvent:
        return self.enqueue(
            event_type=OutboxEventType.EXTRACTION_REVISION_CHANGED,
            aggregate_type="job",
            aggregate_id=job_id,
            payload={
                "job_id": job_id,
                "revision_id": revision_id,
                "revision_no": revision_no,
            },
        )

    def enqueue_job_archived(
        self,
        *,
        job_id: str,
        job_version_id: str,
    ) -> OutboxEvent:
        event = self.enqueue(
            event_type=OutboxEventType.JOB_ARCHIVED,
            aggregate_type="job",
            aggregate_id=job_id,
            payload={
                "job_id": job_id,
                "job_version_id": job_version_id,
            },
        )
        self.enqueue(
            event_type=OutboxEventType.JOB_RETRIEVAL_DELETED,
            aggregate_type="job",
            aggregate_id=job_id,
            payload={"job_id": job_id, "job_version_id": job_version_id},
        )
        return event

    def enqueue_skill_published(self, skill_id: str) -> OutboxEvent:
        event = self.enqueue(
            event_type=OutboxEventType.SKILL_PUBLISHED,
            aggregate_type="skill",
            aggregate_id=skill_id,
            payload={"skill_id": skill_id},
        )
        self.enqueue(
            event_type=OutboxEventType.SKILL_RETRIEVAL_UPDATED,
            aggregate_type="skill",
            aggregate_id=skill_id,
            payload={"skill_ids": [skill_id]},
        )
        return event

    def enqueue_skill_archived(self, skill_id: str) -> OutboxEvent:
        event = self.enqueue(
            event_type=OutboxEventType.SKILL_ARCHIVED,
            aggregate_type="skill",
            aggregate_id=skill_id,
            payload={"skill_id": skill_id},
        )
        self.enqueue(
            event_type=OutboxEventType.SKILL_RETRIEVAL_DELETED,
            aggregate_type="skill",
            aggregate_id=skill_id,
            payload={"skill_ids": [skill_id]},
        )
        return event

    def enqueue_skill_merged(
        self,
        *,
        target_skill_id: str,
        merged_skill_ids: list[str],
        reason: str,
    ) -> OutboxEvent:
        event = self.enqueue(
            event_type=OutboxEventType.SKILL_MERGED,
            aggregate_type="skill",
            aggregate_id=target_skill_id,
            payload={
                "target_skill_id": target_skill_id,
                "merged_skill_ids": sorted(merged_skill_ids),
                "reason": reason,
            },
        )
        self.enqueue(
            event_type=OutboxEventType.SKILL_RETRIEVAL_UPDATED,
            aggregate_type="skill",
            aggregate_id=target_skill_id,
            payload={
                "skill_ids": [target_skill_id, *sorted(merged_skill_ids)],
            },
        )
        return event

    def enqueue_skill_resolution_requested(self, task_id: str) -> OutboxEvent:
        return self.enqueue(
            event_type=OutboxEventType.SKILL_RESOLUTION_REQUESTED,
            aggregate_type="import_task",
            aggregate_id=task_id,
            payload={"task_id": task_id},
        )

    def enqueue_agent_run_wakeup(self, run_id: str) -> OutboxEvent:
        return self.enqueue(
            event_type=OutboxEventType.AGENT_RUN_WAKEUP,
            aggregate_type="agent_run",
            aggregate_id=run_id,
            payload={"run_id": run_id},
        )

    def enqueue_resume_file_deletion_requested(
        self,
        *,
        resume_id: str,
        object_keys: Sequence[str],
    ) -> list[OutboxEvent]:
        """Enqueue deletion compensation, split to the cap the worker enforces.

        补偿 worker 拒收超过 RESUME_FILE_DELETION_MAX_OBJECT_KEYS 个键的事件。
        入队侧此前没有同样的约束，一份运行次数极多的简历会产生一条永远处理不掉
        的事件，文件也就永远删不掉。这里按同一个上限分片，两端约束一致。
        """

        if (
            not resume_id.strip()
            or not object_keys
            or any(not isinstance(key, str) or not key.strip() for key in object_keys)
        ):
            raise ValueError("Resume file deletion requires an id and object keys")
        normalized_keys = tuple(dict.fromkeys(object_keys))
        batch_size = RESUME_FILE_DELETION_MAX_OBJECT_KEYS
        return [
            self.enqueue(
                event_type=OutboxEventType.RESUME_FILE_DELETION_REQUESTED,
                aggregate_type="resume",
                aggregate_id=resume_id,
                payload={
                    "schema_version": 1,
                    "resume_id": resume_id,
                    "object_keys": list(normalized_keys[offset : offset + batch_size]),
                },
            )
            for offset in range(0, len(normalized_keys), batch_size)
        ]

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
        event_types: Sequence[OutboxEventType | str],
        now: datetime | None = None,
    ) -> OutboxEvent | None:
        claimed_at = now or datetime.now(UTC)
        normalized_event_types = _require_event_types(event_types)
        statement = self._claim_statement(
            event_types=normalized_event_types,
            claimed_at=claimed_at,
        ).limit(1)
        return await self._session.scalar(statement)

    async def claim_next_event_with_lease(
        self,
        *,
        event_types: Sequence[OutboxEventType | str],
        worker_id: str,
        lease_duration: timedelta,
        now: datetime | None = None,
        enforce_aggregate_order: bool = False,
    ) -> OutboxEventClaim | None:
        """Claim one event durably without retaining its row lock."""

        if not worker_id:
            raise ValueError("Outbox worker_id cannot be empty")
        if lease_duration <= timedelta(0):
            raise ValueError("Outbox lease duration must be positive")
        normalized_event_types = _require_event_types(event_types)
        claimed_at = now or datetime.now(UTC)
        event = await self._session.scalar(
            self._lease_claim_statement(
                event_types=normalized_event_types,
                claimed_at=claimed_at,
                enforce_aggregate_order=enforce_aggregate_order,
            ).limit(1)
        )
        if event is None:
            return None

        reclaimed = event.locked_until is not None
        event.locked_by = worker_id
        event.locked_until = claimed_at + lease_duration
        event.attempt_count = int(event.attempt_count or 0) + 1
        await self._session.flush()
        return OutboxEventClaim(
            event_id=event.event_id,
            event_type=event.event_type,
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            payload=deepcopy(event.payload),
            workspace_id=event.workspace_id,
            retry_count=event.retry_count,
            attempt_count=event.attempt_count,
            reclaimed=reclaimed,
        )

    async def claim_events(
        self,
        *,
        event_types: Sequence[OutboxEventType | str],
        limit: int,
        now: datetime | None = None,
    ) -> tuple[OutboxEvent, ...]:
        if limit < 1:
            raise ValueError("Outbox claim limit must be at least 1")
        normalized_event_types = _require_event_types(event_types)
        claimed_at = now or datetime.now(UTC)
        result = await self._session.scalars(
            self._claim_statement(
                event_types=normalized_event_types,
                claimed_at=claimed_at,
            ).limit(limit)
        )
        return tuple(result.all())

    async def lock_pending_events(
        self,
        event_ids: Sequence[str],
        *,
        event_types: Sequence[OutboxEventType | str] | None = None,
    ) -> tuple[OutboxEvent, ...]:
        """Re-fetch pending events for finalization in a new short transaction."""
        normalized_ids = tuple(sorted(set(event_ids)))
        if not normalized_ids:
            return ()
        normalized_event_types = _normalize_event_types(event_types)
        if event_types is not None and not normalized_event_types:
            return ()
        filters = [
            OutboxEvent.event_id.in_(normalized_ids),
            OutboxEvent.status == OutboxStatus.PENDING.value,
        ]
        if normalized_event_types is not None:
            filters.append(OutboxEvent.event_type.in_(normalized_event_types))
        result = await self._session.scalars(
            select(OutboxEvent)
            .where(*filters)
            .order_by(OutboxEvent.event_id)
            .with_for_update()
        )
        return tuple(result.all())

    async def renew_claim(
        self,
        *,
        event_id: str,
        worker_id: str,
        attempt_count: int,
        now: datetime,
        locked_until: datetime,
    ) -> bool:
        result = await self._session.execute(
            update(OutboxEvent)
            .where(
                OutboxEvent.event_id == event_id,
                OutboxEvent.status == OutboxStatus.PENDING.value,
                OutboxEvent.locked_by == worker_id,
                OutboxEvent.attempt_count == attempt_count,
                OutboxEvent.locked_until > now,
            )
            .values(locked_until=locked_until)
        )
        return result.rowcount == 1

    async def lock_active_claim(
        self,
        *,
        event_id: str,
        worker_id: str,
        attempt_count: int,
        now: datetime,
    ) -> OutboxEvent | None:
        """Lock an unexpired exact attempt before recording its outcome."""

        return await self._session.scalar(
            select(OutboxEvent)
            .where(
                OutboxEvent.event_id == event_id,
                OutboxEvent.status == OutboxStatus.PENDING.value,
                OutboxEvent.locked_by == worker_id,
                OutboxEvent.attempt_count == attempt_count,
                OutboxEvent.locked_until > now,
            )
            .with_for_update()
        )

    async def release_claim(
        self,
        *,
        event_id: str,
        worker_id: str,
        attempt_count: int,
    ) -> bool:
        """Release only this attempt; never clear a replacement worker's lease."""

        event = await self._session.scalar(
            select(OutboxEvent)
            .where(
                OutboxEvent.event_id == event_id,
                OutboxEvent.status == OutboxStatus.PENDING.value,
                OutboxEvent.locked_by == worker_id,
                OutboxEvent.attempt_count == attempt_count,
            )
            .with_for_update()
        )
        if event is None:
            return False
        self._clear_lease(event)
        return True

    @staticmethod
    def _claim_statement(
        *,
        event_types: tuple[str, ...] | None,
        claimed_at: datetime,
    ) -> Any:
        filters = [
            OutboxEvent.status == OutboxStatus.PENDING.value,
            OutboxEvent.available_at <= claimed_at,
        ]
        if event_types is not None:
            filters.append(OutboxEvent.event_type.in_(event_types))
        return (
            select(OutboxEvent)
            .where(*filters)
            .order_by(
                OutboxEvent.available_at,
                OutboxEvent.created_at,
                OutboxEvent.event_id,
            )
            .with_for_update(skip_locked=True)
        )

    @staticmethod
    def _lease_claim_statement(
        *,
        event_types: tuple[str, ...],
        claimed_at: datetime,
        enforce_aggregate_order: bool,
    ) -> Any:
        filters = [
            OutboxEvent.status == OutboxStatus.PENDING.value,
            OutboxEvent.available_at <= claimed_at,
            OutboxEvent.event_type.in_(event_types),
            or_(
                OutboxEvent.locked_until.is_(None),
                OutboxEvent.locked_until <= claimed_at,
            ),
        ]
        if enforce_aggregate_order:
            older_event = aliased(OutboxEvent)
            older_pending_event = (
                select(1)
                .where(
                    older_event.workspace_id == OutboxEvent.workspace_id,
                    older_event.aggregate_type == OutboxEvent.aggregate_type,
                    older_event.aggregate_id == OutboxEvent.aggregate_id,
                    older_event.event_type.in_(event_types),
                    older_event.status == OutboxStatus.PENDING.value,
                    or_(
                        older_event.created_at < OutboxEvent.created_at,
                        and_(
                            older_event.created_at == OutboxEvent.created_at,
                            older_event.event_id < OutboxEvent.event_id,
                        ),
                    ),
                )
                .exists()
            )
            filters.append(~older_pending_event)
        return (
            select(OutboxEvent)
            .where(*filters)
            .order_by(
                OutboxEvent.available_at,
                OutboxEvent.created_at,
                OutboxEvent.event_id,
            )
            .with_for_update(skip_locked=True)
        )

    @staticmethod
    def mark_processed(
        event: OutboxEvent,
        *,
        now: datetime | None = None,
    ) -> None:
        event.status = OutboxStatus.PROCESSED.value
        event.processed_at = now or datetime.now(UTC)
        event.last_error = None
        OutboxRepository._clear_lease(event)

    @staticmethod
    def defer_pending(
        event: OutboxEvent,
        *,
        delay: timedelta,
        now: datetime | None = None,
    ) -> None:
        """Continue bounded work later without consuming the failure budget."""
        if delay < timedelta(0):
            raise ValueError("Outbox deferral delay cannot be negative")
        deferred_at = now or datetime.now(UTC)
        event.status = OutboxStatus.PENDING.value
        event.available_at = deferred_at + delay
        event.processed_at = None
        event.last_error = None
        OutboxRepository._clear_lease(event)

    @staticmethod
    def requeue_failed(
        event: OutboxEvent,
        *,
        retry_delay: timedelta,
        now: datetime | None = None,
    ) -> None:
        """Recover a failed event while retaining its previous error evidence."""

        if event.status != OutboxStatus.FAILED.value:
            raise ValueError("Only failed outbox events can be requeued")
        if retry_delay < timedelta(0):
            raise ValueError("Outbox recovery delay cannot be negative")
        recovered_at = now or datetime.now(UTC)
        event.status = OutboxStatus.PENDING.value
        event.retry_count = 0
        event.available_at = recovered_at + retry_delay
        event.processed_at = None
        OutboxRepository._clear_lease(event)

    @staticmethod
    def mark_failed(
        event: OutboxEvent,
        *,
        error: BaseException,
    ) -> None:
        """Stop a non-retry continuation at an explicit safety boundary."""
        event.status = OutboxStatus.FAILED.value
        event.processed_at = None
        event.last_error = (f"{type(error).__name__}: {error}")[:_MAX_ERROR_LENGTH]
        OutboxRepository._clear_lease(event)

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
        event.last_error = (f"{type(error).__name__}: {error}")[:_MAX_ERROR_LENGTH]
        event.processed_at = None
        OutboxRepository._clear_lease(event)
        if event.retry_count >= max_retries:
            event.status = OutboxStatus.FAILED.value
            return

        event.status = OutboxStatus.PENDING.value
        event.available_at = failed_at + retry_delay

    async def flush(self) -> None:
        await self._session.flush()

    async def enqueue_knowledge_projection_required(
        self,
        *,
        workspace_id: str,
        version_id: str,
        document_id: str,
    ) -> None:
        await self._session.execute(
            postgres_insert(OutboxEvent)
            .values(
                event_id=f"evt_knowledge_projection_{version_id}",
                workspace_id=workspace_id,
                event_type=OutboxEventType.GRAPHRAG_EXPORT_REQUIRED.value,
                aggregate_type="knowledge_version",
                aggregate_id=version_id,
                payload={"version_id": version_id, "document_id": document_id},
                status=OutboxStatus.PENDING.value,
                retry_count=0,
                available_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(index_elements=[OutboxEvent.event_id])
        )

    async def enqueue_evidence_projection_required(
        self,
        *,
        workspace_id: str,
        version_id: str,
        document_id: str,
    ) -> None:
        """Schedule an idempotent Qdrant reconciliation for one document."""

        await self._session.execute(
            postgres_insert(OutboxEvent)
            .values(
                event_id=f"evt_evidence_projection_{version_id}",
                workspace_id=workspace_id,
                event_type=OutboxEventType.KNOWLEDGE_UPDATED.value,
                aggregate_type="knowledge_document",
                aggregate_id=document_id,
                payload={
                    "version_id": version_id,
                    "document_id": document_id,
                },
                status=OutboxStatus.PENDING.value,
                retry_count=0,
                available_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(index_elements=[OutboxEvent.event_id])
        )

    @staticmethod
    def _clear_lease(event: OutboxEvent) -> None:
        event.locked_by = None
        event.locked_until = None


def _normalize_event_types(
    event_types: Sequence[OutboxEventType | str] | None,
) -> tuple[str, ...] | None:
    if event_types is None:
        return None
    return tuple(dict.fromkeys(str(event_type) for event_type in event_types))


def _require_event_types(
    event_types: Sequence[OutboxEventType | str],
) -> tuple[str, ...]:
    if isinstance(event_types, str):
        raise ValueError("Outbox claim event types must be an explicit sequence")
    normalized = _normalize_event_types(event_types)
    if not normalized or any(not event_type.strip() for event_type in normalized):
        raise ValueError("Outbox claim requires at least one explicit event type")
    return normalized


__all__ = ["OutboxEventClaim", "OutboxRepository"]
