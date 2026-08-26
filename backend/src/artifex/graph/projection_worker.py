from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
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
from artifex.storage.neo4j import Neo4jSessionFactory
from artifex.storage.neo4j.graph import Neo4jGraphRepository
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.extractions import (
    ExtractionRepository,
    GraphProjectionStateClaim,
)
from artifex.storage.postgres.graph_projection import GraphProjectionRepository
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)


ProjectionRepositoryFactory = Callable[[AsyncSession], GraphProjectionRepository]
GraphRepositoryFactory = Callable[[AsyncTransaction], Neo4jGraphRepository]


@dataclass(frozen=True, slots=True)
class _LoadedProjection:
    claim: GraphProjectionStateClaim
    projection: JobGraphProjection | None
    error: BaseException | None = None


class GraphProjectionWorker:
    """Coalescing, batch, desired-state projection worker for extraction revisions."""

    def __init__(
        self,
        postgres_session_factory: AsyncSessionFactory,
        neo4j_session_factory: Neo4jSessionFactory,
        settings: Settings,
        *,
        projection_repository_factory: ProjectionRepositoryFactory = (
            GraphProjectionRepository
        ),
        graph_repository_factory: GraphRepositoryFactory = Neo4jGraphRepository,
        worker_id: str | None = None,
    ) -> None:
        self._postgres_session_factory = postgres_session_factory
        self._neo4j_session_factory = neo4j_session_factory
        self._poll_interval = settings.graph_projection_poll_interval_seconds
        self._batch_size = settings.graph_projection_batch_size
        self._lease_duration = timedelta(seconds=settings.graph_sync_lease_seconds)
        self._lease_renew_interval = settings.graph_sync_lease_renew_interval_seconds
        self._max_retries = settings.graph_sync_max_retries
        self._retry_base = settings.graph_sync_retry_base_seconds
        self._retry_max = settings.graph_sync_retry_max_seconds
        self._projection_repository_factory = projection_repository_factory
        self._graph_repository_factory = graph_repository_factory
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:projection:{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()
        self._metrics: dict[str, int] = {
            "claimed": 0,
            "batches": 0,
            "succeeded": 0,
            "failed": 0,
            "lease_reclaimed": 0,
        }

    @property
    def metrics(self) -> dict[str, int]:
        return dict(self._metrics)

    async def run(self) -> None:
        logger.info(
            "Graph projection worker started: worker_id={}, batch_size={}",
            self._worker_id,
            self._batch_size,
        )
        try:
            while not self._stop_event.is_set():
                try:
                    processed = await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Graph projection worker iteration failed")
                    processed = False
                if not processed:
                    await wait_for_event(
                        self._stop_event,
                        timeout=self._poll_interval,
                    )
        finally:
            logger.info("Graph projection worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def run_once(self) -> bool:
        claims = await self._claim_states()
        if not claims:
            return False
        self._metrics["claimed"] += len(claims)
        if any(claim.reclaimed for claim in claims):
            self._metrics["lease_reclaimed"] += sum(claim.reclaimed for claim in claims)

        lease_lost = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._maintain_claim_lease(claims, lease_lost),
            name=f"artifex-graph-projection-lease-{self._worker_id}",
        )
        processing = asyncio.create_task(
            self._process_claims(claims),
            name=f"artifex-graph-projection-work-{self._worker_id}",
        )
        lost_waiter = asyncio.create_task(lease_lost.wait())
        try:
            done, _ = await asyncio.wait(
                (processing, lost_waiter),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if lost_waiter in done and lease_lost.is_set() and not processing.done():
                await _cancel_tasks(processing, heartbeat, lost_waiter)
                await self._shield_cleanup(self._release_claims(claims))
                logger.warning(
                    "Graph projection work cancelled after lease ownership changed: "
                    "worker_id={}, batch_size={}",
                    self._worker_id,
                    len(claims),
                )
                return True
            await processing
        except asyncio.CancelledError:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._shield_cleanup(self._release_claims(claims))
            raise
        except Exception as error:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            logger.exception(
                "Graph projection batch failed: worker_id={}, batch_size={}, error_type={}",
                self._worker_id,
                len(claims),
                type(error).__name__,
            )
            await self._record_batch_failure(claims, error)
        else:
            await _cancel_tasks(heartbeat, lost_waiter)
        return True

    async def _process_claims(
        self,
        claims: tuple[GraphProjectionStateClaim, ...],
    ) -> None:
        loaded = await self._load_projections(claims)
        writable = tuple(item for item in loaded if item.projection is not None)
        if writable:
            await self._write_batch(
                tuple(item.projection for item in writable if item.projection)
            )
            self._metrics["batches"] += 1
        await self._finalize(loaded)

    async def _claim_states(self) -> tuple[GraphProjectionStateClaim, ...]:
        async with self._postgres_session_factory() as session:
            set_workspace_scope_bypass(session)
            repository = ExtractionRepository(session)
            try:
                await repository.fail_exhausted_graph_projection_states(
                    max_retries=self._max_retries,
                    now=datetime.now(UTC),
                )
                claims = await repository.claim_graph_projection_states(
                    limit=self._batch_size,
                    worker_id=self._worker_id,
                    lease_duration=self._lease_duration,
                    now=datetime.now(UTC),
                )
                await session.commit()
                return claims
            except BaseException:
                await session.rollback()
                raise

    async def _load_projections(
        self,
        claims: tuple[GraphProjectionStateClaim, ...],
    ) -> tuple[_LoadedProjection, ...]:
        grouped: dict[str, list[GraphProjectionStateClaim]] = defaultdict(list)
        for claim in claims:
            grouped[claim.workspace_id or DEFAULT_WORKSPACE_ID].append(claim)

        loaded_by_state_id: dict[str, _LoadedProjection] = {}
        for workspace_id, workspace_claims in grouped.items():
            try:
                async with self._postgres_session_factory() as session:
                    set_workspace_scope(session, workspace_id)
                    try:
                        projections = await self._projection_repository_factory(
                            session
                        ).get_current_job_projections(
                            tuple(claim.resource_id for claim in workspace_claims)
                        )
                    finally:
                        await session.rollback()
                projection_by_job_id = {
                    projection.job_id: projection for projection in projections
                }
                for claim in workspace_claims:
                    loaded_by_state_id[claim.state_id] = _LoadedProjection(
                        claim,
                        projection_by_job_id[claim.resource_id],
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                for claim in workspace_claims:
                    loaded_by_state_id[
                        claim.state_id
                    ] = await self._load_projection_individually(claim)
        return tuple(loaded_by_state_id[claim.state_id] for claim in claims)

    async def _load_projection_individually(
        self,
        claim: GraphProjectionStateClaim,
    ) -> _LoadedProjection:
        workspace_id = claim.workspace_id or DEFAULT_WORKSPACE_ID
        try:
            async with self._postgres_session_factory() as session:
                set_workspace_scope(session, workspace_id)
                try:
                    projection = await self._projection_repository_factory(
                        session
                    ).get_current_job_projection(claim.resource_id)
                finally:
                    await session.rollback()
            return _LoadedProjection(claim, projection)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            return _LoadedProjection(claim, None, error)

    async def _write_batch(
        self,
        projections: tuple[JobGraphProjection, ...],
    ) -> None:
        async def write(transaction: AsyncTransaction) -> None:
            repository = self._graph_repository_factory(transaction)
            await repository.replace_job_projections_batch(projections)

        async with self._neo4j_session_factory() as session:
            await session.execute_write(write)

    async def _finalize(self, loaded: tuple[_LoadedProjection, ...]) -> None:
        now = datetime.now(UTC)
        grouped: dict[str, list[_LoadedProjection]] = defaultdict(list)
        for item in loaded:
            grouped[item.claim.workspace_id or DEFAULT_WORKSPACE_ID].append(item)

        for workspace_id, items in grouped.items():
            async with self._postgres_session_factory() as session:
                set_workspace_scope(session, workspace_id)
                repository = ExtractionRepository(session)
                try:
                    failures: list[
                        tuple[GraphProjectionStateClaim, BaseException, datetime]
                    ] = []
                    completions: list[tuple[GraphProjectionStateClaim, int | None]] = []
                    for item in items:
                        if item.error is not None:
                            failures.append(
                                (
                                    item.claim,
                                    item.error,
                                    now
                                    + capped_exponential_backoff(
                                        base_seconds=self._retry_base,
                                        maximum_seconds=self._retry_max,
                                        retry_count=item.claim.retry_count,
                                    ),
                                )
                            )
                            continue
                        completions.append(
                            (
                                item.claim,
                                item.projection.projection_revision
                                if item.projection is not None
                                else None,
                            )
                        )
                    self._metrics[
                        "failed"
                    ] += await repository.mark_graph_projection_failures(
                        tuple(failures),
                        max_retries=self._max_retries,
                        now=now,
                    )
                    self._metrics[
                        "succeeded"
                    ] += await repository.mark_graph_projections_synced(
                        tuple(completions),
                        now=now,
                    )
                    await session.commit()
                except BaseException:
                    await session.rollback()
                    raise

    async def _record_batch_failure(
        self,
        claims: tuple[GraphProjectionStateClaim, ...],
        error: BaseException,
    ) -> None:
        now = datetime.now(UTC)
        grouped: dict[str, list[GraphProjectionStateClaim]] = defaultdict(list)
        for claim in claims:
            grouped[claim.workspace_id or DEFAULT_WORKSPACE_ID].append(claim)
        for workspace_id, workspace_claims in grouped.items():
            async with self._postgres_session_factory() as session:
                set_workspace_scope(session, workspace_id)
                repository = ExtractionRepository(session)
                try:
                    self._metrics[
                        "failed"
                    ] += await repository.mark_graph_projection_failures(
                        tuple(
                            (
                                claim,
                                error,
                                now
                                + capped_exponential_backoff(
                                    base_seconds=self._retry_base,
                                    maximum_seconds=self._retry_max,
                                    retry_count=claim.retry_count,
                                ),
                            )
                            for claim in workspace_claims
                        ),
                        max_retries=self._max_retries,
                        now=now,
                    )
                    await session.commit()
                except BaseException:
                    await session.rollback()
                    raise

    async def _release_claims(
        self,
        claims: tuple[GraphProjectionStateClaim, ...],
    ) -> None:
        grouped: dict[str, list[GraphProjectionStateClaim]] = defaultdict(list)
        for claim in claims:
            grouped[claim.workspace_id or DEFAULT_WORKSPACE_ID].append(claim)
        for workspace_id, workspace_claims in grouped.items():
            async with self._postgres_session_factory() as session:
                set_workspace_scope(session, workspace_id)
                repository = ExtractionRepository(session)
                try:
                    await repository.release_graph_projection_claims(
                        tuple(workspace_claims)
                    )
                    await session.commit()
                except BaseException:
                    await session.rollback()
                    raise

    async def _maintain_claim_lease(
        self,
        claims: tuple[GraphProjectionStateClaim, ...],
        lease_lost: asyncio.Event,
    ) -> None:
        while True:
            await asyncio.sleep(self._lease_renew_interval)
            async with self._postgres_session_factory() as session:
                set_workspace_scope_bypass(session)
                repository = ExtractionRepository(session)
                try:
                    renewed = await repository.renew_graph_projection_claims(
                        claims,
                        locked_until=datetime.now(UTC) + self._lease_duration,
                    )
                    await session.commit()
                except asyncio.CancelledError:
                    await session.rollback()
                    raise
                except Exception:
                    await session.rollback()
                    logger.exception(
                        "Graph projection lease renewal failed: worker_id={}, "
                        "batch_size={}",
                        self._worker_id,
                        len(claims),
                    )
                    continue
            if renewed != len(claims):
                lease_lost.set()
                logger.warning(
                    "Graph projection lease ownership changed: worker_id={}, "
                    "claimed={}, renewed={}",
                    self._worker_id,
                    len(claims),
                    renewed,
                )
                return

    @staticmethod
    async def _shield_cleanup(cleanup: Any) -> None:
        with suppress(TimeoutError):
            await asyncio.shield(asyncio.wait_for(cleanup, timeout=5))


async def _cancel_tasks(*tasks: asyncio.Task[Any]) -> None:
    for task in tasks:
        if task.done():
            if not task.cancelled():
                task.exception()
            continue
        await cancel_and_wait(task)


__all__ = ["GraphProjectionWorker"]
