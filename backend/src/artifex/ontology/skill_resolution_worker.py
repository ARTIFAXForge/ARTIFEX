from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.settings import Settings
from artifex.core.retry import capped_exponential_backoff
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.outbox import OutboxEvent, OutboxEventType
from artifex.ontology.skill_resolution_runner import (
    SkillResolutionRunResult,
    execute_resolution_run,
)
from artifex.ontology.skill_abstain_reviewer import SkillAbstainReviewer
from artifex.ontology.skill_resolver import JointOpenWorldSkillResolver
from artifex.ontology.skill_semantic_candidates import SkillSemanticCandidateProvider
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.skill_resolution import SkillResolutionRunLock
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)


OutboxRepositoryFactory = Callable[[AsyncSession], OutboxRepository]
ImportTaskRepositoryFactory = Callable[[AsyncSession], ImportTaskRepository]
_LLM_CONTINUATION_PAGE_KEY = "skill_resolution_llm_continuation_page"


@dataclass(frozen=True, slots=True)
class _ClaimedRequestBatch:
    had_events: bool
    event_ids: tuple[str, ...]
    workspace_id: str | None = None
    task_ids: tuple[str, ...] = ()


class SkillResolutionRunFailedError(RuntimeError):
    """A resolution run completed with one or more failed clusters."""


class SkillResolutionLLMReviewFailedError(RuntimeError):
    """One or more bounded LLM review batches need a durable retry."""


class SkillResolutionLLMContinuationLimitError(RuntimeError):
    """A request reached its hard LLM pagination safety boundary."""


class InvalidSkillResolutionRequestError(ValueError):
    """A resolution Outbox event is not backed by a terminal import task."""


class SkillResolutionWorker:
    """Coalesce durable requests into globally single-flight resolution runs."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        settings: Settings,
        run_lock: SkillResolutionRunLock,
        reviewer: SkillAbstainReviewer | None = None,
        semantic_candidate_provider: SkillSemanticCandidateProvider | None = None,
        *,
        resolver: JointOpenWorldSkillResolver | None = None,
        outbox_repository_factory: OutboxRepositoryFactory = OutboxRepository,
        import_task_repository_factory: ImportTaskRepositoryFactory = (
            ImportTaskRepository
        ),
    ) -> None:
        self._session_factory = session_factory
        self._global_run_lock = run_lock
        self._reviewer = reviewer
        self._semantic_candidate_provider = semantic_candidate_provider
        self._semantic_mode = (
            getattr(settings, "skill_resolution_semantic_mode", "off")
            if getattr(settings, "embedding_enabled", False)
            else "off"
        )
        self._resolver = resolver or JointOpenWorldSkillResolver()
        self._poll_interval = settings.skill_resolution_poll_interval_seconds
        self._event_batch_size = settings.skill_resolution_event_batch_size
        self._max_retries = settings.skill_resolution_max_retries
        self._retry_base = settings.skill_resolution_retry_base_seconds
        self._retry_max = settings.skill_resolution_retry_max_seconds
        self._max_continuation_pages = (
            settings.skill_resolution_llm_max_continuation_pages
        )
        self._outbox_repository_factory = outbox_repository_factory
        self._import_task_repository_factory = import_task_repository_factory
        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()
        self._run_lock = asyncio.Lock()
        self._active_workspace_id: str | None = None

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
        async with self._global_run_lock.try_acquire() as lease:
            if lease is None:
                return False

            batch = await self._claim_requests()
            if not batch.had_events:
                return False
            if not batch.event_ids:
                return True
            self._active_workspace_id = batch.workspace_id

            try:
                result = await execute_resolution_run(
                    (
                        self._scoped_session_factory
                        if self._active_workspace_id is not None
                        else self._session_factory
                    ),
                    self._resolver,
                    apply=True,
                    reviewer=self._reviewer,
                    run_lease=lease,
                    task_ids=batch.task_ids,
                    semantic_candidate_provider=self._semantic_candidate_provider,
                    semantic_mode=self._semantic_mode,
                )
            except asyncio.CancelledError:
                raise
            except Exception as error:
                await lease.assert_owned()
                await self._record_failure(batch.event_ids, error)
                logger.exception(
                    "Skill resolution run failed: request_count={}",
                    len(batch.event_ids),
                )
                return True

            if result.failed_count:
                error = SkillResolutionRunFailedError(
                    "技能解析运行包含失败簇："
                    f"failed_count={result.failed_count}, "
                    f"fatal={result.fatal_failure}"
                )
                await lease.assert_owned()
                await self._record_failure(batch.event_ids, error)
                logger.warning(
                    "Skill resolution run completed with failures: "
                    "request_count={}, failed_count={}, fatal={}",
                    len(batch.event_ids),
                    result.failed_count,
                    result.fatal_failure,
                )
                return True

            failed_review_batches = result.plan.metrics.llm_failed_batch_count
            if failed_review_batches:
                error = SkillResolutionLLMReviewFailedError(
                    "技能解析 LLM 复核包含失败批次："
                    f"failed_batch_count={failed_review_batches}, "
                    f"batch_count={result.plan.metrics.llm_batch_count}, "
                    "本轮未写入任何技能合并，成功判定缓存后整体重试"
                )
                await lease.assert_owned()
                await self._record_failure(batch.event_ids, error)
                logger.warning(
                    "Skill resolution LLM review completed with failed batches; "
                    "no merge was applied and Outbox requests will retry: "
                    "request_count={}, "
                    "failed_batch_count={}, batch_count={}, reviewed_pairs={}",
                    len(batch.event_ids),
                    failed_review_batches,
                    result.plan.metrics.llm_batch_count,
                    result.plan.metrics.llm_reviewed_pair_count,
                )
                return True

            budget_skipped = (
                result.plan.metrics.llm_budget_skipped_pair_count
            )
            if budget_skipped:
                await lease.assert_owned()
                deferred_count, exhausted_count = (
                    await self._defer_budget_continuation(batch.event_ids)
                )
                logger.info(
                    "Skill resolution LLM budget page finalized: "
                    "request_count={}, eligible={}, cached={}, selected={}, "
                    "reviewed={}, llm_calls={}, input_tokens={}, "
                    "output_tokens={}, budget_skipped={}, deferred_requests={}, "
                    "exhausted_requests={}, max_continuation_pages={}",
                    len(batch.event_ids),
                    result.plan.metrics.llm_eligible_pair_count,
                    result.plan.metrics.llm_cached_pair_count,
                    result.plan.metrics.llm_selected_pair_count,
                    result.plan.metrics.llm_reviewed_pair_count,
                    result.plan.metrics.llm_calls,
                    result.plan.metrics.llm_input_tokens,
                    result.plan.metrics.llm_output_tokens,
                    budget_skipped,
                    deferred_count,
                    exhausted_count,
                    self._max_continuation_pages,
                )
                return True

            await lease.assert_owned()
            await self._mark_processed(batch.event_ids)
            self._log_success(result, len(batch.event_ids))
            return True

    async def _claim_requests(self) -> _ClaimedRequestBatch:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            repository = self._outbox_repository_factory(session)
            try:
                events = await repository.claim_events(
                    event_types=(OutboxEventType.SKILL_RESOLUTION_REQUESTED,),
                    limit=self._event_batch_size,
                    now=datetime.now(UTC),
                )
                if not events:
                    await session.rollback()
                    return _ClaimedRequestBatch(False, ())
                workspace_id = events[0].workspace_id or DEFAULT_WORKSPACE_ID
                workspace_events = tuple(
                    event
                    for event in events
                    if (event.workspace_id or DEFAULT_WORKSPACE_ID) == workspace_id
                )
                set_workspace_scope(session, workspace_id)
                valid = await self._validate_requests(
                    session,
                    repository,
                    workspace_events,
                )
                event_ids = tuple(sorted(str(event.event_id) for event in valid))
                task_ids = tuple(
                    sorted(
                        {
                            str(event.payload["task_id"])
                            for event in valid
                        }
                    )
                )
                await session.commit()
                return _ClaimedRequestBatch(
                    True,
                    event_ids,
                    workspace_id,
                    task_ids,
                )
            except BaseException:
                await session.rollback()
                raise

    async def _record_failure(
        self,
        event_ids: tuple[str, ...],
        error: BaseException,
    ) -> None:
        async with self._scoped_session_factory() as session:
            repository = self._outbox_repository_factory(session)
            try:
                events = await self._lock_requests(repository, event_ids)
                failed_at = datetime.now(UTC)
                for event in events:
                    repository.mark_retry_or_failed(
                        event,
                        error=error,
                        max_retries=self._max_retries,
                        retry_delay=capped_exponential_backoff(
                            base_seconds=self._retry_base,
                            maximum_seconds=self._retry_max,
                            retry_count=event.retry_count,
                        ),
                        now=failed_at,
                    )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _defer_budget_continuation(
        self,
        event_ids: tuple[str, ...],
    ) -> tuple[int, int]:
        async with self._scoped_session_factory() as session:
            repository = self._outbox_repository_factory(session)
            try:
                events = await self._lock_requests(repository, event_ids)
                deferred_at = datetime.now(UTC)
                delay = timedelta(seconds=self._retry_base)
                deferred_count = 0
                exhausted_count = 0
                for event in events:
                    page = _llm_continuation_page(event)
                    if page >= self._max_continuation_pages:
                        repository.mark_failed(
                            event,
                            error=SkillResolutionLLMContinuationLimitError(
                                "技能解析 LLM 分页达到安全上限："
                                f"page={page}, "
                                f"max_pages={self._max_continuation_pages}"
                            ),
                        )
                        exhausted_count += 1
                        continue
                    event.payload = {
                        **event.payload,
                        _LLM_CONTINUATION_PAGE_KEY: page + 1,
                    }
                    repository.defer_pending(
                        event,
                        delay=delay,
                        now=deferred_at,
                    )
                    deferred_count += 1
                await session.commit()
                return deferred_count, exhausted_count
            except BaseException:
                await session.rollback()
                raise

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

    async def _mark_processed(self, event_ids: tuple[str, ...]) -> None:
        async with self._scoped_session_factory() as session:
            repository = self._outbox_repository_factory(session)
            try:
                events = await self._lock_requests(repository, event_ids)
                processed_at = datetime.now(UTC)
                for event in events:
                    repository.mark_processed(event, now=processed_at)
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _lock_requests(
        self,
        repository: OutboxRepository,
        event_ids: tuple[str, ...],
    ) -> tuple[OutboxEvent, ...]:
        events = await repository.lock_pending_events(
            event_ids,
            event_types=(OutboxEventType.SKILL_RESOLUTION_REQUESTED,),
        )
        if {str(event.event_id) for event in events} != set(event_ids):
            raise RuntimeError("技能解析 Outbox 请求在最终写入前已变化")
        return events

    def _scoped_session_factory(self) -> AsyncSession:
        session = self._session_factory()
        if self._active_workspace_id is not None:
            set_workspace_scope(session, self._active_workspace_id)
        return session

    def _log_success(
        self,
        result: SkillResolutionRunResult,
        request_count: int,
    ) -> None:
        metrics = result.plan.metrics
        logger.info(
            "Skill resolution run completed: requests={}, skills={}, "
            "focus_skills={}, evaluated_pairs={}, candidates={}, "
            "clusters={}, merged_skills={}, llm_eligible={}, "
            "llm_cached={}, llm_selected={}, llm_budget_skipped={}, "
            "llm_reviewed={}, "
            "llm_calls={}, llm_failed_batches={}",
            request_count,
            metrics.skill_count,
            metrics.focus_skill_count,
            metrics.evaluated_pair_count,
            metrics.candidate_pair_count,
            metrics.merged_cluster_count,
            metrics.merged_skill_count,
            metrics.llm_eligible_pair_count,
            metrics.llm_cached_pair_count,
            metrics.llm_selected_pair_count,
            metrics.llm_budget_skipped_pair_count,
            metrics.llm_reviewed_pair_count,
            metrics.llm_calls,
            metrics.llm_failed_batch_count,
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


def _llm_continuation_page(event: OutboxEvent) -> int:
    raw_page = event.payload.get(_LLM_CONTINUATION_PAGE_KEY)
    if type(raw_page) is int and raw_page >= 1:
        return raw_page
    return 1


__all__ = [
    "InvalidSkillResolutionRequestError",
    "SkillResolutionLLMContinuationLimitError",
    "SkillResolutionLLMReviewFailedError",
    "SkillResolutionRunFailedError",
    "SkillResolutionWorker",
]
