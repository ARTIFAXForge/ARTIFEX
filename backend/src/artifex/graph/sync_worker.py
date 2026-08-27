from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
import os
import socket
from typing import Any
from uuid import uuid4

from loguru import logger
from neo4j import AsyncTransaction
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.async_wait import cancel_and_wait, wait_for_event
from artifex.core.retry import capped_exponential_backoff
from artifex.core.settings import Settings
from artifex.graph.projection import JobGraphProjection
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.outbox import OutboxEventType
from artifex.storage.neo4j import Neo4jSessionFactory
from artifex.storage.neo4j.graph import Neo4jGraphRepository
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.graph_projection import (
    GraphProjectionNotFoundError,
    GraphProjectionNotPublishedError,
    GraphProjectionRepository,
)
from artifex.storage.postgres.outbox import OutboxEventClaim, OutboxRepository
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)


OutboxRepositoryFactory = Callable[[AsyncSession], OutboxRepository]
GraphProjectionRepositoryFactory = Callable[[AsyncSession], GraphProjectionRepository]
Neo4jGraphRepositoryFactory = Callable[[AsyncTransaction], Neo4jGraphRepository]

_GRAPH_SYNC_EVENT_TYPES = (
    OutboxEventType.JOB_PUBLISHED,
    OutboxEventType.JOB_ARCHIVED,
    OutboxEventType.SKILL_PUBLISHED,
    OutboxEventType.SKILL_ARCHIVED,
    OutboxEventType.SKILL_MERGED,
    # Extraction revisions are consumed here only as a diagnostic outbox
    # record.  Neo4j writes are performed by GraphProjectionWorker from the
    # coalescing desired-state table, never once per revision event.
    OutboxEventType.EXTRACTION_REVISION_CHANGED,
)


class NonRetryableGraphSyncError(ValueError):
    pass


class GraphSyncWorker:
    """Project committed PostgreSQL outbox events into Neo4j."""

    def __init__(
        self,
        postgres_session_factory: AsyncSessionFactory,
        neo4j_session_factory: Neo4jSessionFactory,
        settings: Settings,
        *,
        outbox_repository_factory: OutboxRepositoryFactory = OutboxRepository,
        projection_repository_factory: GraphProjectionRepositoryFactory = (
            GraphProjectionRepository
        ),
        graph_repository_factory: Neo4jGraphRepositoryFactory = (Neo4jGraphRepository),
        worker_id: str | None = None,
    ) -> None:
        self._postgres_session_factory = postgres_session_factory
        self._neo4j_session_factory = neo4j_session_factory
        self._poll_interval = settings.graph_sync_poll_interval_seconds
        self._lease_duration = timedelta(seconds=settings.graph_sync_lease_seconds)
        self._lease_renew_interval = settings.graph_sync_lease_renew_interval_seconds
        self._max_retries = settings.graph_sync_max_retries
        self._retry_base = settings.graph_sync_retry_base_seconds
        self._retry_max = settings.graph_sync_retry_max_seconds
        self._outbox_repository_factory = outbox_repository_factory
        self._projection_repository_factory = projection_repository_factory
        self._graph_repository_factory = graph_repository_factory
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:graph:{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()

    async def run(self) -> None:
        logger.info("Graph sync worker started")
        try:
            while not self._stop_event.is_set():
                try:
                    processed_event = await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Graph sync worker iteration failed")
                    processed_event = False

                if not processed_event:
                    await wait_for_event(
                        self._stop_event,
                        timeout=self._poll_interval,
                    )
        finally:
            logger.info("Graph sync worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def run_once(self) -> bool:
        claim = await self._claim_next_event()
        if claim is None:
            return False
        if claim.reclaimed:
            logger.warning(
                "Graph sync event lease reclaimed: event_id={}, worker_id={}, "
                "attempt_count={}",
                claim.event_id,
                self._worker_id,
                claim.attempt_count,
            )

        lease_lost = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._maintain_event_lease(claim, lease_lost),
            name=f"artifex-graph-sync-lease-{claim.event_id}",
        )
        processing = asyncio.create_task(
            self._process_event(claim),
            name=f"artifex-graph-sync-work-{claim.event_id}",
        )
        lost_waiter = asyncio.create_task(lease_lost.wait())
        try:
            done, _ = await asyncio.wait(
                (processing, lost_waiter),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if lost_waiter in done and lease_lost.is_set() and not processing.done():
                await _cancel_task(processing)
                await _cancel_task(heartbeat)
                await _cancel_task(lost_waiter)
                logger.warning(
                    "Graph sync work cancelled after lease ownership changed: "
                    "event_id={}, worker_id={}, attempt_count={}",
                    claim.event_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return True
            await processing
        except asyncio.CancelledError:
            await _cancel_task(processing)
            await _cancel_task(heartbeat)
            await _cancel_task(lost_waiter)
            await self._shield_cleanup(self._release_claim(claim))
            raise
        except Exception as error:
            await _cancel_task(processing)
            await _cancel_task(heartbeat)
            await _cancel_task(lost_waiter)
            finalized = await self._record_failure(claim, error)
            if finalized is None:
                logger.warning(
                    "Graph sync failure ignored after lease ownership changed: "
                    "event_id={}, worker_id={}, attempt_count={}, error={}",
                    claim.event_id,
                    self._worker_id,
                    claim.attempt_count,
                    error,
                )
            else:
                retry_count, event_status = finalized
                logger.warning(
                    "Graph sync event failed: event_id={}, event_type={}, "
                    "retry_count={}, status={}, error={}",
                    claim.event_id,
                    claim.event_type,
                    retry_count,
                    event_status,
                    error,
                )
        else:
            await _cancel_task(heartbeat)
            await _cancel_task(lost_waiter)
            processed = await self._mark_processed(claim)
            if processed:
                logger.info(
                    "Graph sync event processed: event_id={}, event_type={}",
                    claim.event_id,
                    claim.event_type,
                )
            else:
                logger.warning(
                    "Graph sync success not recorded after lease ownership changed: "
                    "event_id={}, worker_id={}, attempt_count={}",
                    claim.event_id,
                    self._worker_id,
                    claim.attempt_count,
                )
        return True

    async def _claim_next_event(self) -> OutboxEventClaim | None:
        async with self._postgres_session_factory() as session:
            set_workspace_scope_bypass(session)
            outbox_repository = self._outbox_repository_factory(session)
            try:
                claim = await outbox_repository.claim_next_event_with_lease(
                    event_types=_GRAPH_SYNC_EVENT_TYPES,
                    worker_id=self._worker_id,
                    lease_duration=self._lease_duration,
                    now=datetime.now(UTC),
                    enforce_aggregate_order=True,
                )
                if claim is None:
                    await session.rollback()
                    return None
                await session.commit()
                return claim
            except BaseException:
                await session.rollback()
                raise

    async def _process_event(
        self,
        event: OutboxEventClaim,
    ) -> None:
        workspace_id = event.workspace_id or DEFAULT_WORKSPACE_ID
        if event.event_type == OutboxEventType.EXTRACTION_REVISION_CHANGED.value:
            job_id = _required_string(event.payload, "job_id")
            revision_id = _required_string(event.payload, "revision_id")
            if event.aggregate_type != "job" or event.aggregate_id != job_id:
                raise NonRetryableGraphSyncError(
                    "extraction.revision.changed event aggregate does not match "
                    "its payload"
                )
            if not revision_id:
                raise NonRetryableGraphSyncError(
                    "extraction.revision.changed event revision_id is empty"
                )
            # The event proves that the desired-state row was updated in the
            # same PostgreSQL transaction.  Do not load or write Neo4j here;
            # the projection worker coalesces successive revisions.
            return

        if event.event_type == OutboxEventType.JOB_PUBLISHED.value:
            job_id = _required_string(event.payload, "job_id")
            job_version_id = _required_string(
                event.payload,
                "job_version_id",
            )
            if event.aggregate_type != "job" or event.aggregate_id != job_id:
                raise NonRetryableGraphSyncError(
                    "job.published event aggregate does not match its payload"
                )
            projection = await self._load_published_job_projection(
                job_version_id,
                workspace_id=workspace_id,
            )
            await self._replace_job_projections(
                (projection,),
                workspace_id=workspace_id,
            )
            return

        if event.event_type == OutboxEventType.JOB_ARCHIVED.value:
            job_id = _required_string(event.payload, "job_id")
            job_version_id = _required_string(event.payload, "job_version_id")
            if event.aggregate_type != "job" or event.aggregate_id != job_id:
                raise NonRetryableGraphSyncError(
                    "job.archived event aggregate does not match its payload"
                )
            await self._delete_job_projection(
                job_id,
                job_version_id,
                workspace_id=workspace_id,
            )
            return

        if event.event_type == OutboxEventType.SKILL_PUBLISHED.value:
            skill_id = _required_string(event.payload, "skill_id")
            if event.aggregate_type != "skill" or event.aggregate_id != skill_id:
                raise NonRetryableGraphSyncError(
                    "skill.published event aggregate does not match its payload"
                )
            projections = await self._load_published_skill_projections(
                skill_id,
                workspace_id=workspace_id,
            )
            await self._replace_job_projections(
                projections,
                workspace_id=workspace_id,
            )
            return

        if event.event_type == OutboxEventType.SKILL_ARCHIVED.value:
            skill_id = _required_string(event.payload, "skill_id")
            if event.aggregate_type != "skill" or event.aggregate_id != skill_id:
                raise NonRetryableGraphSyncError(
                    "skill.archived event aggregate does not match its payload"
                )
            projections = await self._load_published_skill_projections(
                skill_id,
                workspace_id=workspace_id,
            )
            await self._replace_job_projections(
                projections,
                workspace_id=workspace_id,
            )
            return

        if event.event_type == OutboxEventType.SKILL_MERGED.value:
            target_skill_id = _required_string(
                event.payload,
                "target_skill_id",
            )
            merged_skill_ids = _required_string_list(
                event.payload,
                "merged_skill_ids",
            )
            if (
                event.aggregate_type != "skill"
                or event.aggregate_id != target_skill_id
                or target_skill_id in merged_skill_ids
            ):
                raise NonRetryableGraphSyncError(
                    "skill.merged event aggregate does not match its payload"
                )
            projections = await self._load_published_skill_projections(
                target_skill_id,
                workspace_id=workspace_id,
            )
            await self._replace_job_projections(
                projections,
                merged_skill_ids=merged_skill_ids,
                workspace_id=workspace_id,
            )
            return

        raise NonRetryableGraphSyncError(
            f"Unsupported graph sync event type: {event.event_type}"
        )

    async def _load_published_job_projection(
        self,
        job_version_id: str,
        *,
        workspace_id: str,
    ) -> JobGraphProjection:
        async with self._postgres_session_factory() as session:
            set_workspace_scope(session, workspace_id)
            try:
                return await self._projection_repository_factory(
                    session
                ).get_published_job_projection(job_version_id)
            finally:
                await session.rollback()

    async def _load_published_skill_projections(
        self,
        skill_id: str,
        *,
        workspace_id: str,
    ) -> tuple[JobGraphProjection, ...]:
        async with self._postgres_session_factory() as session:
            set_workspace_scope(session, workspace_id)
            try:
                repository = self._projection_repository_factory(session)
                version_ids = await repository.list_published_job_version_ids_for_skill(
                    skill_id
                )
                return await repository.get_published_job_projections(version_ids)
            finally:
                await session.rollback()

    async def _mark_processed(self, claim: OutboxEventClaim) -> bool:
        async with self._postgres_session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            repository = self._outbox_repository_factory(session)
            try:
                event = await repository.lock_active_claim(
                    event_id=claim.event_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                    now=datetime.now(UTC),
                )
                if event is None:
                    await session.rollback()
                    return False
                repository.mark_processed(event)
                await session.commit()
                return True
            except BaseException:
                await session.rollback()
                raise

    async def _record_failure(
        self,
        claim: OutboxEventClaim,
        error: BaseException,
    ) -> tuple[int, str] | None:
        async with self._postgres_session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            repository = self._outbox_repository_factory(session)
            try:
                event = await repository.lock_active_claim(
                    event_id=claim.event_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                    now=datetime.now(UTC),
                )
                if event is None:
                    await session.rollback()
                    return None
                max_retries = (
                    1
                    if isinstance(
                        error,
                        (
                            NonRetryableGraphSyncError,
                            GraphProjectionNotFoundError,
                            GraphProjectionNotPublishedError,
                        ),
                    )
                    else self._max_retries
                )
                repository.mark_retry_or_failed(
                    event,
                    error=error,
                    max_retries=max_retries,
                    retry_delay=capped_exponential_backoff(
                        base_seconds=self._retry_base,
                        maximum_seconds=self._retry_max,
                        retry_count=event.retry_count,
                    ),
                )
                result = (event.retry_count, event.status)
                await session.commit()
                return result
            except BaseException:
                await session.rollback()
                raise

    async def _release_claim(self, claim: OutboxEventClaim) -> None:
        async with self._postgres_session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            repository = self._outbox_repository_factory(session)
            try:
                released = await repository.release_claim(
                    event_id=claim.event_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise
        logger.info(
            "Graph sync cancellation cleanup: event_id={}, worker_id={}, "
            "attempt_count={}, released={}",
            claim.event_id,
            self._worker_id,
            claim.attempt_count,
            released,
        )

    async def _maintain_event_lease(
        self,
        claim: OutboxEventClaim,
        lease_lost: asyncio.Event,
    ) -> None:
        while True:
            await asyncio.sleep(self._lease_renew_interval)
            try:
                async with self._postgres_session_factory() as session:
                    set_workspace_scope(session, claim.workspace_id)
                    repository = self._outbox_repository_factory(session)
                    now = datetime.now(UTC)
                    renewed = await repository.renew_claim(
                        event_id=claim.event_id,
                        worker_id=self._worker_id,
                        attempt_count=claim.attempt_count,
                        now=now,
                        locked_until=now + self._lease_duration,
                    )
                    await session.commit()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.error(
                    "Graph sync lease renewal failed: event_id={}, worker_id={}, "
                    "attempt_count={}, error_type={}",
                    claim.event_id,
                    self._worker_id,
                    claim.attempt_count,
                    type(error).__name__,
                )
                continue
            if not renewed:
                lease_lost.set()
                logger.warning(
                    "Graph sync lease ownership lost: event_id={}, worker_id={}, "
                    "attempt_count={}",
                    claim.event_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return

    @staticmethod
    async def _shield_cleanup(cleanup: Any) -> None:
        with suppress(TimeoutError):
            await asyncio.shield(asyncio.wait_for(cleanup, timeout=5))

    async def _replace_job_projections(
        self,
        projections: tuple[JobGraphProjection, ...],
        *,
        merged_skill_ids: list[str] | None = None,
        workspace_id: str,
    ) -> None:
        async def write(transaction: AsyncTransaction) -> None:
            graph_repository = self._graph_repository_factory(transaction)
            await graph_repository.replace_job_projections_batch(projections)
            if merged_skill_ids:
                await graph_repository.delete_merged_skills(
                    merged_skill_ids,
                    workspace_id=workspace_id,
                )

        async with self._neo4j_session_factory() as session:
            await session.execute_write(write)

    async def _delete_job_projection(
        self,
        job_id: str,
        job_version_id: str,
        *,
        workspace_id: str,
    ) -> None:
        async def write(transaction: AsyncTransaction) -> None:
            graph_repository = self._graph_repository_factory(transaction)
            await graph_repository.delete_job_projection(
                job_id,
                job_version_id,
                workspace_id=workspace_id,
            )

        async with self._neo4j_session_factory() as session:
            await session.execute_write(write)


async def _cancel_task(task: asyncio.Task[Any]) -> None:
    if task.done():
        with suppress(asyncio.CancelledError, Exception):
            task.result()
        return
    await cancel_and_wait(task)


def _required_string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        raise NonRetryableGraphSyncError(
            f"Graph sync event payload requires non-empty {key}"
        )
    return value


def _required_string_list(payload: dict[str, Any], key: str) -> list[str]:
    value = payload.get(key)
    if (
        not isinstance(value, list)
        or not value
        or any(not isinstance(item, str) or not item for item in value)
        or len(value) != len(set(value))
    ):
        raise NonRetryableGraphSyncError(
            f"Graph sync event payload requires unique non-empty strings in {key}"
        )
    return value


__all__ = ["GraphSyncWorker", "NonRetryableGraphSyncError"]
