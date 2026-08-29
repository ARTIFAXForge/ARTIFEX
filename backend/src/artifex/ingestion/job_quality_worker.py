from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import os
import re
import socket
from typing import Any, Mapping
from uuid import uuid4

from loguru import logger
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.async_wait import cancel_and_wait, wait_for_event
from artifex.core.retry import capped_exponential_backoff
from artifex.core.settings import Settings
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
from artifex.extraction import (
    EXTRACTOR_VERSION,
    JobExtractionOutcome,
    JobExtractionResult,
)
from artifex.extraction.job_posting import ExtractedSkill, SupportedText
from artifex.extraction.revisions import NORMALIZER_VERSION
from artifex.llm import LLMCapacityLimiter
from artifex.models.data_source import DataSource
from artifex.models.enums import ReviewStatus
from artifex.models.extraction import (
    Evidence,
    ExtractionRevision,
    ExtractionRun,
    ExtractionStatus,
)
from artifex.models.import_task import CleanedJobPosting
from artifex.models.job import Job, JobVersion, JobVersionSource
from artifex.models.job_quality import JobQualityEvaluation
from artifex.models.outbox import OutboxEvent, OutboxEventType, OutboxStatus
from artifex.models.raw_job_posting import RawJobPosting
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.job_comprehensive_quality import (
    EmbeddingProjectionResult,
    JobComprehensiveQualityRepository,
)
from artifex.storage.postgres.job_quality import JobQualityEvaluationRepository
from artifex.storage.postgres.job_status import (
    JobStatusRepository,
    status_observation_input,
)
from artifex.storage.postgres.outbox import OutboxEventClaim, OutboxRepository
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)
from artifex.storage.qdrant import (
    EmbeddingRecallOutcome,
    JobContentEmbeddingError,
    JobContentEmbeddingIndex,
)


_DEFAULT_RETRY_BASE_SECONDS = 5.0
_DEFAULT_RETRY_MAX_SECONDS = 300.0
_FAILED_SCORING_RECOVERY_BATCH_SIZE = 100
_TRANSIENT_PROVIDER_ERROR_MARKERS = (
    "rate limit",
    "ratelimiterror",
    "429",
    "限流",
    "timeout",
    "timed out",
    "超时",
    "apiconnectionerror",
    "connection error",
    "service unavailable",
    "temporarily unavailable",
)
_RATE_LIMIT_RESET_PATTERN = re.compile(
    r"(?:x[-_]?ratelimit[-_]?reset|rate[-_]?limit[-_]?reset)"
    r"[\"']?\s*[:=]\s*[\"']?([0-9]{10,13})",
    re.IGNORECASE,
)

OutboxRepositoryFactory = Callable[[AsyncSession], OutboxRepository]


class NonRetryableJobQualityScoringError(ValueError):
    """Raised when a scoring event cannot be interpreted or has no target."""


@dataclass(frozen=True, slots=True)
class _EvidenceSnapshot:
    evidence_id: str
    segment_id: str
    start_offset: int | None
    end_offset: int | None
    text_span: str
    source_text: str
    source_order: int
    confidence: float
    extractor_version: str


@dataclass(frozen=True, slots=True)
class _BaseRunSnapshot:
    extraction_id: str
    model_name: str
    prompt_version: str
    parsed_result: dict[str, Any] | None
    raw_response: dict[str, Any]
    input_tokens: int
    output_tokens: int
    latency_ms: int


@dataclass(frozen=True, slots=True)
class _SourceSnapshot:
    raw_posting_id: str
    source_id: str
    external_id: str
    title: str
    company: str | None
    location: str | None
    raw_text: str
    source_url: str | None
    raw_content_hash: str
    published_at: datetime | None
    collected_at: datetime
    source_name: str
    source_type: str
    cleaned_posting_id: str
    cleaned_content_hash: str
    canonical_raw_posting_id: str | None
    dedup_status: str
    cleaning_result: dict[str, Any]
    base_run: _BaseRunSnapshot | None
    evidences: tuple[_EvidenceSnapshot, ...]


@dataclass(frozen=True, slots=True)
class _ComprehensiveQualityOutcome:
    evaluation_id: str
    result: JobComprehensiveEvaluationResult
    corpus: QualityCorpusSnapshot
    relations: tuple[ContentRelationAssessment, ...]
    embedding: EmbeddingRecallOutcome | None


class JobQualityScoringWorker:
    """Score a newly published job version from a durable outbox event.

    The LLM and Qdrant calls happen after the event lease is committed and the
    lease is renewed in a separate short transaction. PostgreSQL remains the
    source of truth for the version, source binding, extraction snapshot, and
    immutable quality evaluation.
    """

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        quality_evaluator: JobQualityEvaluator,
        settings: Settings,
        *,
        embedding_index: JobContentEmbeddingIndex | None = None,
        llm_capacity_limiter: LLMCapacityLimiter | None = None,
        outbox_repository_factory: OutboxRepositoryFactory = OutboxRepository,
        worker_id: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._quality_evaluator = quality_evaluator
        self._embedding_index = embedding_index
        self._outbox_repository_factory = outbox_repository_factory
        self._poll_interval = settings.import_worker_poll_interval_seconds
        self._lease_duration = timedelta(seconds=settings.extraction_lease_seconds)
        self._lease_renew_interval = settings.extraction_lease_renew_interval_seconds
        self._max_retries = max(
            settings.llm_profile("job_quality").max_retries + 1,
            1,
        )
        self._quality_lexical_threshold = settings.job_quality_lexical_threshold
        self._quality_trigram_recall_threshold = (
            getattr(settings, "job_quality_trigram_recall_threshold", 0.30)
        )
        self._quality_lexical_candidate_limit = (
            getattr(settings, "job_quality_lexical_candidate_limit", 100)
        )
        self._llm_semaphore = (
            llm_capacity_limiter.semaphore
            if llm_capacity_limiter is not None
            else asyncio.Semaphore(settings.llm_concurrency)
        )
        self._retry_base = _DEFAULT_RETRY_BASE_SECONDS
        self._retry_max = _DEFAULT_RETRY_MAX_SECONDS
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:job-quality:{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()

    async def run(self) -> None:
        logger.info("Job quality scoring worker started: worker_id={}", self._worker_id)
        try:
            try:
                recovered = await self._recover_failed_scoring_events()
                if recovered:
                    logger.info(
                        "Recovered failed current job-version quality scoring events: "
                        "count={}",
                        recovered,
                    )
            except Exception:
                logger.exception("Failed to recover job quality scoring events")
            while not self._stop_event.is_set():
                try:
                    processed_event = await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Job quality scoring worker iteration failed")
                    processed_event = False
                if not processed_event:
                    await wait_for_event(
                        self._stop_event,
                        timeout=self._poll_interval,
                    )
        finally:
            logger.info("Job quality scoring worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def _recover_failed_scoring_events(self) -> int:
        """Retry failed scores only for still-current, source-backed job versions."""

        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            repository = self._outbox_repository_factory(session)
            now = datetime.now(UTC)
            event_job_version_id = OutboxEvent.payload["job_version_id"].as_string()
            event_revision_id = OutboxEvent.payload["revision_id"].as_string()
            has_source = (
                select(JobVersionSource.raw_posting_id)
                .where(
                    JobVersionSource.workspace_id == OutboxEvent.workspace_id,
                    JobVersionSource.job_version_id == JobVersion.job_version_id,
                )
                .exists()
            )
            already_scored = (
                select(JobQualityEvaluation.evaluation_id)
                .where(
                    JobQualityEvaluation.workspace_id == OutboxEvent.workspace_id,
                    JobQualityEvaluation.job_version_id == JobVersion.job_version_id,
                )
                .exists()
            )
            statement = (
                select(OutboxEvent)
                .join(
                    JobVersion,
                    (JobVersion.workspace_id == OutboxEvent.workspace_id)
                    & (JobVersion.job_version_id == event_job_version_id)
                    & (JobVersion.job_id == OutboxEvent.aggregate_id),
                )
                .join(
                    Job,
                    (Job.workspace_id == OutboxEvent.workspace_id)
                    & (Job.job_id == JobVersion.job_id),
                )
                .where(
                    OutboxEvent.event_type
                    == OutboxEventType.JOB_QUALITY_SCORING_REQUESTED.value,
                    OutboxEvent.status == OutboxStatus.FAILED.value,
                    or_(
                        OutboxEvent.last_error.is_(None),
                        ~OutboxEvent.last_error.like(
                            "NonRetryableJobQualityScoringError:%"
                        ),
                    ),
                    Job.status == ReviewStatus.PUBLISHED.value,
                    Job.current_version == JobVersion.version,
                    Job.current_extraction_revision_id == event_revision_id,
                    JobVersion.review_status == ReviewStatus.PUBLISHED.value,
                    has_source,
                    ~already_scored,
                )
                .order_by(OutboxEvent.created_at, OutboxEvent.event_id)
                .limit(_FAILED_SCORING_RECOVERY_BATCH_SIZE)
                .with_for_update(of=OutboxEvent, skip_locked=True)
            )
            try:
                events = tuple((await session.scalars(statement)).all())
                if not events:
                    await session.rollback()
                    return 0
                for event in events:
                    provider_delay = _provider_reset_delay(
                        event.last_error or "",
                        now=now,
                    )
                    repository.requeue_failed(
                        event,
                        retry_delay=provider_delay or timedelta(0),
                        now=now,
                    )
                await session.commit()
                return len(events)
            except BaseException:
                await session.rollback()
                raise

    async def run_once(self) -> bool:
        claim = await self._claim_next_event()
        if claim is None:
            return False

        lease_lost = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._maintain_event_lease(claim, lease_lost),
            name=f"artifex-job-quality-lease-{claim.event_id}",
        )
        processing = asyncio.create_task(
            self._process_event(claim),
            name=f"artifex-job-quality-work-{claim.event_id}",
        )
        lost_waiter = asyncio.create_task(lease_lost.wait())
        try:
            done, _ = await asyncio.wait(
                (processing, lost_waiter),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if lost_waiter in done and lease_lost.is_set() and not processing.done():
                await _cancel_tasks(processing, heartbeat, lost_waiter)
                logger.warning(
                    "Job quality scoring cancelled after lease ownership changed: "
                    "event_id={}, worker_id={}, attempt_count={}",
                    claim.event_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return True
            await processing
        except asyncio.CancelledError:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._shield_cleanup(self._release_claim(claim))
            raise
        except Exception as error:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._record_failure(claim, error)
            logger.warning(
                "Job quality scoring event failed: event_id={}, retry_count={}, "
                "error_type={}, error={}",
                claim.event_id,
                claim.retry_count,
                type(error).__name__,
                error,
            )
        else:
            await _cancel_tasks(heartbeat, lost_waiter)
            processed = await self._mark_processed(claim)
            if not processed:
                logger.warning(
                    "Job quality scoring success lost event lease: event_id={}, "
                    "attempt_count={}",
                    claim.event_id,
                    claim.attempt_count,
                )
        return True

    async def _claim_next_event(self) -> OutboxEventClaim | None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            repository = self._outbox_repository_factory(session)
            try:
                claim = await repository.claim_next_event_with_lease(
                    event_types=(OutboxEventType.JOB_QUALITY_SCORING_REQUESTED,),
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

    async def _process_event(self, event: OutboxEventClaim) -> None:
        job_id = _required_string(event.payload, "job_id")
        job_version_id = _required_string(event.payload, "job_version_id")
        revision_id = _required_string(event.payload, "revision_id")
        if event.aggregate_type != "job" or event.aggregate_id != job_id:
            raise NonRetryableJobQualityScoringError(
                "job quality scoring event aggregate does not match its payload"
            )

        revision_payload, sources = await self._load_event_snapshot(
            workspace_id=event.workspace_id,
            job_id=job_id,
            job_version_id=job_version_id,
            revision_id=revision_id,
        )
        if not sources:
            logger.info(
                "Job version quality scoring skipped without raw source: "
                "job_id={}, job_version_id={}",
                job_id,
                job_version_id,
            )
            return

        async with self._llm_semaphore:
            for source in sources:
                persisted = await self._score_source(
                    claim=event,
                    workspace_id=event.workspace_id,
                    job_id=job_id,
                    job_version_id=job_version_id,
                    revision_id=revision_id,
                    revision_payload=revision_payload,
                    source=source,
                )
                if not persisted:
                    logger.warning(
                        "Job quality scoring write skipped after lease ownership "
                        "changed: event_id={}, worker_id={}, attempt_count={}",
                        event.event_id,
                        self._worker_id,
                        event.attempt_count,
                    )
                    return

    async def _load_event_snapshot(
        self,
        *,
        workspace_id: str,
        job_id: str,
        job_version_id: str,
        revision_id: str,
    ) -> tuple[dict[str, Any], tuple[_SourceSnapshot, ...]]:
        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            revision = await session.scalar(
                select(ExtractionRevision).where(
                    ExtractionRevision.revision_id == revision_id,
                    ExtractionRevision.job_id == job_id,
                )
            )
            version = await session.scalar(
                select(JobVersion).where(
                    JobVersion.job_version_id == job_version_id,
                    JobVersion.job_id == job_id,
                )
            )
            if revision is None or version is None:
                raise NonRetryableJobQualityScoringError(
                    "评分事件引用的抽取修订或岗位版本不存在"
                )

            rows = (
                await session.execute(
                    select(RawJobPosting, CleanedJobPosting, DataSource)
                    .join(
                        CleanedJobPosting,
                        CleanedJobPosting.raw_posting_id
                        == RawJobPosting.raw_posting_id,
                    )
                    .join(DataSource, DataSource.source_id == RawJobPosting.source_id)
                    .join(
                        JobVersionSource,
                        JobVersionSource.raw_posting_id
                        == RawJobPosting.raw_posting_id,
                    )
                    .where(JobVersionSource.job_version_id == job_version_id)
                    .order_by(RawJobPosting.raw_posting_id)
                )
            ).all()
            sources: list[_SourceSnapshot] = []
            revision_payload = dict(revision.payload)
            payload_evidence_ids = _payload_evidence_ids(revision_payload)
            raw_ids = tuple(raw.raw_posting_id for raw, _, _ in rows)
            base_runs_by_raw_id: dict[str, ExtractionRun] = {}
            evidences_by_raw_id: dict[str, list[Evidence]] = {}
            if raw_ids:
                ranked_runs = (
                    select(
                        ExtractionRun.extraction_id.label("extraction_id"),
                        func.row_number()
                        .over(
                            partition_by=ExtractionRun.raw_posting_id,
                            order_by=(
                                ExtractionRun.created_at.desc(),
                                ExtractionRun.extraction_id.desc(),
                            ),
                        )
                        .label("run_rank"),
                    )
                    .where(
                        ExtractionRun.raw_posting_id.in_(raw_ids),
                        ExtractionRun.status == ExtractionStatus.SUCCEEDED.value,
                        (ExtractionRun.job_version_id.is_(None))
                        | (ExtractionRun.job_version_id != job_version_id),
                    )
                    .subquery()
                )
                base_run_rows = tuple(
                    (
                        await session.scalars(
                            select(ExtractionRun)
                            .join(
                                ranked_runs,
                                ranked_runs.c.extraction_id
                                == ExtractionRun.extraction_id,
                            )
                            .where(ranked_runs.c.run_rank == 1)
                        )
                    ).all()
                )
                base_runs_by_raw_id = {
                    run.raw_posting_id: run for run in base_run_rows
                }
                base_raw_ids = tuple(base_runs_by_raw_id)
                missing_base_raw_ids = tuple(
                    raw_id for raw_id in raw_ids if raw_id not in base_runs_by_raw_id
                )
                evidence_filters = []
                if base_raw_ids:
                    evidence_filters.append(
                        and_(
                            Evidence.raw_posting_id.in_(base_raw_ids),
                            Evidence.extraction_id.in_(
                                tuple(
                                    base_runs_by_raw_id[raw_id].extraction_id
                                    for raw_id in base_raw_ids
                                )
                            ),
                        )
                    )
                if missing_base_raw_ids:
                    missing_filter = Evidence.raw_posting_id.in_(
                        missing_base_raw_ids
                    )
                    if payload_evidence_ids:
                        missing_filter = and_(
                            missing_filter,
                            Evidence.evidence_id.in_(payload_evidence_ids),
                        )
                    evidence_filters.append(missing_filter)
                if evidence_filters:
                    evidence_rows = tuple(
                        (
                            await session.scalars(
                                select(Evidence)
                                .where(or_(*evidence_filters))
                                .order_by(
                                    Evidence.raw_posting_id.asc(),
                                    Evidence.source_order.asc(),
                                    Evidence.evidence_id.asc(),
                                )
                            )
                        ).all()
                    )
                    for evidence in evidence_rows:
                        evidences_by_raw_id.setdefault(
                            evidence.raw_posting_id,
                            [],
                        ).append(evidence)
            for raw, cleaned, data_source in rows:
                base_run_row = base_runs_by_raw_id.get(raw.raw_posting_id)
                base_run = (
                    _base_run_snapshot(base_run_row)
                    if base_run_row is not None
                    else None
                )
                evidence_rows = evidences_by_raw_id.get(raw.raw_posting_id, [])
                sources.append(
                    _SourceSnapshot(
                        raw_posting_id=raw.raw_posting_id,
                        source_id=raw.source_id,
                        external_id=raw.external_id,
                        title=raw.title,
                        company=raw.company,
                        location=raw.location,
                        raw_text=raw.raw_text,
                        source_url=raw.source_url,
                        raw_content_hash=raw.content_hash,
                        published_at=raw.published_at,
                        collected_at=raw.collected_at,
                        source_name=data_source.name,
                        source_type=data_source.source_type,
                        cleaned_posting_id=cleaned.cleaned_posting_id,
                        cleaned_content_hash=cleaned.content_hash,
                        canonical_raw_posting_id=cleaned.canonical_raw_posting_id,
                        dedup_status=cleaned.dedup_status,
                        cleaning_result=dict(cleaned.cleaning_result),
                        base_run=base_run,
                        evidences=tuple(_evidence_snapshot(row) for row in evidence_rows),
                    )
                )
            await session.rollback()
            return revision_payload, tuple(sources)

    async def _score_source(
        self,
        *,
        claim: OutboxEventClaim,
        workspace_id: str,
        job_id: str,
        job_version_id: str,
        revision_id: str,
        revision_payload: Mapping[str, Any],
        source: _SourceSnapshot,
    ) -> bool:
        extraction = _revision_extraction_outcome(
            revision_payload,
            source=source,
        )
        if extraction is None:
            logger.info(
                "Job version quality scoring skipped without scorable skills: "
                "job_id={}, job_version_id={}, raw_posting_id={}",
                job_id,
                job_version_id,
                source.raw_posting_id,
            )
            return True

        context = JobQualityEvaluationContext(
            jd_id=job_id,
            raw_posting_id=source.raw_posting_id,
            cleaned_posting_id=source.cleaned_posting_id,
            source_id=source.source_id,
            external_id=source.external_id,
            title=source.title,
            company=source.company,
            location=source.location,
            raw_text=source.raw_text,
            source_url=source.source_url,
            raw_content_hash=source.raw_content_hash,
            published_at=source.published_at,
            collected_at=source.collected_at,
            source_name=source.source_name,
            source_type=source.source_type,
            cleaned_content_hash=source.cleaned_content_hash,
            canonical_raw_posting_id=source.canonical_raw_posting_id,
            dedup_status=source.dedup_status,
            cleaning_result=source.cleaning_result,
        )
        static_quality = await self._quality_evaluator.evaluate(
            context,
            extraction,
            extraction_model_name=(
                source.base_run.model_name
                if source.base_run is not None
                else "job-version-human-revision"
            ),
            extraction_prompt_version=(
                source.base_run.prompt_version
                if source.base_run is not None
                else "job-version-revision"
            ),
            extractor_version=EXTRACTOR_VERSION,
        )
        comprehensive = await self._evaluate_comprehensive_quality(
            workspace_id=workspace_id,
            source=source,
            static_quality=static_quality,
        )
        return await self._persist_score(
            claim=claim,
            workspace_id=workspace_id,
            job_version_id=job_version_id,
            revision_id=revision_id,
            source=source,
            extraction=extraction,
            static_quality=static_quality,
            comprehensive=comprehensive,
        )

    async def _evaluate_comprehensive_quality(
        self,
        *,
        workspace_id: str,
        source: _SourceSnapshot,
        static_quality: JobQualityEvaluationOutcome,
    ) -> _ComprehensiveQualityOutcome:
        score_as_of = datetime.now(UTC)
        target = ContentCorpusRecord(
            raw_posting_id=source.raw_posting_id,
            source_id=source.source_id,
            title=source.title,
            company=source.company,
            location=source.location,
            published_at=source.published_at,
            collected_at=source.collected_at,
            canonical_raw_posting_id=source.canonical_raw_posting_id,
            cleaned_content_hash=source.cleaned_content_hash,
            cleaning_result=source.cleaning_result,
        )
        target_projection = build_content_projection(target)
        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            repository = JobComprehensiveQualityRepository(session)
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
                    "Job version quality scoring degraded to lexical-only: "
                    "raw_posting_id={}, error={}",
                    source.raw_posting_id,
                    error,
                )

        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            repository = JobComprehensiveQualityRepository(session)
            status_repository = JobStatusRepository(session)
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
                    source.raw_posting_id,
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
            published_at=source.published_at,
            collected_at=source.collected_at,
            source_type=source.source_type,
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
            evaluation_id=f"jdeval_{uuid4().hex}",
            result=result,
            corpus=corpus,
            relations=provenance.relations,
            embedding=embedding,
        )

    async def _persist_score(
        self,
        *,
        claim: OutboxEventClaim,
        workspace_id: str,
        job_version_id: str,
        revision_id: str,
        source: _SourceSnapshot,
        extraction: JobExtractionOutcome,
        static_quality: JobQualityEvaluationOutcome,
        comprehensive: _ComprehensiveQualityOutcome,
    ) -> bool:
        extraction_id = _stable_id(
            "ext",
            "job-version-score",
            revision_id,
            source.raw_posting_id,
        )
        evaluation_id = _stable_id(
            "jdeval",
            revision_id,
            source.raw_posting_id,
            self._quality_evaluator.model_name,
            self._quality_evaluator.prompt_version,
            self._quality_evaluator.evaluator_version,
        )
        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            outbox_repository = self._outbox_repository_factory(session)
            active_event = await outbox_repository.lock_active_claim(
                event_id=claim.event_id,
                worker_id=self._worker_id,
                attempt_count=claim.attempt_count,
                now=datetime.now(UTC),
            )
            if active_event is None:
                await session.rollback()
                return False
            quality_repository = JobQualityEvaluationRepository(session)
            existing_run = await session.scalar(
                select(ExtractionRun).where(
                    ExtractionRun.extraction_id == extraction_id
                )
            )
            existing_quality = await quality_repository.find_evaluation(
                raw_posting_id=source.raw_posting_id,
                extraction_id=extraction_id,
                rubric_version=JOB_QUALITY_RUBRIC_VERSION,
                model_name=self._quality_evaluator.model_name,
                prompt_version=self._quality_evaluator.prompt_version,
                evaluator_version=self._quality_evaluator.evaluator_version,
                score_policy_version=JOB_QUALITY_SCORE_POLICY_VERSION,
            )
            if existing_quality is not None:
                await session.rollback()
                return True

            if existing_run is None:
                session.add(
                    ExtractionRun(
                        workspace_id=workspace_id,
                        extraction_id=extraction_id,
                        raw_posting_id=source.raw_posting_id,
                        cleaned_posting_id=source.cleaned_posting_id,
                        job_version_id=job_version_id,
                        model_name=(
                            source.base_run.model_name
                            if source.base_run is not None
                            else "job-version-human-revision"
                        ),
                        prompt_version=(
                            source.base_run.prompt_version
                            if source.base_run is not None
                            else "job-version-revision"
                        ),
                        schema_version=extraction.result.schema_version,
                        extraction_fingerprint=sha256(
                            f"job-version-score:{revision_id}:{source.raw_posting_id}".encode()
                        ).hexdigest(),
                        base_revision_id=(
                            source.base_run.extraction_id
                            if source.base_run is not None
                            else None
                        ),
                        source_revision_id=revision_id,
                        source_content_digest=source.cleaned_content_hash,
                        normalizer_version=NORMALIZER_VERSION,
                        status=ExtractionStatus.SUCCEEDED.value,
                        parsed_result=extraction.result.model_dump(mode="json"),
                        raw_response={
                            "kind": "published_job_version_revision",
                            "revision_id": revision_id,
                        },
                        input_tokens=extraction.input_tokens,
                        output_tokens=extraction.output_tokens,
                        latency_ms=extraction.latency_ms,
                        finished_at=datetime.now(UTC),
                    )
                )
                await session.flush()
                session.add_all(
                    Evidence(
                        workspace_id=workspace_id,
                        evidence_id=_stable_id("ev", extraction_id, evidence.segment_id),
                        extraction_id=extraction_id,
                        raw_posting_id=source.raw_posting_id,
                        cleaned_posting_id=source.cleaned_posting_id,
                        segment_id=evidence.segment_id,
                        start_offset=evidence.start_offset,
                        end_offset=evidence.end_offset,
                        text_span=evidence.text_span,
                        source_text=evidence.source_text,
                        source_order=evidence.source_order,
                        confidence=evidence.confidence,
                        extractor_version=evidence.extractor_version,
                    )
                    for evidence in source.evidences
                )

            await self._persist_quality_evidence(
                repository=JobComprehensiveQualityRepository(session),
                workspace_id=workspace_id,
                outcome=comprehensive,
            )
            quality_repository.add(
                _build_quality_evaluation(
                    workspace_id=workspace_id,
                    evaluation_id=evaluation_id,
                    raw_posting_id=source.raw_posting_id,
                    cleaned_posting_id=source.cleaned_posting_id,
                    extraction_id=extraction_id,
                    job_version_id=job_version_id,
                    static_outcome=static_quality,
                    result=comprehensive.result,
                    model_name=self._quality_evaluator.model_name,
                    prompt_version=self._quality_evaluator.prompt_version,
                    evaluator_version=self._quality_evaluator.evaluator_version,
                )
            )
            await session.commit()
            return True

    async def _persist_quality_evidence(
        self,
        *,
        repository: JobComprehensiveQualityRepository,
        workspace_id: str,
        outcome: _ComprehensiveQualityOutcome,
    ) -> None:
        result = outcome.result
        corpus_snapshot_id = result.content_provenance.corpus_snapshot_id
        if corpus_snapshot_id is None or corpus_snapshot_id != outcome.corpus.snapshot_id:
            raise JobQualityEvaluationError("v3 评分缺少 corpus_snapshot_id")
        await repository.ensure_corpus_and_relations(
            workspace_id=workspace_id,
            corpus=outcome.corpus,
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

    async def _mark_processed(self, claim: OutboxEventClaim) -> bool:
        async with self._session_factory() as session:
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
    ) -> None:
        async with self._session_factory() as session:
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
                    return
                if isinstance(error, NonRetryableJobQualityScoringError):
                    repository.mark_failed(event, error=error)
                else:
                    now = datetime.now(UTC)
                    transient = _is_transient_provider_error(error)
                    retry_delay = capped_exponential_backoff(
                        base_seconds=self._retry_base,
                        maximum_seconds=self._retry_max,
                        retry_count=min(event.retry_count, 16),
                    )
                    provider_delay = _provider_reset_delay(error, now=now)
                    if provider_delay is not None:
                        retry_delay = max(retry_delay, provider_delay)
                    repository.mark_retry_or_failed(
                        event,
                        error=error,
                        max_retries=(
                            event.retry_count + 2 if transient else self._max_retries
                        ),
                        retry_delay=retry_delay,
                        now=now,
                    )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _release_claim(self, claim: OutboxEventClaim) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            repository = self._outbox_repository_factory(session)
            try:
                await repository.release_claim(
                    event_id=claim.event_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _maintain_event_lease(
        self,
        claim: OutboxEventClaim,
        lease_lost: asyncio.Event,
    ) -> None:
        while True:
            await asyncio.sleep(self._lease_renew_interval)
            try:
                async with self._session_factory() as session:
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
            except Exception:
                logger.exception(
                    "Job quality scoring lease renewal failed: event_id={}",
                    claim.event_id,
                )
                continue
            if not renewed:
                lease_lost.set()
                logger.warning(
                    "Job quality scoring lease ownership lost: event_id={}, "
                    "worker_id={}, attempt_count={}",
                    claim.event_id,
                    self._worker_id,
                    claim.attempt_count,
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


def _exception_chain(error: BaseException) -> tuple[BaseException, ...]:
    chain: list[BaseException] = []
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    return tuple(chain)


def _is_transient_provider_error(error: BaseException) -> bool:
    for cause in _exception_chain(error):
        if isinstance(cause, (TimeoutError, ConnectionError)):
            return True
        if getattr(cause, "status_code", None) in {408, 429, 500, 502, 503, 504}:
            return True
        detail = f"{type(cause).__name__}: {cause}".lower()
        if any(marker in detail for marker in _TRANSIENT_PROVIDER_ERROR_MARKERS):
            return True
    return False


def _provider_reset_delay(
    error: BaseException | str,
    *,
    now: datetime,
) -> timedelta | None:
    candidates = (error,) if isinstance(error, str) else _exception_chain(error)
    for candidate in candidates:
        response = getattr(candidate, "response", None)
        headers = getattr(response, "headers", None)
        if isinstance(headers, Mapping):
            reset = headers.get("x-ratelimit-reset") or headers.get("X-RateLimit-Reset")
            if reset is not None:
                delay = _reset_timestamp_delay(str(reset), now=now)
                if delay is not None:
                    return delay
        match = _RATE_LIMIT_RESET_PATTERN.search(str(candidate))
        if match is None:
            continue
        delay = _reset_timestamp_delay(match.group(1), now=now)
        if delay is not None:
            return delay
    return None


def _reset_timestamp_delay(value: str, *, now: datetime) -> timedelta | None:
    try:
        timestamp = int(value)
        if timestamp >= 1_000_000_000_000:
            timestamp_seconds = timestamp / 1000
        else:
            timestamp_seconds = timestamp
        resets_at = datetime.fromtimestamp(timestamp_seconds, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None
    return resets_at - now if resets_at > now else None


def _revision_extraction_outcome(
    payload: Mapping[str, Any],
    *,
    source: _SourceSnapshot,
) -> JobExtractionOutcome | None:
    base_result: JobExtractionResult | None = None
    if source.base_run is not None and isinstance(source.base_run.parsed_result, dict):
        try:
            base_result = JobExtractionResult.model_validate(source.base_run.parsed_result)
        except Exception:
            base_result = None

    def segments(item: Mapping[str, Any]) -> list[str]:
        by_id = {evidence.evidence_id: evidence.segment_id for evidence in source.evidences}
        return list(
            dict.fromkeys(
                by_id[evidence_id]
                for evidence_id in item.get("evidence_ids", [])
                if evidence_id in by_id
            )
        )

    def text_snapshot(item: Mapping[str, Any]) -> SupportedText:
        return SupportedText.model_construct(
            text=str(item.get("text", "")).strip() or "未填写",
            confidence=float(item.get("confidence", 1.0)),
            evidence_segment_ids=segments(item),
        )

    definition = payload.get("definition")
    if not isinstance(definition, Mapping):
        return None
    responsibilities = [
        text_snapshot(item)
        for item in payload.get("responsibilities", [])
        if isinstance(item, Mapping)
    ]
    scenarios = [
        text_snapshot(item)
        for item in payload.get("application_scenarios", [])
        if isinstance(item, Mapping)
    ]
    skills: list[ExtractedSkill] = []
    payload_skills = payload.get("skills")
    for item in payload_skills if isinstance(payload_skills, list) else []:
        if not isinstance(item, Mapping):
            continue
        skills.append(
            ExtractedSkill.model_construct(
                name=str(item.get("name", "未命名技能")).strip() or "未命名技能",
                category=str(item.get("category") or "domain_knowledge"),
                requirement_type=(
                    "required" if bool(item.get("required", True)) else "preferred"
                ),
                weight=float(item.get("weight", 1.0)),
                confidence=float(item.get("confidence", 1.0)),
                evidence_segment_ids=segments(item),
            )
        )
    if not skills and "skills" not in payload and base_result is not None:
        skills = list(base_result.skills)
    if not skills:
        return None

    result = JobExtractionResult.model_construct(
        schema_version="1.3.0",
        normalized_title=str(payload.get("title", "岗位版本")),
        normalized_title_confidence=float(payload.get("overall_confidence", 1.0)),
        normalized_title_evidence_segment_ids=segments(payload),
        field=str(payload.get("field", "domain_knowledge")),
        field_confidence=float(payload.get("overall_confidence", 1.0)),
        field_evidence_segment_ids=segments(payload),
        level=str(payload.get("level", "intermediate")),
        level_confidence=float(payload.get("overall_confidence", 1.0)),
        level_evidence_segment_ids=segments(payload),
        definition=text_snapshot(definition),
        responsibilities=responsibilities,
        skills=skills,
        application_scenarios=scenarios,
        overall_confidence=float(payload.get("overall_confidence", 1.0)),
        warnings=[str(item) for item in payload.get("warnings", [])],
    )
    return JobExtractionOutcome(
        result=result,
        raw_response=(source.base_run.raw_response if source.base_run else {}),
        input_tokens=source.base_run.input_tokens if source.base_run else 0,
        output_tokens=source.base_run.output_tokens if source.base_run else 0,
        latency_ms=source.base_run.latency_ms if source.base_run else 0,
    )


def _build_quality_evaluation(
    *,
    workspace_id: str,
    evaluation_id: str,
    raw_posting_id: str,
    cleaned_posting_id: str,
    extraction_id: str,
    job_version_id: str,
    static_outcome: JobQualityEvaluationOutcome,
    result: JobComprehensiveEvaluationResult,
    model_name: str,
    prompt_version: str,
    evaluator_version: str,
) -> JobQualityEvaluation:
    scores = result.scores
    usage = result.usage
    return JobQualityEvaluation(
        workspace_id=workspace_id,
        evaluation_id=evaluation_id,
        raw_posting_id=raw_posting_id,
        cleaned_posting_id=cleaned_posting_id,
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
        content_independence_score=_decimal_score(scores.content_independence_score),
        jd_snapshot_quality_score=_decimal_score(scores.jd_snapshot_quality_score),
        jd_overall_score=_decimal_score(scores.jd_overall_score),
        graph_eligibility=usage.graph_eligibility,
        allow_formal_graph_publish=usage.allow_formal_graph_publish,
        model_name=model_name,
        prompt_version=prompt_version,
        evaluator_version=evaluator_version,
        llm_assessment=static_outcome.llm_assessment.model_dump(mode="json"),
        evaluation_result=result.model_dump(mode="json"),
        raw_response=static_outcome.raw_response,
        input_tokens=static_outcome.input_tokens,
        output_tokens=static_outcome.output_tokens,
        latency_ms=static_outcome.latency_ms,
    )


def _evidence_snapshot(row: Evidence) -> _EvidenceSnapshot:
    return _EvidenceSnapshot(
        evidence_id=row.evidence_id,
        segment_id=row.segment_id,
        start_offset=row.start_offset,
        end_offset=row.end_offset,
        text_span=row.text_span,
        source_text=row.source_text,
        source_order=row.source_order,
        confidence=float(row.confidence),
        extractor_version=row.extractor_version,
    )


def _base_run_snapshot(row: ExtractionRun) -> _BaseRunSnapshot:
    return _BaseRunSnapshot(
        extraction_id=row.extraction_id,
        model_name=row.model_name,
        prompt_version=row.prompt_version,
        parsed_result=(dict(row.parsed_result) if isinstance(row.parsed_result, dict) else None),
        raw_response=(dict(row.raw_response) if isinstance(row.raw_response, dict) else {}),
        input_tokens=row.input_tokens or 0,
        output_tokens=row.output_tokens or 0,
        latency_ms=row.latency_ms or 0,
    )


def _payload_evidence_ids(payload: Mapping[str, Any]) -> set[str]:
    result: set[str] = set()
    if isinstance(payload, Mapping):
        values = payload.get("evidence_ids")
        if isinstance(values, list):
            result.update(str(value) for value in values if str(value))
        for value in payload.values():
            if isinstance(value, Mapping):
                result.update(_payload_evidence_ids(value))
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, Mapping):
                        result.update(_payload_evidence_ids(item))
    return result


def _required_string(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        raise NonRetryableJobQualityScoringError(
            f"评分事件 payload 缺少非空 {key}"
        )
    return value


def _decimal_score(value: float | None):
    from decimal import Decimal

    return Decimal(str(value)) if value is not None else None


def _stable_id(prefix: str, *parts: str) -> str:
    value = "\x1f".join(parts).encode("utf-8")
    return f"{prefix}_{sha256(value).hexdigest()[:32]}"


__all__ = [
    "JobQualityScoringWorker",
    "NonRetryableJobQualityScoringError",
]
