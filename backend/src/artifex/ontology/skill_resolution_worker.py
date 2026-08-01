from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.settings import Settings
from artifex.models.outbox import OutboxEvent, OutboxEventType
from artifex.ontology.skill_resolution_runner import (
    SkillResolutionRunResult,
    execute_resolution_run,
)
from artifex.ontology.skill_resolver import JointOpenWorldSkillResolver
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.skill_resolution import SkillResolutionRepository


OutboxRepositoryFactory = Callable[[AsyncSession], OutboxRepository]
SkillResolutionRepositoryFactory = Callable[[AsyncSession], SkillResolutionRepository]
ImportTaskRepositoryFactory = Callable[[AsyncSession], ImportTaskRepository]


class SkillResolutionRunFailedError(RuntimeError):
    """A resolution run completed with one or more failed clusters."""


class InvalidSkillResolutionRequestError(ValueError):
    """A resolution Outbox event is not backed by a terminal import task."""


class SkillResolutionWorker:
    """Coalesce durable requests into globally single-flight resolution runs."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
        *,
        resolver: JointOpenWorldSkillResolver | None = None,
        outbox_repository_factory: OutboxRepositoryFactory = OutboxRepository,
        resolution_repository_factory: SkillResolutionRepositoryFactory = (
            SkillResolutionRepository
        ),
        import_task_repository_factory: ImportTaskRepositoryFactory = (
            ImportTaskRepository
        ),
    ) -> None:
        self._session_factory = session_factory
        self._resolver = resolver or JointOpenWorldSkillResolver()
        self._poll_interval = settings.skill_resolution_poll_interval_seconds
        self._event_batch_size = settings.skill_resolution_event_batch_size
        self._max_retries = settings.skill_resolution_max_retries
        self._retry_base = settings.skill_resolution_retry_base_seconds
        self._retry_max = settings.skill_resolution_retry_max_seconds
        self._outbox_repository_factory = outbox_repository_factory
        self._resolution_repository_factory = resolution_repository_factory
        self._import_task_repository_factory = import_task_repository_factory
        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()
        self._run_lock = asyncio.Lock()

    def notify(self) -> None:
        """Wake the local worker; PostgreSQL Outbox remains the durable signal."""
        self._wake_event.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()

    async def run(self) -> None:
        logger.info(
            "Skill resolution worker started: batch_size={}",
            self._event_batch_size,
        )
        try:
            while not self._stop_event.is_set():
                try:
                    processed = await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Skill resolution worker iteration failed")
                    processed = False

                if not processed and not self._stop_event.is_set():
                    await self._wait_for_work()
        finally:
            logger.info("Skill resolution worker stopped")

    async def run_once(self) -> bool:
        """Process one coalesced request batch while holding the global run lock."""
        async with self._run_lock:
            return await self._run_once_locked()

    async def _run_once_locked(self) -> bool:
        async with self._session_factory() as control_session:
            resolution_repository = self._resolution_repository_factory(control_session)
            outbox_repository = self._outbox_repository_factory(control_session)
            try:
                if not await resolution_repository.try_lock_run():
                    await control_session.rollback()
                    return False

                events = await outbox_repository.claim_events(
                    event_types=(OutboxEventType.SKILL_RESOLUTION_REQUESTED,),
                    limit=self._event_batch_size,
                    now=datetime.now(UTC),
                )
                if not events:
                    await control_session.rollback()
                    return False
                events = await self._validate_requests(
                    control_session,
                    outbox_repository,
                    events,
                )
                if not events:
                    await control_session.commit()
                    return True

                try:
                    result = await execute_resolution_run(
                        self._session_factory,
                        self._resolver,
                        apply=True,
                    )
                except Exception as error:
                    await self._record_failure(
                        control_session,
                        outbox_repository,
                        events,
                        error,
                    )
                    logger.exception(
                        "Skill resolution run failed: request_count={}",
                        len(events),
                    )
                    return True

                if result.failed_count:
                    error = SkillResolutionRunFailedError(
                        "技能解析运行包含失败簇："
                        f"failed_count={result.failed_count}, "
                        f"fatal={result.fatal_failure}"
                    )
                    await self._record_failure(
                        control_session,
                        outbox_repository,
                        events,
                        error,
                    )
                    logger.warning(
                        "Skill resolution run completed with failures: "
                        "request_count={}, failed_count={}, fatal={}",
                        len(events),
                        result.failed_count,
                        result.fatal_failure,
                    )
                    return True

                self._mark_processed(outbox_repository, events)
                await control_session.commit()
                self._log_success(result, len(events))
                return True
            except asyncio.CancelledError:
                await control_session.rollback()
                raise
            except Exception:
                await control_session.rollback()
                raise

    async def _record_failure(
        self,
        session: AsyncSession,
        repository: OutboxRepository,
        events: tuple[OutboxEvent, ...],
        error: BaseException,
    ) -> None:
        failed_at = datetime.now(UTC)
        for event in events:
            repository.mark_retry_or_failed(
                event,
                error=error,
                max_retries=self._max_retries,
                retry_delay=self._retry_delay(event.retry_count),
                now=failed_at,
            )
        await session.commit()

    async def _validate_requests(
        self,
        session: AsyncSession,
        repository: OutboxRepository,
        events: tuple[OutboxEvent, ...],
    ) -> tuple[OutboxEvent, ...]:
        candidates: list[tuple[OutboxEvent, str]] = []
        for event in events:
            task_id = (
                event.payload.get("task_id")
                if isinstance(event.payload, Mapping)
                else None
            )
            if (
                not isinstance(task_id, str)
                or not task_id.strip()
                or event.aggregate_type != "import_task"
                or event.aggregate_id != task_id
            ):
                self._reject_request(
                    repository,
                    event,
                    "aggregate does not match a non-empty payload task_id",
                )
                continue
            candidates.append((event, task_id))

        terminal_ids = await self._import_task_repository_factory(
            session
        ).terminal_task_ids([task_id for _, task_id in candidates])
        valid: list[OutboxEvent] = []
        for event, task_id in candidates:
            if task_id not in terminal_ids:
                self._reject_request(
                    repository,
                    event,
                    "referenced import task is missing or not terminal",
                )
                continue
            valid.append(event)
        return tuple(valid)

    @staticmethod
    def _reject_request(
        repository: OutboxRepository,
        event: OutboxEvent,
        reason: str,
    ) -> None:
        error = InvalidSkillResolutionRequestError(reason)
        repository.mark_retry_or_failed(
            event,
            error=error,
            max_retries=1,
            retry_delay=timedelta(0),
        )
        logger.warning(
            "Rejected invalid skill resolution request: event_id={}, reason={}",
            event.event_id,
            reason,
        )

    @staticmethod
    def _mark_processed(
        repository: OutboxRepository,
        events: tuple[OutboxEvent, ...],
    ) -> None:
        processed_at = datetime.now(UTC)
        for event in events:
            repository.mark_processed(event, now=processed_at)

    def _retry_delay(self, retry_count: int) -> timedelta:
        seconds = min(self._retry_base * (2**retry_count), self._retry_max)
        return timedelta(seconds=seconds)

    def _log_success(
        self,
        result: SkillResolutionRunResult,
        request_count: int,
    ) -> None:
        metrics = result.plan.metrics
        logger.info(
            "Skill resolution run completed: requests={}, skills={}, "
            "clusters={}, merged_skills={}",
            request_count,
            metrics.skill_count,
            metrics.merged_cluster_count,
            metrics.merged_skill_count,
        )

    async def _wait_for_work(self) -> None:
        try:
            await asyncio.wait_for(
                self._wake_event.wait(),
                timeout=self._poll_interval,
            )
        except TimeoutError:
            pass
        finally:
            self._wake_event.clear()


__all__ = [
    "InvalidSkillResolutionRequestError",
    "SkillResolutionRunFailedError",
    "SkillResolutionWorker",
]
