from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from loguru import logger
from neo4j import AsyncTransaction
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.settings import Settings
from artifex.graph.projection import JobGraphProjection
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.outbox import OutboxEvent, OutboxEventType
from artifex.storage.neo4j import Neo4jSessionFactory
from artifex.storage.neo4j.graph import Neo4jGraphRepository
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.graph_projection import (
    GraphProjectionNotFoundError,
    GraphProjectionNotPublishedError,
    GraphProjectionRepository,
)
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)


OutboxRepositoryFactory = Callable[[AsyncSession], OutboxRepository]
GraphProjectionRepositoryFactory = Callable[
    [AsyncSession], GraphProjectionRepository
]
Neo4jGraphRepositoryFactory = Callable[[AsyncTransaction], Neo4jGraphRepository]

_GRAPH_SYNC_EVENT_TYPES = (
    OutboxEventType.JOB_PUBLISHED,
    OutboxEventType.JOB_ARCHIVED,
    OutboxEventType.SKILL_PUBLISHED,
    OutboxEventType.SKILL_ARCHIVED,
    OutboxEventType.SKILL_MERGED,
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
        graph_repository_factory: Neo4jGraphRepositoryFactory = (
            Neo4jGraphRepository
        ),
    ) -> None:
        self._postgres_session_factory = postgres_session_factory
        self._neo4j_session_factory = neo4j_session_factory
        self._poll_interval = settings.graph_sync_poll_interval_seconds
        self._max_retries = settings.graph_sync_max_retries
        self._retry_base = settings.graph_sync_retry_base_seconds
        self._retry_max = settings.graph_sync_retry_max_seconds
        self._outbox_repository_factory = outbox_repository_factory
        self._projection_repository_factory = projection_repository_factory
        self._graph_repository_factory = graph_repository_factory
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
                    await self._wait_for_next_poll()
        finally:
            logger.info("Graph sync worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def run_once(self) -> bool:
        async with self._postgres_session_factory() as session:
            set_workspace_scope_bypass(session)
            outbox_repository = self._outbox_repository_factory(session)
            event = await outbox_repository.claim_next_event(
                event_types=_GRAPH_SYNC_EVENT_TYPES
            )
            if event is None:
                return False
            workspace_id = event.workspace_id or DEFAULT_WORKSPACE_ID
            set_workspace_scope(session, workspace_id)

            try:
                await self._process_event(event, session, workspace_id)
            except asyncio.CancelledError:
                await session.rollback()
                raise
            except Exception as error:
                retry_delay = self._retry_delay(event.retry_count)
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
                outbox_repository.mark_retry_or_failed(
                    event,
                    error=error,
                    max_retries=max_retries,
                    retry_delay=retry_delay,
                )
                await session.commit()
                logger.warning(
                    "Graph sync event failed: event_id={}, event_type={}, "
                    "retry_count={}, status={}, error={}",
                    event.event_id,
                    event.event_type,
                    event.retry_count,
                    event.status,
                    error,
                )
            else:
                outbox_repository.mark_processed(event)
                await session.commit()
                logger.info(
                    "Graph sync event processed: event_id={}, event_type={}",
                    event.event_id,
                    event.event_type,
                )
            return True

    async def _process_event(
        self,
        event: OutboxEvent,
        postgres_session: AsyncSession,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
    ) -> None:
        projection_repository = self._projection_repository_factory(
            postgres_session
        )
        if event.event_type == OutboxEventType.JOB_PUBLISHED.value:
            job_version_id = _required_string(
                event.payload,
                "job_version_id",
            )
            if (
                event.aggregate_type != "job_version"
                or event.aggregate_id != job_version_id
            ):
                raise NonRetryableGraphSyncError(
                    "job.published event aggregate does not match its payload"
                )
            projection = (
                await projection_repository.get_published_job_projection(
                    job_version_id
                )
            )
            await self._replace_job_projections(
                (projection,),
                workspace_id=workspace_id,
            )
            return

        if event.event_type == OutboxEventType.JOB_ARCHIVED.value:
            job_id = _required_string(event.payload, "job_id")
            _required_string(event.payload, "job_version_id")
            if event.aggregate_type != "job" or event.aggregate_id != job_id:
                raise NonRetryableGraphSyncError(
                    "job.archived event aggregate does not match its payload"
                )
            await self._delete_job_projection(
                job_id,
                workspace_id=workspace_id,
            )
            return

        if event.event_type == OutboxEventType.SKILL_PUBLISHED.value:
            skill_id = _required_string(event.payload, "skill_id")
            if (
                event.aggregate_type != "skill"
                or event.aggregate_id != skill_id
            ):
                raise NonRetryableGraphSyncError(
                    "skill.published event aggregate does not match its payload"
                )
            projections = await self._published_skill_projections(
                projection_repository,
                skill_id,
            )
            await self._replace_job_projections(
                projections,
                workspace_id=workspace_id,
            )
            return

        if event.event_type == OutboxEventType.SKILL_ARCHIVED.value:
            skill_id = _required_string(event.payload, "skill_id")
            if (
                event.aggregate_type != "skill"
                or event.aggregate_id != skill_id
            ):
                raise NonRetryableGraphSyncError(
                    "skill.archived event aggregate does not match its payload"
                )
            projections = await self._published_skill_projections(
                projection_repository,
                skill_id,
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
            projections = await self._published_skill_projections(
                projection_repository,
                target_skill_id,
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

    @staticmethod
    async def _published_skill_projections(
        repository: GraphProjectionRepository,
        skill_id: str,
    ) -> tuple[JobGraphProjection, ...]:
        version_ids = await repository.list_published_job_version_ids_for_skill(
            skill_id
        )
        projections: list[JobGraphProjection] = []
        for version_id in version_ids:
            projections.append(
                await repository.get_published_job_projection(version_id)
            )
        return tuple(projections)

    async def _replace_job_projections(
        self,
        projections: tuple[JobGraphProjection, ...],
        *,
        merged_skill_ids: list[str] | None = None,
        workspace_id: str,
    ) -> None:
        async def write(transaction: AsyncTransaction) -> None:
            graph_repository = self._graph_repository_factory(transaction)
            for projection in projections:
                await graph_repository.replace_job_projection(projection)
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
        *,
        workspace_id: str,
    ) -> None:
        async def write(transaction: AsyncTransaction) -> None:
            graph_repository = self._graph_repository_factory(transaction)
            await graph_repository.delete_job_projection(
                job_id,
                workspace_id=workspace_id,
            )

        async with self._neo4j_session_factory() as session:
            await session.execute_write(write)

    def _retry_delay(self, retry_count: int) -> timedelta:
        seconds = min(self._retry_base * (2**retry_count), self._retry_max)
        return timedelta(seconds=seconds)

    async def _wait_for_next_poll(self) -> None:
        try:
            await asyncio.wait_for(
                self._stop_event.wait(),
                timeout=self._poll_interval,
            )
        except TimeoutError:
            pass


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
