from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.settings import Settings
from artifex.core.retry import capped_exponential_backoff
from artifex.models.import_task import ImportTask
from artifex.ontology.skill_resolution_runner import (
    SkillResolutionRunResult,
    execute_resolution_run,
)
from artifex.ontology.skill_abstain_reviewer import SkillAbstainReviewer
from artifex.ontology.skill_resolver import JointOpenWorldSkillResolver
from artifex.ontology.skill_semantic_candidates import SkillSemanticCandidateProvider
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.skill_resolution import SkillResolutionRunLock
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)


@dataclass(frozen=True, slots=True)
class _ClaimedRequestBatch:
    workspace_id: str
    task_ids: tuple[str,...]


class SkillResolutionRunFailedError(RuntimeError):
    """A resolution run completed with one or more failed clusters."""


class SkillResolutionLLMReviewFailedError(RuntimeError):
    """One or more bounded LLM review batches need a durable retry."""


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
        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()
        self._run_lock = asyncio.Lock()
        self._active_workspace_id: str | None = None

    def notify(self) -> None:
        """Wake the local worker; ImportTask remains the durable signal."""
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
            if not batch:
                return False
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
                await self._settle(batch.task_ids, error)
                logger.exception(
                    "Skill resolution run failed: request_count={}",
                    len(batch.task_ids),
                )
                return True

            if result.failed_count:
                error = SkillResolutionRunFailedError(
                    "技能解析运行包含失败簇："
                    f"failed_count={result.failed_count}, "
                    f"fatal={result.fatal_failure}"
                )
                await lease.assert_owned()
                await self._settle(batch.task_ids, error)
                logger.warning(
                    "Skill resolution run completed with failures: "
                    "request_count={}, failed_count={}, fatal={}",
                    len(batch.task_ids),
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
                await self._settle(batch.task_ids, error)
                logger.warning(
                    "Skill resolution LLM review completed with failed batches; "
                    "no merge was applied and imports will retry: "
                    "request_count={}, "
                    "failed_batch_count={}, batch_count={}, reviewed_pairs={}",
                    len(batch.task_ids),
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
                    await self._settle(batch.task_ids, continuation=True)
                )
                logger.info(
                    "Skill resolution LLM budget page finalized: "
                    "request_count={}, eligible={}, cached={}, selected={}, "
                    "reviewed={}, llm_calls={}, input_tokens={}, "
                    "output_tokens={}, budget_skipped={}, deferred_requests={}, "
                    "exhausted_requests={}, max_continuation_pages={}",
                    len(batch.task_ids),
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
            await self._settle(batch.task_ids)
            self._log_success(result, len(batch.task_ids))
            return True

    @staticmethod
    def _pending():
        from sqlalchemy import select, or_
        return select(ImportTask).where(
            ImportTask.status == "succeeded", ImportTask.deleted_at.is_(None),
            ImportTask.resolution_status == "pending",
            or_(ImportTask.resolution_due_at.is_(None),ImportTask.resolution_due_at <= datetime.now(UTC)),
        )

    async def _claim_requests(self) -> _ClaimedRequestBatch | None:
        # The global connection lock already serializes resolution. A crashed
        # worker leaves the import pending for the next lock holder.
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            rows = (await session.scalars(self._pending().order_by(
                ImportTask.resolution_due_at,ImportTask.task_id).limit(self._event_batch_size))).all()
            if not rows:
                return None
            workspace = rows[0].workspace_id
            return _ClaimedRequestBatch(workspace,tuple(row.task_id for row in rows if row.workspace_id == workspace))

    async def _settle(self, task_ids, error=None, *, continuation=False):
        deferred = exhausted = 0
        async with self._scoped_session_factory() as session, session.begin():
            tasks = await session.scalars(self._pending().where(ImportTask.task_id.in_(task_ids)).with_for_update())
            for task in tasks:
                now = datetime.now(UTC)
                if continuation:
                    if task.resolution_page >= self._max_continuation_pages:
                        task.resolution_status = "failed"
                        task.resolution_error = "技能解析 LLM 分页达到安全上限"
                        exhausted += 1
                    else:
                        task.resolution_page += 1
                        task.resolution_due_at = now + timedelta(seconds=self._retry_base)
                        deferred += 1
                elif error is not None:
                    task.resolution_error = f"{type(error).__name__}: {error}"[:2000]
                    task.resolution_retries += 1
                    if task.resolution_retries >= self._max_retries:
                        task.resolution_status = "failed"
                    else:
                        task.resolution_due_at = now + capped_exponential_backoff(
                            base_seconds=self._retry_base,maximum_seconds=self._retry_max,
                            retry_count=task.resolution_retries-1)
                else:
                    task.resolution_status = "succeeded"
                    task.resolution_error = None
        return deferred,exhausted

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


__all__ = [
    "SkillResolutionLLMReviewFailedError",
    "SkillResolutionRunFailedError",
    "SkillResolutionWorker",
]
