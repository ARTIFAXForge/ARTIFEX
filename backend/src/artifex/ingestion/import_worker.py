from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from dataclasses import dataclass, replace
from decimal import Decimal
from hashlib import sha256
import os
import socket
from time import perf_counter
from typing import Any
from uuid import uuid4

from loguru import logger
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.cleaning import JobCleaningResult
from artifex.core.async_wait import cancel_and_wait, wait_for_event
from artifex.core.settings import Settings
from artifex.extraction import (
    JobExtractionError,
    JobExtractionOutcome,
    JobExtractionResult,
    JobPostingExtractor,
    NORMALIZER_VERSION,
    build_extraction_fingerprint,
)
from artifex.extraction.revisions import payload_from_job_extraction
from artifex.evaluation import (
    JobQualityEvaluationContext,
    JobQualityEvaluationError,
    JobQualityEvaluationOutcome,
    JobQualityEvaluator,
)
from artifex.evaluation.job_comprehensive_quality import (
    PROJECTION_VERSION,
    RUBRIC_VERSION as JOB_QUALITY_RUBRIC_VERSION,
    SCORE_POLICY_VERSION as JOB_QUALITY_SCORE_POLICY_VERSION,
    ContentCorpusRecord,
    ContentRelationAssessment,
    JobComprehensiveEvaluationResult,
    QualityCorpusSnapshot,
    assess_content_independence,
    build_content_projection,
    build_quality_corpus_snapshot,
    compose_comprehensive_evaluation,
    evaluate_temporal_quality,
)
from artifex.ingestion.job_status import RefreshEnrollment, build_refresh_enrollment
from artifex.llm import LLMCapacityLimiter
from artifex.models.extraction import (
    Evidence,
    ExtractionRun,
    ExtractionRevision,
    ExtractionStatus,
)
from artifex.models.job import (
    JobResponsibility,
    JobScenario,
    JobSkillEvidence,
    JobVersionSkill,
)
from artifex.models.job_quality import JobQualityEvaluation
from artifex.models.import_task import ImportTaskOrigin
from artifex.ontology import normalize_ontology_name
from artifex.ontology.extraction_revision import ExtractionRevisionService
from artifex.ontology.field import FieldCatalogEntry
from artifex.ontology.job_service import JobService
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.extractions import ExtractionRepository
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.import_tasks import (
    ClaimedImportWorkItem,
    ImportTaskClaim,
    ImportTaskRepository,
    ImportWorkItem,
)
from artifex.storage.postgres.job_skills import JobSkillRepository, SkillProposal
from artifex.storage.postgres.jobs import JobRepository
from artifex.storage.postgres.job_quality import JobQualityEvaluationRepository
from artifex.storage.postgres.job_comprehensive_quality import (
    EmbeddingProjectionResult,
    JobComprehensiveQualityRepository,
)
from artifex.storage.postgres.job_status import (
    DISCOVERY_LISTING_MONITORED_REASON,
    JobStatusRepository,
    status_observation_input,
)
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)
from artifex.storage.qdrant import (
    EmbeddingRecallOutcome,
    JobContentEmbeddingError,
    JobContentEmbeddingIndex,
)


ImportRepositoryFactory = Callable[[AsyncSession], ImportTaskRepository]
ExtractionRepositoryFactory = Callable[[AsyncSession], ExtractionRepository]
JobSkillRepositoryFactory = Callable[[AsyncSession], JobSkillRepository]
JobServiceFactory = Callable[[AsyncSession], JobService]
OccupationFieldRepositoryFactory = Callable[[AsyncSession], OccupationFieldRepository]
OutboxRepositoryFactory = Callable[[AsyncSession], OutboxRepository]
ExtractionRevisionServiceFactory = Callable[[AsyncSession], ExtractionRevisionService]
JobQualityEvaluationRepositoryFactory = Callable[
    [AsyncSession], JobQualityEvaluationRepository
]
JobComprehensiveQualityRepositoryFactory = Callable[
    [AsyncSession], JobComprehensiveQualityRepository
]
JobStatusRepositoryFactory = Callable[[AsyncSession], JobStatusRepository]

_CLEANING_RESULT_ADAPTER = TypeAdapter(JobCleaningResult)
_UNEXPECTED_PROCESSING_ERROR_CODE = "EXTRACTION_PROCESSING_FAILED"
_ITEM_LEASE_LOST = object()
_MAX_ERROR_MESSAGE_LENGTH = 4000


@dataclass(frozen=True, slots=True)
class _ComprehensiveQualityOutcome:
    evaluation_id: str
    result: JobComprehensiveEvaluationResult
    corpus: QualityCorpusSnapshot
    relations: tuple[ContentRelationAssessment, ...]
    embedding: EmbeddingRecallOutcome | None


@dataclass(frozen=True, slots=True)
class _StaticJobParsingOutcome:
    extraction: JobExtractionOutcome
    quality: JobQualityEvaluationOutcome


@dataclass(frozen=True, slots=True)
class _JobParsingOutcome:
    extraction: JobExtractionOutcome
    quality: JobQualityEvaluationOutcome
    comprehensive: _ComprehensiveQualityOutcome


class ImportWorker:
    """Poll and process persisted import tasks outside the API request path."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        extractor: JobPostingExtractor,
        settings: Settings,
        *,
        quality_evaluator: JobQualityEvaluator,
        import_repository_factory: ImportRepositoryFactory = ImportTaskRepository,
        extraction_repository_factory: ExtractionRepositoryFactory = ExtractionRepository,
        job_skill_repository_factory: JobSkillRepositoryFactory = JobSkillRepository,
        job_service_factory: JobServiceFactory | None = None,
        occupation_field_repository_factory: OccupationFieldRepositoryFactory = (
            OccupationFieldRepository
        ),
        outbox_repository_factory: OutboxRepositoryFactory = OutboxRepository,
        extraction_revision_service_factory: ExtractionRevisionServiceFactory
        | None = None,
        quality_evaluation_repository_factory: (
            JobQualityEvaluationRepositoryFactory
        ) = JobQualityEvaluationRepository,
        comprehensive_quality_repository_factory: (
            JobComprehensiveQualityRepositoryFactory
        ) = JobComprehensiveQualityRepository,
        status_repository_factory: JobStatusRepositoryFactory = JobStatusRepository,
        embedding_index: JobContentEmbeddingIndex | None = None,
        llm_capacity_limiter: LLMCapacityLimiter | None = None,
        skill_resolution_notifier: Callable[[], None] | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._extractor = extractor
        self._quality_evaluator = quality_evaluator
        self._concurrency = settings.extraction_task_concurrency
        self._llm_concurrency = settings.llm_concurrency
        self._db_operation_concurrency = settings.db_operation_concurrency
        self._poll_interval = settings.import_worker_poll_interval_seconds
        self._lease_duration = timedelta(seconds=settings.extraction_lease_seconds)
        self._lease_renew_interval = settings.extraction_lease_renew_interval_seconds
        self._import_repository_factory = import_repository_factory
        self._extraction_repository_factory = extraction_repository_factory
        self._job_skill_repository_factory = job_skill_repository_factory
        self._outbox_repository_factory = outbox_repository_factory
        self._job_service_factory = job_service_factory or (
            lambda session: JobService(
                JobRepository(session),
                session,
                self._outbox_repository_factory(session),
            )
        )
        self._occupation_field_repository_factory = occupation_field_repository_factory
        self._extraction_revision_service_factory = extraction_revision_service_factory
        self._quality_evaluation_repository_factory = (
            quality_evaluation_repository_factory
        )
        self._comprehensive_quality_repository_factory = (
            comprehensive_quality_repository_factory
        )
        self._status_repository_factory = status_repository_factory
        self._embedding_index = embedding_index
        self._quality_lexical_threshold = settings.job_quality_lexical_threshold
        self._quality_trigram_recall_threshold = (
            getattr(settings, "job_quality_trigram_recall_threshold", 0.30)
        )
        self._quality_lexical_candidate_limit = (
            getattr(settings, "job_quality_lexical_candidate_limit", 100)
        )
        self._skill_resolution_notifier = skill_resolution_notifier
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"
        )
        self._llm_capacity_limiter = llm_capacity_limiter or LLMCapacityLimiter(
            self._llm_concurrency
        )
        self._llm_semaphore = self._llm_capacity_limiter.semaphore
        self._db_semaphore = asyncio.Semaphore(self._db_operation_concurrency)
        self._stop_event = asyncio.Event()
        self._workspace_id: ContextVar[str | None] = ContextVar(
            "import_worker_workspace_id",
            default=None,
        )
        self._active_tasks = 0
        self._waiting_llm = 0
        self._active_llm = 0
        self._claim_failures = 0
        self._lease_expirations = 0
        self._task_retries = 0

    async def run(self) -> None:
        logger.info(
            "Import worker started: worker_id={}, task_concurrency={}, "
            "llm_concurrency={}, db_operation_concurrency={}, lease_seconds={}, "
            "postgres_pool={}",
            self._worker_id,
            self._concurrency,
            self._llm_concurrency,
            self._db_operation_concurrency,
            self._lease_duration.total_seconds(),
            self._pool_status(),
        )
        try:
            while not self._stop_event.is_set():
                try:
                    processed_task = await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    logger.error(
                        "Import worker iteration failed: error_type={}",
                        type(error).__name__,
                    )
                    processed_task = False

                if not processed_task:
                    await wait_for_event(
                        self._stop_event,
                        timeout=self._poll_interval,
                    )
        finally:
            logger.info("Import worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def run_once(self) -> bool:
        task_claim = await self._claim_next_task()
        if task_claim is None:
            return False
        workspace_token = self._workspace_id.set(task_claim.workspace_id)
        task_id = task_claim.task_id
        if task_claim.attempt_count > 1:
            self._task_retries += 1
            if task_claim.reclaimed:
                self._lease_expirations += 1
            logger.warning(
                "Import task retry claimed: task_id={}, job_id=batch, "
                "worker_id={}, attempt_count={}, reclaimed={}, "
                "lease_expirations={}, retry_count={}",
                task_id,
                self._worker_id,
                task_claim.attempt_count,
                task_claim.reclaimed,
                self._lease_expirations,
                self._task_retries,
            )
        try:
            work_items, field_catalog = await self._load_task_payloads(task_id)
            if not work_items:
                await self._refresh_task(task_id)
                return True

            lease_lost = asyncio.Event()
            task_lease_heartbeat = asyncio.create_task(
                self._maintain_task_lease(task_claim, lease_lost),
                name=f"artifex-import-task-lease-{task_id}",
            )
            processing = asyncio.create_task(
                self._process_work_items(
                    task_id=task_id,
                    work_items=work_items,
                    field_catalog=field_catalog,
                ),
                name=f"artifex-import-task-work-{task_id}",
            )
            lost_waiter = asyncio.create_task(lease_lost.wait())
            try:
                done, _ = await asyncio.wait(
                    (processing, lost_waiter),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if (
                    lost_waiter in done
                    and lease_lost.is_set()
                    and not processing.done()
                ):
                    await _cancel_tasks(
                        processing,
                        task_lease_heartbeat,
                        lost_waiter,
                    )
                    logger.warning(
                        "Import batch cancelled after task lease ownership changed: "
                        "task_id={}, worker_id={}, attempt_count={}",
                        task_id,
                        self._worker_id,
                        task_claim.attempt_count,
                    )
                    return True
                await processing
            finally:
                await _cancel_tasks(
                    processing,
                    task_lease_heartbeat,
                    lost_waiter,
                )

            await self._refresh_task(task_id)
            return True
        except asyncio.CancelledError:
            await self._shield_cleanup(self._release_task_claim(task_claim))
            raise
        except Exception:
            await self._shield_cleanup(self._release_task_claim(task_claim))
            raise
        finally:
            self._workspace_id.reset(workspace_token)

    async def _process_work_items(
        self,
        *,
        task_id: str,
        work_items: list[ImportWorkItem],
        field_catalog: tuple[FieldCatalogEntry, ...],
    ) -> None:
        task_semaphore = asyncio.Semaphore(self._concurrency)

        async def process_with_limit(item: ImportWorkItem) -> None:
            async with task_semaphore:
                self._active_tasks += 1
                try:
                    completed = await self._process_item(
                        task_id=task_id,
                        item=item,
                        fields=field_catalog,
                    )
                    if completed:
                        # Refresh after each terminal item, while the rest of the
                        # batch may still be waiting for LLM capacity.
                        await self._refresh_task(task_id)
                finally:
                    self._active_tasks -= 1

        results = await asyncio.gather(
            *(process_with_limit(item) for item in work_items),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result

    async def _process_item(
        self,
        *,
        task_id: str,
        item: ImportWorkItem,
        fields: tuple[FieldCatalogEntry, ...],
    ) -> bool:
        task_started_at = perf_counter()
        job_id = _stable_id("job", item.source_id, item.external_id)
        claimed_item: ClaimedImportWorkItem | None = None
        waiting_registered = False
        recovery_attempted = False
        try:
            (
                claimed_item,
                cached_extraction,
                reused,
                db_read_wait_ms,
                db_read_ms,
            ) = await self._claim_and_load_item(
                task_id=task_id,
                item_id=item.item_id,
            )
            if claimed_item is None:
                if not reused:
                    self._claim_failures += 1
                    logger.info(
                        "Import item claim skipped: task_id={}, job_id={}, "
                        "worker_id={}, attempt_count=unknown, claim_failures={}",
                        task_id,
                        job_id,
                        self._worker_id,
                        self._claim_failures,
                    )
                return False
            if reused:
                logger.info(
                    "Import item reused an idempotent extraction: task_id={}, "
                    "job_id={}, worker_id={}, attempt_count={}, db_read_ms={}, "
                    "db_wait_ms={}, task_total_ms={}, postgres_pool={}",
                    task_id,
                    job_id,
                    self._worker_id,
                    claimed_item.attempt_count,
                    db_read_ms,
                    db_read_wait_ms,
                    _elapsed_ms(task_started_at),
                    self._pool_status(),
                )
                return True

            if claimed_item.attempt_count > 1:
                self._task_retries += 1
                if claimed_item.reclaimed:
                    self._lease_expirations += 1
                logger.warning(
                    "Import item retry claimed: task_id={}, job_id={}, "
                    "worker_id={}, attempt_count={}, reclaimed={}, "
                    "lease_expirations={}, retry_count={}",
                    task_id,
                    job_id,
                    self._worker_id,
                    claimed_item.attempt_count,
                    claimed_item.reclaimed,
                    self._lease_expirations,
                    self._task_retries,
                )

            current_task = asyncio.current_task()
            if current_task is None:
                raise RuntimeError("Import item processing task is unavailable")
            lease_lost = asyncio.Event()
            item_lease_heartbeat = asyncio.create_task(
                self._maintain_item_lease(
                    claimed_item,
                    job_id=job_id,
                    lease_lost=lease_lost,
                ),
                name=f"artifex-import-item-lease-{claimed_item.item_id}",
            )
            lease_guard = asyncio.create_task(
                _cancel_task_when_event_is_set(
                    lease_lost,
                    current_task,
                    reason=_ITEM_LEASE_LOST,
                ),
                name=f"artifex-import-item-guard-{claimed_item.item_id}",
            )
            self._waiting_llm += 1
            waiting_registered = True
            llm_wait_started_at = perf_counter()
            logger.info(
                "Import item waiting for LLM capacity: task_id={}, job_id={}, "
                "worker_id={}, attempt_count={}, active_tasks={}, "
                "waiting_llm={}, active_llm={}",
                task_id,
                job_id,
                self._worker_id,
                claimed_item.attempt_count,
                self._active_tasks,
                self._waiting_llm,
                self._active_llm,
            )
            llm_started_at = perf_counter()
            try:
                async with self._llm_semaphore:
                    self._waiting_llm -= 1
                    waiting_registered = False
                    llm_wait_ms = _elapsed_ms(llm_wait_started_at)
                    llm_started_at = perf_counter()
                    static_outcome = await self._call_llm(
                        task_id=task_id,
                        job_id=job_id,
                        item=claimed_item,
                        fields=fields,
                        cached_extraction=cached_extraction,
                    )
                try:
                    comprehensive = await self._evaluate_comprehensive_quality(
                        task_id=task_id,
                        item=claimed_item,
                        evaluation_id=f"jdeval_{uuid4().hex}",
                        static_quality=static_outcome.quality,
                    )
                except asyncio.CancelledError:
                    raise
                except JobQualityEvaluationError:
                    raise
                except Exception as error:
                    raise JobQualityEvaluationError(
                        f"JD v3 评分失败：{type(error).__name__}: {error}"
                    ) from error
                outcome = _JobParsingOutcome(
                    extraction=static_outcome.extraction,
                    quality=static_outcome.quality,
                    comprehensive=comprehensive,
                )
            except asyncio.CancelledError:
                raise
            except Exception as error:
                llm_ms = _elapsed_ms(llm_started_at)
                pipeline_error = (
                    error
                    if isinstance(
                        error,
                        (JobExtractionError, JobQualityEvaluationError),
                    )
                    else JobExtractionError(
                        f"LLM 岗位解析与评分失败：{type(error).__name__}: {error}"
                    )
                )
                logger.warning(
                    "Import item extraction failed: task_id={}, job_id={}, "
                    "worker_id={}, attempt_count={}, error_code={}, error_type={}",
                    task_id,
                    job_id,
                    self._worker_id,
                    claimed_item.attempt_count,
                    _llm_error_code(error),
                    type(error).__name__,
                )
                try:
                    saved, db_save_wait_ms, db_save_ms = await self._store_failure(
                        task_id=task_id,
                        item=claimed_item,
                        error=pipeline_error,
                        error_code=_llm_error_code(error),
                        latency_ms=round(llm_ms),
                    )
                except Exception as storage_error:
                    recovery_attempted = True
                    return await self._recover_processing_failure(
                        task_id=task_id,
                        item=claimed_item,
                        error=storage_error,
                    )
                else:
                    self._log_item_completion(
                        task_id=task_id,
                        job_id=job_id,
                        item=claimed_item,
                        outcome="failed" if saved else "lease_lost",
                        llm_wait_ms=llm_wait_ms,
                        db_read_wait_ms=db_read_wait_ms,
                        db_read_ms=db_read_ms,
                        llm_ms=llm_ms,
                        db_save_wait_ms=db_save_wait_ms,
                        db_save_ms=db_save_ms,
                        task_started_at=task_started_at,
                    )
                    return saved
            else:
                llm_ms = _elapsed_ms(llm_started_at)
                try:
                    (
                        saved,
                        save_reused,
                        db_save_wait_ms,
                        db_save_ms,
                    ) = await self._store_success(
                        task_id=task_id,
                        item=claimed_item,
                        outcome=outcome,
                    )
                except Exception as storage_error:
                    recovery_attempted = True
                    return await self._recover_processing_failure(
                        task_id=task_id,
                        item=claimed_item,
                        error=storage_error,
                    )
                else:
                    self._log_item_completion(
                        task_id=task_id,
                        job_id=job_id,
                        item=claimed_item,
                        outcome=(
                            "reused_after_llm"
                            if save_reused
                            else ("succeeded" if saved else "lease_lost")
                        ),
                        llm_wait_ms=llm_wait_ms,
                        db_read_wait_ms=db_read_wait_ms,
                        db_read_ms=db_read_ms,
                        llm_ms=llm_ms,
                        db_save_wait_ms=db_save_wait_ms,
                        db_save_ms=db_save_ms,
                        task_started_at=task_started_at,
                    )
                    return saved
            finally:
                await _cancel_tasks(item_lease_heartbeat, lease_guard)
        except asyncio.CancelledError as error:
            if error.args and error.args[0] is _ITEM_LEASE_LOST:
                logger.warning(
                    "Import item work cancelled after lease ownership changed: "
                    "task_id={}, job_id={}, worker_id={}, attempt_count={}",
                    task_id,
                    job_id,
                    self._worker_id,
                    claimed_item.attempt_count
                    if claimed_item is not None
                    else "unknown",
                )
                return False
            if claimed_item is not None:
                await self._shield_cleanup(
                    self._release_item_claim(claimed_item, job_id=job_id)
                )
            raise
        except Exception as error:
            logger.error(
                "Import item processing failed unexpectedly: task_id={}, "
                "job_id={}, worker_id={}, attempt_count={}, error_type={}",
                task_id,
                job_id,
                self._worker_id,
                claimed_item.attempt_count if claimed_item is not None else "unknown",
                type(error).__name__,
            )
            if claimed_item is None or recovery_attempted:
                raise
            return await self._recover_processing_failure(
                task_id=task_id,
                item=claimed_item,
                error=error,
            )
        finally:
            if waiting_registered:
                self._waiting_llm -= 1

    async def _claim_next_task(self) -> ImportTaskClaim | None:
        async with self._database_session(
            operation="claim_task",
            task_id="pending",
            job_id="batch",
            attempt_count=0,
        ) as (session, _wait_ms):
            now = datetime.now(UTC)
            repository = self._import_repository_factory(session)
            claim = await repository.claim_next_task(
                worker_id=self._worker_id,
                now=now,
                locked_until=now + self._lease_duration,
            )
            if claim is not None:
                await session.commit()
            return claim

    async def _load_task_payloads(
        self,
        task_id: str,
    ) -> tuple[list[ImportWorkItem], tuple[FieldCatalogEntry, ...]]:
        async with self._database_session(
            operation="load_task",
            task_id=task_id,
            job_id="batch",
            attempt_count=0,
        ) as (session, _wait_ms):
            repository = self._import_repository_factory(session)
            work_items = await repository.list_processable_items(task_id)
            if not work_items:
                return [], ()
            field_repository = self._occupation_field_repository_factory(session)
            published_fields = await field_repository.list_published()
            return (
                work_items,
                tuple(
                    FieldCatalogEntry(
                        code=field.code,
                        display_name=field.display_name,
                        description=field.description,
                    )
                    for field in published_fields
                ),
            )

    async def _claim_and_load_item(
        self,
        *,
        task_id: str,
        item_id: int,
    ) -> tuple[
        ClaimedImportWorkItem | None,
        JobExtractionOutcome | None,
        bool,
        float,
        float,
    ]:
        started_at = perf_counter()
        claimed: ClaimedImportWorkItem | None = None
        cached_extraction: JobExtractionOutcome | None = None
        reused = False
        async with self._database_session(
            operation="claim_item",
            task_id=task_id,
            job_id=f"item:{item_id}",
            attempt_count=0,
        ) as (session, wait_ms):
            now = datetime.now(UTC)
            import_repository = self._import_repository_factory(session)
            claimed = await import_repository.claim_item(
                task_id=task_id,
                item_id=item_id,
                worker_id=self._worker_id,
                now=now,
                locked_until=now + self._lease_duration,
            )
            if claimed is None:
                return None, None, False, wait_ms, _elapsed_ms(started_at)

            extraction_fingerprint = self._fingerprint(claimed)
            extraction_repository = self._extraction_repository_factory(session)
            if self._extraction_revision_service_factory is not None:
                current_revision = await extraction_repository.get_current_revision(
                    _stable_id("job", claimed.source_id, claimed.external_id)
                )
                if isinstance(current_revision, ExtractionRevision):
                    claimed = replace(
                        claimed,
                        base_revision_id=current_revision.revision_id,
                    )
            existing_run = await extraction_repository.find_succeeded_by_fingerprint(
                extraction_fingerprint
            )
            if not isinstance(existing_run, ExtractionRun):
                existing_run = None
            if existing_run is not None and existing_run.job_version_id is not None:
                cached_extraction = _restore_extraction_outcome(existing_run)
                quality_repository = self._quality_evaluation_repository_factory(
                    session
                )
                existing_quality = await quality_repository.find_evaluation(
                    raw_posting_id=claimed.raw_posting_id,
                    extraction_id=existing_run.extraction_id,
                    rubric_version=JOB_QUALITY_RUBRIC_VERSION,
                    model_name=self._quality_evaluator.model_name,
                    prompt_version=self._quality_evaluator.prompt_version,
                    evaluator_version=self._quality_evaluator.evaluator_version,
                    score_policy_version=JOB_QUALITY_SCORE_POLICY_VERSION,
                )
                if isinstance(existing_quality, JobQualityEvaluation):
                    await self._enroll_status_refresh(
                        repository=self._status_repository_factory(session),
                        item=claimed,
                        now=datetime.now(UTC),
                    )
                    job_skill_repository = self._job_skill_repository_factory(session)
                    await job_skill_repository.add_job_version_source(
                        job_version_id=existing_run.job_version_id,
                        raw_posting_id=claimed.raw_posting_id,
                        contribution_weight=1,
                    )
                    completed = await import_repository.record_item_outcome(
                        item_id=claimed.item_id,
                        raw_posting_id=claimed.raw_posting_id,
                        worker_id=claimed.worker_id,
                        attempt_count=claimed.attempt_count,
                        succeeded=True,
                        now=datetime.now(UTC),
                    )
                    if not completed:
                        raise RuntimeError("领取后的岗位明细所有权意外丢失")
                    reused = True
            await session.commit()

        return (
            claimed,
            cached_extraction,
            reused,
            wait_ms,
            _elapsed_ms(started_at),
        )

    async def _call_llm(
        self,
        *,
        task_id: str,
        job_id: str,
        item: ClaimedImportWorkItem,
        fields: tuple[FieldCatalogEntry, ...],
        cached_extraction: JobExtractionOutcome | None,
    ) -> _StaticJobParsingOutcome:
        self._active_llm += 1
        logger.info(
            "Import item LLM request started: task_id={}, job_id={}, "
            "worker_id={}, attempt_count={}, active_tasks={}, waiting_llm={}, "
            "active_llm={}, postgres_pool={}",
            task_id,
            job_id,
            item.worker_id,
            item.attempt_count,
            self._active_tasks,
            self._waiting_llm,
            self._active_llm,
            self._pool_status(),
        )
        try:
            extraction = cached_extraction
            if extraction is None:
                extraction = await self._extractor.extract(
                    item.cleaning_result,
                    fields=fields,
                )
            quality = await self._quality_evaluator.evaluate(
                JobQualityEvaluationContext(
                    jd_id=job_id,
                    raw_posting_id=item.raw_posting_id,
                    cleaned_posting_id=item.cleaned_posting_id,
                    source_id=item.source_id,
                    external_id=item.external_id,
                    title=item.title,
                    company=item.company,
                    location=item.location,
                    raw_text=item.raw_text,
                    source_url=item.source_url,
                    raw_content_hash=item.raw_content_hash,
                    published_at=item.published_at,
                    collected_at=item.collected_at,
                    source_name=item.source_name,
                    source_type=item.source_type,
                    cleaned_content_hash=item.content_hash,
                    canonical_raw_posting_id=item.canonical_raw_posting_id,
                    dedup_status=item.dedup_status,
                    cleaning_result=item.cleaning_result,
                ),
                extraction,
                extraction_model_name=self._extractor.model_name,
                extraction_prompt_version=self._extractor.prompt_version,
                extractor_version=self._extractor.extractor_version,
            )
            return _StaticJobParsingOutcome(
                extraction=extraction,
                quality=quality,
            )
        finally:
            self._active_llm -= 1

    async def _evaluate_comprehensive_quality(
        self,
        *,
        task_id: str,
        item: ClaimedImportWorkItem,
        evaluation_id: str,
        static_quality: JobQualityEvaluationOutcome,
    ) -> _ComprehensiveQualityOutcome:
        score_as_of = datetime.now(UTC)
        workspace_id = self._required_workspace_id()
        target = ContentCorpusRecord(
            raw_posting_id=item.raw_posting_id,
            source_id=item.source_id,
            title=item.title,
            company=item.company,
            location=item.location,
            published_at=item.published_at,
            collected_at=item.collected_at,
            canonical_raw_posting_id=item.canonical_raw_posting_id,
            cleaned_content_hash=item.content_hash,
            cleaning_result=item.cleaning_result,
        )
        target_projection = build_content_projection(target)
        async with self._database_session(
            operation="index_quality_projection",
            task_id=task_id,
            job_id=static_quality.result.jd_id,
            attempt_count=item.attempt_count,
        ) as (session, _wait_ms):
            repository = self._comprehensive_quality_repository_factory(session)
            await repository.ensure_lexical_projection(
                workspace_id=workspace_id,
                record=target,
                projection=target_projection,
                indexed_at=score_as_of,
            )
            await session.commit()
        embedding: EmbeddingRecallOutcome | None = None
        if self._embedding_index is not None:
            try:
                embedding = await self._embedding_index.recall(
                    workspace_id=workspace_id,
                    target=target,
                )
            except JobContentEmbeddingError as error:
                logger.warning(
                    "JD quality embedding degraded to lexical-only: "
                    "task_id={}, raw_posting_id={}, error={}",
                    task_id,
                    item.raw_posting_id,
                    error,
                )

        async with self._database_session(
            operation="recall_quality_candidates",
            task_id=task_id,
            job_id=static_quality.result.jd_id,
            attempt_count=item.attempt_count,
        ) as (session, _wait_ms):
            repository = self._comprehensive_quality_repository_factory(session)
            status_repository = self._status_repository_factory(session)
            lexical_recall = await repository.recall_lexical_candidates(
                target=target,
                projection=target_projection,
                created_before=score_as_of,
                candidate_limit=self._quality_lexical_candidate_limit,
                trigram_threshold=self._quality_trigram_recall_threshold,
            )
            semantic_records = await repository.list_corpus_records_by_ids(
                raw_posting_ids=(
                    tuple(embedding.candidates) if embedding is not None else ()
                ),
                created_before=score_as_of,
            )
            latest_observation = status_observation_input(
                await status_repository.get_latest_observation(
                    item.raw_posting_id,
                    observed_at_lte=score_as_of,
                )
            )
            await session.rollback()

        records_by_id = {
            record.raw_posting_id: record
            for record in (*lexical_recall.candidates, *semantic_records)
        }
        records_by_id[target.raw_posting_id] = target
        corpus = build_quality_corpus_snapshot(
            workspace_id=workspace_id,
            records=tuple(records_by_id.values()),
            corpus_record_count=lexical_recall.index.record_count,
            index_revision=lexical_recall.index.index_revision,
            minimum_source_time=lexical_recall.index.minimum_source_time,
            maximum_source_time=lexical_recall.index.maximum_source_time,
            candidate_limit=self._quality_lexical_candidate_limit,
            trigram_threshold=self._quality_trigram_recall_threshold,
        )

        provenance = assess_content_independence(
            target,
            corpus.records,
            corpus_scope="workspace",
            corpus_snapshot_id=corpus.snapshot_id,
            assessed_at=score_as_of,
            lexical_threshold=self._quality_lexical_threshold,
            semantic_candidates=(embedding.candidates if embedding else None),
            embedding_model=(
                self._embedding_index.model_name
                if embedding is not None and self._embedding_index is not None
                else None
            ),
            embedding_dimension=(
                self._embedding_index.dimension
                if embedding is not None and self._embedding_index is not None
                else None
            ),
            corpus_record_count=corpus.record_count,
        )
        if self._embedding_index is not None and embedding is None:
            provenance = replace(
                provenance,
                limitations=tuple(
                    dict.fromkeys(
                        [
                            *provenance.limitations,
                            "Embedding 或 Qdrant 不可用，本次已降级为 lexical_only",
                        ]
                    )
                ),
            )
        temporal = evaluate_temporal_quality(
            published_at=item.published_at,
            collected_at=item.collected_at,
            source_type=item.source_type,
            latest_observation=latest_observation,
            score_as_of=score_as_of,
        )
        result = compose_comprehensive_evaluation(
            static_result=static_quality.result,
            temporal=temporal,
            provenance=provenance,
            score_as_of=score_as_of,
            embedding_model_version=(
                self._embedding_index.model_name
                if embedding is not None and self._embedding_index is not None
                else None
            ),
        )
        return _ComprehensiveQualityOutcome(
            evaluation_id=evaluation_id,
            result=result,
            corpus=corpus,
            relations=provenance.relations,
            embedding=embedding,
        )

    async def _store_success(
        self,
        *,
        task_id: str,
        item: ClaimedImportWorkItem,
        outcome: _JobParsingOutcome,
    ) -> tuple[bool, bool, float, float]:
        finished_at = datetime.now(UTC)
        extraction = outcome.extraction
        extraction_id = f"ext_{uuid4().hex}"
        extraction_fingerprint = self._fingerprint(item)
        run = ExtractionRun(
            extraction_id=extraction_id,
            raw_posting_id=item.raw_posting_id,
            cleaned_posting_id=item.cleaned_posting_id,
            model_name=self._extractor.model_name,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            extraction_fingerprint=extraction_fingerprint,
            base_revision_id=item.base_revision_id,
            source_revision_id=item.cleaned_posting_id,
            source_content_digest=item.content_hash,
            normalizer_version=NORMALIZER_VERSION,
            status=ExtractionStatus.SUCCEEDED.value,
            parsed_result=extraction.result.model_dump(mode="json"),
            raw_response=extraction.raw_response,
            input_tokens=extraction.input_tokens,
            output_tokens=extraction.output_tokens,
            latency_ms=extraction.latency_ms,
            finished_at=finished_at,
        )
        evidences = _build_evidences(
            extraction_id=extraction_id,
            item=item,
            outcome=extraction,
            extractor_version=self._extractor.extractor_version,
        )
        evidence_by_segment = {evidence.segment_id: evidence for evidence in evidences}
        save_started_at = perf_counter()
        async with self._database_session(
            operation="save_success",
            task_id=task_id,
            job_id=_stable_id("job", item.source_id, item.external_id),
            attempt_count=item.attempt_count,
        ) as (session, wait_ms):
            import_repository = self._import_repository_factory(session)
            extraction_repository = self._extraction_repository_factory(session)
            job_skill_repository = self._job_skill_repository_factory(session)
            quality_repository = self._quality_evaluation_repository_factory(session)
            comprehensive_repository = self._comprehensive_quality_repository_factory(
                session
            )
            status_repository = self._status_repository_factory(session)
            job_service = self._job_service_factory(session)
            active_claim = await import_repository.lock_active_item_claim(
                item_id=item.item_id,
                worker_id=item.worker_id,
                attempt_count=item.attempt_count,
                now=datetime.now(UTC),
            )
            if not active_claim:
                self._lease_expirations += 1
                return False, False, wait_ms, _elapsed_ms(save_started_at)

            # The advisory lock is intentionally acquired only for the short
            # idempotent save transaction, never while the LLM is running.
            await extraction_repository.lock_fingerprint(extraction_fingerprint)
            existing_run = await extraction_repository.find_succeeded_by_fingerprint(
                extraction_fingerprint
            )
            if isinstance(existing_run, ExtractionRun) and (
                existing_run.job_version_id is not None
            ):
                await job_skill_repository.add_job_version_source(
                    job_version_id=existing_run.job_version_id,
                    raw_posting_id=item.raw_posting_id,
                    contribution_weight=1,
                )
                existing_quality = await quality_repository.find_evaluation(
                    raw_posting_id=item.raw_posting_id,
                    extraction_id=existing_run.extraction_id,
                    rubric_version=JOB_QUALITY_RUBRIC_VERSION,
                    model_name=self._quality_evaluator.model_name,
                    prompt_version=self._quality_evaluator.prompt_version,
                    evaluator_version=self._quality_evaluator.evaluator_version,
                    score_policy_version=JOB_QUALITY_SCORE_POLICY_VERSION,
                )
                if existing_quality is None:
                    await self._persist_quality_evidence(
                        repository=comprehensive_repository,
                        workspace_id=self._required_workspace_id(),
                        outcome=outcome.comprehensive,
                    )
                    existing_quality = self._build_quality_evaluation(
                        item=item,
                        extraction_id=existing_run.extraction_id,
                        job_version_id=existing_run.job_version_id,
                        static_outcome=outcome.quality,
                        result=outcome.comprehensive.result,
                        evaluation_id=outcome.comprehensive.evaluation_id,
                    )
                    quality_repository.add(existing_quality)
                await self._enroll_status_refresh(
                    repository=status_repository,
                    item=item,
                    now=finished_at,
                )
                completed = await import_repository.record_item_outcome(
                    item_id=item.item_id,
                    raw_posting_id=item.raw_posting_id,
                    worker_id=item.worker_id,
                    attempt_count=item.attempt_count,
                    succeeded=True,
                    now=finished_at,
                )
                if not completed:
                    raise RuntimeError("保存复用结果时岗位明细所有权丢失")
                await session.commit()
                return True, True, wait_ms, _elapsed_ms(save_started_at)

            extraction_repository.add_run(run)
            await extraction_repository.flush()
            extraction_repository.add_evidences(evidences)
            await extraction_repository.flush()

            normalized_job_name = normalize_ontology_name(
                extraction.result.normalized_title
            )
            job_field = str(extraction.result.field)
            job_level = str(extraction.result.level)
            job_version = await job_service.create_extracted_job_version(
                job_id=_stable_id(
                    "job",
                    item.source_id,
                    item.external_id,
                ),
                job_version_id=f"jobv_{extraction_id.removeprefix('ext_')}",
                normalized_name=normalized_job_name,
                field=job_field,
                level=job_level,
                job_name=extraction.result.normalized_title,
                definition=extraction.result.definition.text,
                confidence=extraction.result.overall_confidence,
            )
            run.job_version_id = job_version.job_version_id
            await job_skill_repository.add_job_version_source(
                job_version_id=job_version.job_version_id,
                raw_posting_id=item.raw_posting_id,
                contribution_weight=1,
            )
            job_skill_repository.add_responsibilities(
                [
                    JobResponsibility(
                        responsibility_id=_stable_id(
                            "jobresp",
                            job_version.job_version_id,
                            str(index),
                        ),
                        job_version_id=job_version.job_version_id,
                        content=responsibility.text,
                        sort_order=index,
                        confidence=responsibility.confidence,
                    )
                    for index, responsibility in enumerate(
                        extraction.result.responsibilities
                    )
                ]
            )
            job_skill_repository.add_scenarios(
                [
                    JobScenario(
                        scenario_id=_stable_id(
                            "jobscenario",
                            job_version.job_version_id,
                            str(index),
                        ),
                        job_version_id=job_version.job_version_id,
                        content=scenario.text,
                        sort_order=index,
                    )
                    for index, scenario in enumerate(
                        extraction.result.application_scenarios
                    )
                ]
            )
            await job_skill_repository.flush()
            relation_by_skill_id: dict[str, JobVersionSkill] = {}
            evidence_segments_by_relation: dict[str, set[str]] = {}
            normalized_skills = sorted(
                (
                    (normalize_ontology_name(extracted_skill.name), extracted_skill)
                    for extracted_skill in extraction.result.skills
                ),
                key=lambda item: item[0],
            )
            skills_by_normalized_name = await job_skill_repository.ensure_skills(
                tuple(
                    SkillProposal(
                        proposed_skill_id=_stable_id(
                            "skill",
                            self._required_workspace_id(),
                            normalized_skill_name,
                        ),
                        name=extracted_skill.name,
                        normalized_name=normalized_skill_name,
                        category=str(extracted_skill.category),
                    )
                    for normalized_skill_name, extracted_skill in normalized_skills
                )
            )
            skill_id_by_normalized_name: dict[str, str] = {}
            for normalized_skill_name, extracted_skill in normalized_skills:
                skill = skills_by_normalized_name[normalized_skill_name]
                skill_id_by_normalized_name[normalized_skill_name] = skill.skill_id
                relation_id = _stable_id(
                    "jobvs",
                    job_version.job_version_id,
                    skill.skill_id,
                )
                relation = relation_by_skill_id.get(skill.skill_id)
                if relation is None:
                    relation = JobVersionSkill(
                        job_version_skill_id=relation_id,
                        job_version_id=job_version.job_version_id,
                        skill_id=skill.skill_id,
                        requirement_type=str(extracted_skill.requirement_type),
                        weight=extracted_skill.weight,
                        confidence=extracted_skill.confidence,
                    )
                    relation_by_skill_id[skill.skill_id] = relation
                else:
                    if str(extracted_skill.requirement_type) == "required":
                        relation.requirement_type = "required"
                    relation.weight = max(
                        float(relation.weight),
                        extracted_skill.weight,
                    )
                    relation.confidence = max(
                        float(relation.confidence),
                        extracted_skill.confidence,
                    )
                evidence_segments_by_relation.setdefault(relation_id, set()).update(
                    extracted_skill.evidence_segment_ids
                )

            relations = list(relation_by_skill_id.values())
            evidence_links = [
                JobSkillEvidence(
                    job_version_skill_id=relation.job_version_skill_id,
                    evidence_id=evidence_by_segment[segment_id].evidence_id,
                )
                for relation in relations
                for segment_id in sorted(
                    evidence_segments_by_relation[relation.job_version_skill_id]
                )
            ]

            job_skill_repository.add_job_version_skills(relations)
            await job_skill_repository.flush()
            job_skill_repository.add_job_skill_evidences(evidence_links)
            await job_skill_repository.flush()
            if self._extraction_revision_service_factory is not None:
                revision_service = self._extraction_revision_service_factory(session)
                revision_payload = payload_from_job_extraction(
                    extraction.result,
                    skill_id_by_normalized_name=skill_id_by_normalized_name,
                    evidence_id_by_segment={
                        segment_id: evidence.evidence_id
                        for segment_id, evidence in evidence_by_segment.items()
                    },
                )
                await revision_service.create_ai_revision(
                    job_id=_stable_id(
                        "job",
                        item.source_id,
                        item.external_id,
                    ),
                    payload=revision_payload,
                    base_revision_id=item.base_revision_id,
                    run_id=run.extraction_id,
                    source_revision_id=item.cleaned_posting_id,
                    source_content_digest=item.content_hash,
                    job_version_id=job_version.job_version_id,
                )
            await self._persist_quality_evidence(
                repository=comprehensive_repository,
                workspace_id=self._required_workspace_id(),
                outcome=outcome.comprehensive,
            )
            quality_evaluation = self._build_quality_evaluation(
                item=item,
                extraction_id=run.extraction_id,
                job_version_id=job_version.job_version_id,
                static_outcome=outcome.quality,
                result=outcome.comprehensive.result,
                evaluation_id=outcome.comprehensive.evaluation_id,
            )
            quality_repository.add(quality_evaluation)
            await self._enroll_status_refresh(
                repository=status_repository,
                item=item,
                now=finished_at,
            )
            completed = await import_repository.record_item_outcome(
                item_id=item.item_id,
                raw_posting_id=item.raw_posting_id,
                worker_id=item.worker_id,
                attempt_count=item.attempt_count,
                succeeded=True,
                now=finished_at,
            )
            if not completed:
                raise RuntimeError("保存抽取结果时岗位明细所有权丢失")
            await session.commit()
            return True, False, wait_ms, _elapsed_ms(save_started_at)

    async def _store_failure(
        self,
        *,
        task_id: str,
        item: ClaimedImportWorkItem,
        error: JobExtractionError | JobQualityEvaluationError,
        error_code: str,
        latency_ms: int,
    ) -> tuple[bool, float, float]:
        finished_at = datetime.now(UTC)
        error_message = str(error)[:_MAX_ERROR_MESSAGE_LENGTH]
        run = ExtractionRun(
            extraction_id=f"ext_{uuid4().hex}",
            raw_posting_id=item.raw_posting_id,
            cleaned_posting_id=item.cleaned_posting_id,
            model_name=self._extractor.model_name,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            extraction_fingerprint=self._fingerprint(item),
            status=ExtractionStatus.FAILED.value,
            error_message=error_message,
            latency_ms=latency_ms,
            finished_at=finished_at,
        )
        save_started_at = perf_counter()
        async with self._database_session(
            operation="save_failure",
            task_id=task_id,
            job_id=_stable_id("job", item.source_id, item.external_id),
            attempt_count=item.attempt_count,
        ) as (session, wait_ms):
            import_repository = self._import_repository_factory(session)
            extraction_repository = self._extraction_repository_factory(session)
            active_claim = await import_repository.lock_active_item_claim(
                item_id=item.item_id,
                worker_id=item.worker_id,
                attempt_count=item.attempt_count,
                now=datetime.now(UTC),
            )
            if not active_claim:
                self._lease_expirations += 1
                return False, wait_ms, _elapsed_ms(save_started_at)
            extraction_repository.add_run(run)
            completed = await import_repository.record_item_outcome(
                item_id=item.item_id,
                raw_posting_id=item.raw_posting_id,
                worker_id=item.worker_id,
                attempt_count=item.attempt_count,
                succeeded=False,
                now=finished_at,
                error_code=error_code,
                error_message=error_message,
            )
            if not completed:
                raise RuntimeError("保存抽取失败状态时岗位明细所有权丢失")
            await session.commit()
            return True, wait_ms, _elapsed_ms(save_started_at)

    async def _recover_processing_failure(
        self,
        *,
        task_id: str,
        item: ClaimedImportWorkItem,
        error: Exception,
    ) -> bool:
        error_message = (f"岗位抽取处理异常：{type(error).__name__}: {error}")[
            :_MAX_ERROR_MESSAGE_LENGTH
        ]
        async with self._database_session(
            operation="recover_failure",
            task_id=task_id,
            job_id=_stable_id("job", item.source_id, item.external_id),
            attempt_count=item.attempt_count,
        ) as (session, _wait_ms):
            now = datetime.now(UTC)
            repository = self._import_repository_factory(session)
            recovered = await repository.record_processing_failure(
                item_id=item.item_id,
                raw_posting_id=item.raw_posting_id,
                worker_id=item.worker_id,
                attempt_count=item.attempt_count,
                now=now,
                error_code=_UNEXPECTED_PROCESSING_ERROR_CODE,
                error_message=error_message,
            )
            await session.commit()
        if recovered:
            return True
        else:
            self._lease_expirations += 1
            logger.warning(
                "Import item recovery skipped after lease ownership changed: "
                "task_id={}, job_id={}, worker_id={}, attempt_count={}",
                task_id,
                _stable_id("job", item.source_id, item.external_id),
                item.worker_id,
                item.attempt_count,
            )
            return False

    async def _refresh_task(self, task_id: str) -> None:
        became_terminal = False
        async with self._database_session(
            operation="refresh_task",
            task_id=task_id,
            job_id="batch",
            attempt_count=0,
        ) as (session, _wait_ms):
            repository = self._import_repository_factory(session)
            became_terminal = await repository.refresh_task_progress(task_id)
            if became_terminal:
                self._outbox_repository_factory(
                    session
                ).enqueue_skill_resolution_requested(task_id)
            await session.commit()
        if became_terminal and self._skill_resolution_notifier is not None:
            self._skill_resolution_notifier()

    async def _release_task_claim(
        self,
        claim: ImportTaskClaim,
    ) -> None:
        async with self._database_session(
            operation="release_task",
            task_id=claim.task_id,
            job_id="batch",
            attempt_count=claim.attempt_count,
        ) as (session, _wait_ms):
            repository = self._import_repository_factory(session)
            released = await repository.release_task_claim(
                claim.task_id,
                worker_id=self._worker_id,
                attempt_count=claim.attempt_count,
                now=datetime.now(UTC),
            )
            await session.commit()
        if not released:
            logger.warning(
                "Import worker claim was not released because ownership changed: "
                "task_id={}, job_id=batch, worker_id={}, attempt_count={}",
                claim.task_id,
                self._worker_id,
                claim.attempt_count,
            )

    async def _release_item_claim(
        self,
        item: ClaimedImportWorkItem,
        *,
        job_id: str,
    ) -> None:
        async with self._database_session(
            operation="release_item",
            task_id=item.task_id,
            job_id=job_id,
            attempt_count=item.attempt_count,
        ) as (session, _wait_ms):
            repository = self._import_repository_factory(session)
            released = await repository.release_item_claim(
                item_id=item.item_id,
                worker_id=item.worker_id,
                attempt_count=item.attempt_count,
                now=datetime.now(UTC),
            )
            await session.commit()
        logger.info(
            "Import item cancellation cleanup: task_id={}, job_id={}, "
            "worker_id={}, attempt_count={}, released={}",
            item.task_id,
            job_id,
            item.worker_id,
            item.attempt_count,
            released,
        )

    async def _maintain_task_lease(
        self,
        claim: ImportTaskClaim,
        lease_lost: asyncio.Event,
    ) -> None:
        while True:
            await asyncio.sleep(self._lease_renew_interval)
            try:
                async with self._database_session(
                    operation="renew_task_lease",
                    task_id=claim.task_id,
                    job_id="batch",
                    attempt_count=claim.attempt_count,
                ) as (session, _wait_ms):
                    now = datetime.now(UTC)
                    repository = self._import_repository_factory(session)
                    renewed = await repository.renew_task_lease(
                        claim.task_id,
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
                    "Import task lease renewal failed: task_id={}, job_id=batch, "
                    "worker_id={}, attempt_count={}, error_type={}",
                    claim.task_id,
                    self._worker_id,
                    claim.attempt_count,
                    type(error).__name__,
                )
                continue
            if not renewed:
                self._lease_expirations += 1
                lease_lost.set()
                logger.warning(
                    "Import task lease ownership lost: task_id={}, job_id=batch, "
                    "worker_id={}, attempt_count={}, lease_expirations={}",
                    claim.task_id,
                    self._worker_id,
                    claim.attempt_count,
                    self._lease_expirations,
                )
                return

    async def _maintain_item_lease(
        self,
        item: ClaimedImportWorkItem,
        *,
        job_id: str,
        lease_lost: asyncio.Event,
    ) -> None:
        while True:
            await asyncio.sleep(self._lease_renew_interval)
            try:
                async with self._database_session(
                    operation="renew_item_lease",
                    task_id=item.task_id,
                    job_id=job_id,
                    attempt_count=item.attempt_count,
                ) as (session, _wait_ms):
                    now = datetime.now(UTC)
                    repository = self._import_repository_factory(session)
                    renewed = await repository.renew_item_lease(
                        item_id=item.item_id,
                        worker_id=item.worker_id,
                        attempt_count=item.attempt_count,
                        now=now,
                        locked_until=now + self._lease_duration,
                    )
                    await session.commit()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.error(
                    "Import item lease renewal failed: task_id={}, job_id={}, "
                    "worker_id={}, attempt_count={}, error_type={}",
                    item.task_id,
                    job_id,
                    item.worker_id,
                    item.attempt_count,
                    type(error).__name__,
                )
                continue
            if not renewed:
                self._lease_expirations += 1
                lease_lost.set()
                logger.warning(
                    "Import item lease ownership lost: task_id={}, job_id={}, "
                    "worker_id={}, attempt_count={}, lease_expirations={}",
                    item.task_id,
                    job_id,
                    item.worker_id,
                    item.attempt_count,
                    self._lease_expirations,
                )
                return

    @asynccontextmanager
    async def _database_session(
        self,
        *,
        operation: str,
        task_id: str,
        job_id: str,
        attempt_count: int,
    ) -> AsyncIterator[tuple[AsyncSession, float]]:
        wait_started_at = perf_counter()
        async with self._db_semaphore:
            slot_wait_ms = _elapsed_ms(wait_started_at)
            connection_wait_ms = 0.0
            operation_started_at = perf_counter()
            try:
                async with self._session_factory() as session:
                    workspace_id = self._workspace_id.get()
                    if workspace_id is not None:
                        set_workspace_scope(session, workspace_id)
                    else:
                        set_workspace_scope_bypass(session)
                    connection_wait_started_at = perf_counter()
                    await session.connection()
                    connection_wait_ms = _elapsed_ms(connection_wait_started_at)
                    yield session, slot_wait_ms + connection_wait_ms
            finally:
                logger.debug(
                    "Import database operation complete: operation={}, task_id={}, "
                    "job_id={}, worker_id={}, attempt_count={}, "
                    "db_slot_wait_ms={}, db_connection_wait_ms={}, db_wait_ms={}, "
                    "db_operation_ms={}, postgres_pool={}",
                    operation,
                    task_id,
                    job_id,
                    self._worker_id,
                    attempt_count,
                    slot_wait_ms,
                    connection_wait_ms,
                    slot_wait_ms + connection_wait_ms,
                    _elapsed_ms(operation_started_at),
                    self._pool_status(),
                )

    def _fingerprint(
        self,
        item: ImportWorkItem | ClaimedImportWorkItem,
    ) -> str:
        return build_extraction_fingerprint(
            content_hash=item.content_hash,
            model_name=self._extractor.model_name,
            runtime_provider=self._extractor.runtime_provider,
            endpoint_hostname=self._extractor.endpoint_hostname,
            route_config_version=self._extractor.route_config_version,
            output_strategy=self._extractor.output_strategy,
            runtime_version=self._extractor.runtime_version,
            graph_version=self._extractor.graph_version,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            normalizer_version=NORMALIZER_VERSION,
            extractor_version=self._extractor.extractor_version,
        )

    async def _persist_quality_evidence(
        self,
        *,
        repository: JobComprehensiveQualityRepository,
        workspace_id: str,
        outcome: _ComprehensiveQualityOutcome,
    ) -> None:
        result = outcome.result
        corpus = outcome.corpus
        corpus_snapshot_id = result.content_provenance.corpus_snapshot_id
        if corpus_snapshot_id is None or corpus_snapshot_id != corpus.snapshot_id:
            raise JobQualityEvaluationError("v3 评分缺少 corpus_snapshot_id")
        await repository.ensure_corpus_and_relations(
            workspace_id=workspace_id,
            corpus=corpus,
            relations=outcome.relations,
        )
        if outcome.embedding is not None and self._embedding_index is not None:
            await repository.upsert_embedding_projection_states(
                workspace_id=workspace_id,
                states=tuple(
                    EmbeddingProjectionResult(
                        raw_posting_id=artifact.raw_posting_id,
                        projection_hash=artifact.projection_hash,
                        projection_version=PROJECTION_VERSION,
                        embedding_model=self._embedding_index.model_name,
                        embedding_dimension=self._embedding_index.dimension,
                        qdrant_collection=outcome.embedding.collection_name,
                        qdrant_point_id=artifact.qdrant_point_id,
                        projection_status="indexed",
                        indexed_at=result.score_as_of,
                    )
                    for artifact in outcome.embedding.projections
                ),
            )

    def _build_quality_evaluation(
        self,
        *,
        item: ClaimedImportWorkItem,
        extraction_id: str,
        job_version_id: str,
        static_outcome: JobQualityEvaluationOutcome,
        result: JobComprehensiveEvaluationResult,
        evaluation_id: str,
    ) -> JobQualityEvaluation:
        scores = result.scores
        usage = result.usage
        return JobQualityEvaluation(
            workspace_id=self._required_workspace_id(),
            evaluation_id=evaluation_id,
            raw_posting_id=item.raw_posting_id,
            cleaned_posting_id=item.cleaned_posting_id,
            extraction_id=extraction_id,
            job_version_id=job_version_id,
            status_observation_id=result.status.status_observation_id,
            corpus_snapshot_id=result.content_provenance.corpus_snapshot_id,
            rubric_version=result.rubric_version,
            schema_version=result.schema_version,
            score_scope=result.score_scope,
            score_status=result.score_status,
            score_policy_version=result.versions.score_policy_version,
            score_as_of=result.score_as_of,
            valid_until=result.valid_until,
            data_record_score=_decimal_score(scores.data_record_score),
            content_quality_score=_decimal_score(scores.content_quality_score),
            extraction_evidence_score=_decimal_score(scores.extraction_evidence_score),
            temporal_score=_decimal_score(scores.temporal_score),
            content_independence_score=_decimal_score(
                scores.content_independence_score
            ),
            jd_snapshot_quality_score=_decimal_score(scores.jd_snapshot_quality_score),
            jd_overall_score=_decimal_score(scores.jd_overall_score),
            graph_eligibility=usage.graph_eligibility,
            allow_formal_graph_publish=usage.allow_formal_graph_publish,
            model_name=self._quality_evaluator.model_name,
            prompt_version=self._quality_evaluator.prompt_version,
            evaluator_version=self._quality_evaluator.evaluator_version,
            llm_assessment=static_outcome.llm_assessment.model_dump(mode="json"),
            evaluation_result=result.model_dump(mode="json"),
            raw_response=static_outcome.raw_response,
            input_tokens=static_outcome.input_tokens,
            output_tokens=static_outcome.output_tokens,
            latency_ms=static_outcome.latency_ms,
        )

    async def _enroll_status_refresh(
        self,
        *,
        repository: JobStatusRepository,
        item: ClaimedImportWorkItem,
        now: datetime,
    ) -> None:
        enrollment = (
            RefreshEnrollment(
                refreshability="disabled",
                normalized_source_url=None,
                status="suspended",
                next_refresh_at=None,
                disabled_reason=DISCOVERY_LISTING_MONITORED_REASON,
            )
            if item.import_origin == ImportTaskOrigin.DISCOVERY.value
            else build_refresh_enrollment(
                item.source_url,
                now=now,
            )
        )
        await repository.upsert_refresh_state(
            workspace_id=self._required_workspace_id(),
            raw_posting_id=item.raw_posting_id,
            enrollment=enrollment,
            now=now,
        )

    def _log_item_completion(
        self,
        *,
        task_id: str,
        job_id: str,
        item: ClaimedImportWorkItem,
        outcome: str,
        llm_wait_ms: float,
        db_read_wait_ms: float,
        db_read_ms: float,
        llm_ms: float,
        db_save_wait_ms: float,
        db_save_ms: float,
        task_started_at: float,
    ) -> None:
        logger.info(
            "Import item completed: task_id={}, job_id={}, worker_id={}, "
            "attempt_count={}, outcome={}, active_tasks={}, waiting_llm={}, "
            "active_llm={}, db_read_wait_ms={}, db_read_ms={}, llm_wait_ms={}, "
            "llm_ms={}, db_save_wait_ms={}, db_save_ms={}, task_total_ms={}, "
            "claim_failures={}, lease_expirations={}, retry_count={}, "
            "postgres_pool={}",
            task_id,
            job_id,
            item.worker_id,
            item.attempt_count,
            outcome,
            self._active_tasks,
            self._waiting_llm,
            self._active_llm,
            db_read_wait_ms,
            db_read_ms,
            llm_wait_ms,
            llm_ms,
            db_save_wait_ms,
            db_save_ms,
            _elapsed_ms(task_started_at),
            self._claim_failures,
            self._lease_expirations,
            self._task_retries,
            self._pool_status(),
        )

    def _pool_status(self) -> str:
        factory_options = getattr(self._session_factory, "kw", {})
        engine = (
            factory_options.get("bind") if isinstance(factory_options, dict) else None
        )
        pool = getattr(engine, "pool", None)
        status = getattr(pool, "status", None)
        return str(status()) if callable(status) else "unavailable"

    def _required_workspace_id(self) -> str:
        workspace_id = self._workspace_id.get()
        if workspace_id is None:
            raise JobQualityEvaluationError("JD 评分缺少 Workspace 上下文")
        return workspace_id

    @staticmethod
    async def _shield_cleanup(
        cleanup: Coroutine[Any, Any, None],
    ) -> None:
        cleanup_task = asyncio.create_task(cleanup)
        try:
            await asyncio.shield(cleanup_task)
        except asyncio.CancelledError:
            with suppress(Exception):
                await cleanup_task


def _build_evidences(
    *,
    extraction_id: str,
    item: ImportWorkItem | ClaimedImportWorkItem,
    outcome: JobExtractionOutcome,
    extractor_version: str,
) -> list[Evidence]:
    document = _CLEANING_RESULT_ADAPTER.validate_python(item.cleaning_result)
    segments = {segment.segment_id: segment for segment in document.segments}
    confidence_by_segment: dict[str, float] = {}
    for segment_id, confidence in outcome.result.evidence_references():
        if segment_id not in segments:
            raise ValueError(f"抽取结果引用了不存在的 segment: {segment_id}")
        confidence_by_segment[segment_id] = max(
            confidence,
            confidence_by_segment.get(segment_id, 0),
        )

    return [
        Evidence(
            evidence_id=f"ev_{uuid4().hex}",
            extraction_id=extraction_id,
            raw_posting_id=item.raw_posting_id,
            cleaned_posting_id=item.cleaned_posting_id,
            segment_id=segment_id,
            text_span=segments[segment_id].text,
            source_text=segments[segment_id].source_text,
            source_order=segments[segment_id].source_order,
            confidence=confidence,
            extractor_version=extractor_version,
        )
        for segment_id, confidence in sorted(
            confidence_by_segment.items(),
            key=lambda pair: (segments[pair[0]].source_order, pair[0]),
        )
    ]


def _llm_error_code(error: Exception) -> str:
    messages: list[str] = []
    current: BaseException | None = error
    quality_failure = False
    while current is not None:
        quality_failure = quality_failure or isinstance(
            current,
            JobQualityEvaluationError,
        )
        messages.append(f"{type(current).__name__}: {current}".lower())
        current = current.__cause__ or current.__context__
    detail = " ".join(messages)
    if "timeout" in detail or "超时" in detail:
        return "JD_QUALITY_SCORING_TIMEOUT" if quality_failure else "LLM_TIMEOUT"
    if "429" in detail or "rate limit" in detail or "限流" in detail:
        return (
            "JD_QUALITY_SCORING_RATE_LIMITED" if quality_failure else "LLM_RATE_LIMITED"
        )
    if any(
        marker in detail
        for marker in (
            "validation",
            "invalid output",
            "unexpected model behavior",
            "不符合契约",
            "格式",
        )
    ):
        return (
            "JD_QUALITY_SCORING_INVALID_OUTPUT"
            if quality_failure
            else "LLM_INVALID_OUTPUT"
        )
    if quality_failure:
        return "JD_QUALITY_SCORING_FAILED"
    return "LLM_EXTRACTION_FAILED"


def _restore_extraction_outcome(
    run: ExtractionRun,
) -> JobExtractionOutcome | None:
    if not isinstance(run.parsed_result, dict):
        return None
    try:
        result = JobExtractionResult.model_validate(run.parsed_result)
    except Exception:
        return None
    return JobExtractionOutcome(
        result=result,
        raw_response=run.raw_response or {},
        input_tokens=run.input_tokens or 0,
        output_tokens=run.output_tokens or 0,
        latency_ms=run.latency_ms or 0,
    )


def _elapsed_ms(started_at: float) -> float:
    return round((perf_counter() - started_at) * 1000, 2)


async def _cancel_tasks(*tasks: asyncio.Task[Any]) -> None:
    for task in tasks:
        if task.done():
            if not task.cancelled():
                task.exception()
            continue
        await cancel_and_wait(task)


async def _cancel_task_when_event_is_set(
    event: asyncio.Event,
    task: asyncio.Task[Any],
    *,
    reason: object,
) -> None:
    await event.wait()
    task.cancel(reason)


def _decimal_score(value: float | None) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None


def _stable_id(prefix: str, *parts: str) -> str:
    value = "\x1f".join(parts).encode("utf-8")
    return f"{prefix}_{sha256(value).hexdigest()[:32]}"


__all__ = ["ImportWorker"]
