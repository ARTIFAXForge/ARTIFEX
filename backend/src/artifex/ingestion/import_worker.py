from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from time import perf_counter
from uuid import uuid4

from loguru import logger
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.cleaning import JobCleaningResult
from artifex.core.settings import Settings
from artifex.extraction import (
    JobExtractionError,
    JobExtractionOutcome,
    JobPostingExtractor,
    build_extraction_fingerprint,
)
from artifex.models.extraction import (
    Evidence,
    ExtractionRun,
    ExtractionStatus,
)
from artifex.models.job import (
    JobResponsibility,
    JobScenario,
    JobSkillEvidence,
    JobVersionSkill,
)
from artifex.ontology import normalize_ontology_name
from artifex.ontology.field import FieldCatalogEntry
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.extractions import ExtractionRepository
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.import_tasks import (
    ImportTaskRepository,
    ImportWorkItem,
)
from artifex.storage.postgres.job_skills import JobSkillRepository
from artifex.storage.postgres.outbox import OutboxRepository


ImportRepositoryFactory = Callable[[AsyncSession], ImportTaskRepository]
ExtractionRepositoryFactory = Callable[[AsyncSession], ExtractionRepository]
JobSkillRepositoryFactory = Callable[[AsyncSession], JobSkillRepository]
OccupationFieldRepositoryFactory = Callable[[AsyncSession], OccupationFieldRepository]
OutboxRepositoryFactory = Callable[[AsyncSession], OutboxRepository]

_CLEANING_RESULT_ADAPTER = TypeAdapter(JobCleaningResult)
_UNEXPECTED_PROCESSING_ERROR_CODE = "EXTRACTION_PROCESSING_FAILED"
_MAX_ERROR_MESSAGE_LENGTH = 4000


class ImportWorker:
    """Poll and process persisted import tasks outside the API request path."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        extractor: JobPostingExtractor,
        settings: Settings,
        *,
        import_repository_factory: ImportRepositoryFactory = ImportTaskRepository,
        extraction_repository_factory: ExtractionRepositoryFactory = ExtractionRepository,
        job_skill_repository_factory: JobSkillRepositoryFactory = JobSkillRepository,
        occupation_field_repository_factory: OccupationFieldRepositoryFactory = (
            OccupationFieldRepository
        ),
        outbox_repository_factory: OutboxRepositoryFactory = OutboxRepository,
        skill_resolution_notifier: Callable[[], None] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._extractor = extractor
        self._concurrency = settings.import_worker_concurrency
        self._poll_interval = settings.import_worker_poll_interval_seconds
        self._stale_after = settings.import_worker_stale_after_seconds
        self._import_repository_factory = import_repository_factory
        self._extraction_repository_factory = extraction_repository_factory
        self._job_skill_repository_factory = job_skill_repository_factory
        self._occupation_field_repository_factory = occupation_field_repository_factory
        self._outbox_repository_factory = outbox_repository_factory
        self._skill_resolution_notifier = skill_resolution_notifier
        self._stop_event = asyncio.Event()

    async def run(self) -> None:
        logger.info(
            "Import worker started: concurrency={}",
            self._concurrency,
        )
        try:
            while not self._stop_event.is_set():
                try:
                    processed_task = await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Import worker iteration failed")
                    processed_task = False

                if not processed_task:
                    await self._wait_for_next_poll()
        finally:
            logger.info("Import worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def run_once(self) -> bool:
        now = datetime.now(UTC)
        async with self._session_factory() as session:
            repository = self._import_repository_factory(session)
            task_id = await repository.claim_next_task(
                stale_before=now - timedelta(seconds=self._stale_after),
                now=now,
            )
            if task_id is None:
                return False
            await session.commit()

        try:
            async with self._session_factory() as session:
                repository = self._import_repository_factory(session)
                work_items = await repository.list_processable_items(task_id)
                if work_items:
                    field_repository = self._occupation_field_repository_factory(
                        session
                    )
                    published_fields = await field_repository.list_published()
                    field_catalog = tuple(
                        FieldCatalogEntry(
                            code=field.code,
                            display_name=field.display_name,
                            description=field.description,
                        )
                        for field in published_fields
                    )
                else:
                    field_catalog = ()
        except Exception:
            try:
                await self._release_task_claim(task_id, claimed_at=now)
            except Exception:
                logger.exception(
                    "Import worker failed to release task after preflight failure: "
                    "task_id={}",
                    task_id,
                )
            raise

        if not work_items:
            await self._refresh_task(task_id)
            return True

        semaphore = asyncio.Semaphore(self._concurrency)

        async def process_with_limit(item: ImportWorkItem) -> None:
            async with semaphore:
                await self._process_item(
                    task_id=task_id,
                    item=item,
                    fields=field_catalog,
                )

        results = await asyncio.gather(
            *(process_with_limit(item) for item in work_items),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result

        return True

    async def _process_item(
        self,
        *,
        task_id: str,
        item: ImportWorkItem,
        fields: tuple[FieldCatalogEntry, ...],
    ) -> None:
        extraction_fingerprint = build_extraction_fingerprint(
            content_hash=item.content_hash,
            model_name=self._extractor.model_name,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            extractor_version=self._extractor.extractor_version,
        )
        started_at = perf_counter()
        try:
            async with self._session_factory() as session:
                extraction_repository = self._extraction_repository_factory(session)
                await extraction_repository.lock_fingerprint(extraction_fingerprint)
                await self._mark_item_processing(item, session)
                existing_run = (
                    await extraction_repository.find_succeeded_by_fingerprint(
                        extraction_fingerprint
                    )
                )
                if not isinstance(existing_run, ExtractionRun):
                    existing_run = None
                if existing_run is not None and existing_run.job_version_id is not None:
                    import_repository = self._import_repository_factory(session)
                    job_skill_repository = self._job_skill_repository_factory(session)
                    await job_skill_repository.add_job_version_source(
                        job_version_id=existing_run.job_version_id,
                        raw_posting_id=item.raw_posting_id,
                        contribution_weight=1,
                    )
                    await import_repository.record_item_outcome(
                        item_id=item.item_id,
                        raw_posting_id=item.raw_posting_id,
                        succeeded=True,
                    )
                    await session.commit()
                    await self._refresh_task(task_id)
                    return
                try:
                    outcome = await self._extractor.extract(
                        item.cleaning_result,
                        fields=fields,
                    )
                except JobExtractionError as error:
                    latency_ms = round((perf_counter() - started_at) * 1000)
                    logger.warning(
                        "Import item extraction failed: task_id={}, "
                        "raw_posting_id={}, error={}",
                        task_id,
                        item.raw_posting_id,
                        error,
                    )
                    await self._store_failure(
                        session,
                        task_id=task_id,
                        item=item,
                        error=error,
                        latency_ms=latency_ms,
                    )
                else:
                    await self._store_success(
                        session,
                        task_id=task_id,
                        item=item,
                        outcome=outcome,
                    )
        except Exception as error:
            logger.exception(
                "Import item processing failed unexpectedly; attempting "
                "terminal recovery: task_id={}, raw_posting_id={}, error={}",
                task_id,
                item.raw_posting_id,
                error,
            )
            await self._recover_processing_failure(
                task_id=task_id,
                item=item,
                error=error,
            )

    async def _mark_item_processing(
        self,
        item: ImportWorkItem,
        session: AsyncSession | None = None,
    ) -> None:
        async def _do_mark(s: AsyncSession) -> None:
            repository = self._import_repository_factory(s)
            await repository.mark_item_processing(
                item_id=item.item_id,
                raw_posting_id=item.raw_posting_id,
            )

        if session is not None:
            await _do_mark(session)
        else:
            async with self._session_factory() as new_session:
                await _do_mark(new_session)
                await new_session.commit()

    async def _store_success(
        self,
        session: AsyncSession,
        *,
        task_id: str,
        item: ImportWorkItem,
        outcome: JobExtractionOutcome,
    ) -> None:
        finished_at = datetime.now(UTC)
        extraction_id = f"ext_{uuid4().hex}"
        extraction_fingerprint = build_extraction_fingerprint(
            content_hash=item.content_hash,
            model_name=self._extractor.model_name,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            extractor_version=self._extractor.extractor_version,
        )
        run = ExtractionRun(
            extraction_id=extraction_id,
            raw_posting_id=item.raw_posting_id,
            cleaned_posting_id=item.cleaned_posting_id,
            model_name=self._extractor.model_name,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            extraction_fingerprint=extraction_fingerprint,
            status=ExtractionStatus.SUCCEEDED.value,
            parsed_result=outcome.result.model_dump(mode="json"),
            raw_response=outcome.raw_response,
            input_tokens=outcome.input_tokens,
            output_tokens=outcome.output_tokens,
            latency_ms=outcome.latency_ms,
            finished_at=finished_at,
        )
        evidences = _build_evidences(
            extraction_id=extraction_id,
            item=item,
            outcome=outcome,
            extractor_version=self._extractor.extractor_version,
        )
        evidence_by_segment = {evidence.segment_id: evidence for evidence in evidences}

        if True:
            import_repository = self._import_repository_factory(session)
            extraction_repository = self._extraction_repository_factory(session)
            job_skill_repository = self._job_skill_repository_factory(session)
            extraction_repository.add_run(run)
            await extraction_repository.flush()
            extraction_repository.add_evidences(evidences)
            await extraction_repository.flush()

            normalized_job_name = normalize_ontology_name(
                outcome.result.normalized_title
            )
            job_field = str(outcome.result.field)
            job_level = str(outcome.result.level)
            job_version = await job_skill_repository.create_extracted_job_version(
                job_id=_stable_id(
                    "job",
                    item.source_id,
                    item.external_id,
                ),
                job_version_id=f"jobv_{extraction_id.removeprefix('ext_')}",
                normalized_name=normalized_job_name,
                field=job_field,
                level=job_level,
                job_name=outcome.result.normalized_title,
                definition=outcome.result.definition.text,
                confidence=outcome.result.overall_confidence,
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
                        outcome.result.responsibilities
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
                        outcome.result.application_scenarios
                    )
                ]
            )
            await job_skill_repository.flush()
            relation_by_skill_id: dict[str, JobVersionSkill] = {}
            evidence_segments_by_relation: dict[str, set[str]] = {}
            for extracted_skill in outcome.result.skills:
                normalized_skill_name = normalize_ontology_name(extracted_skill.name)
                skill = await job_skill_repository.ensure_skill(
                    proposed_skill_id=_stable_id("skill", normalized_skill_name),
                    name=extracted_skill.name,
                    normalized_name=normalized_skill_name,
                    category=str(extracted_skill.category),
                )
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
            await import_repository.record_item_outcome(
                item_id=item.item_id,
                raw_posting_id=item.raw_posting_id,
                succeeded=True,
            )
            await session.commit()
            await self._refresh_task(task_id)

    async def _store_failure(
        self,
        session: AsyncSession,
        *,
        task_id: str,
        item: ImportWorkItem,
        error: JobExtractionError,
        latency_ms: int,
    ) -> None:
        finished_at = datetime.now(UTC)
        error_message = str(error)[:_MAX_ERROR_MESSAGE_LENGTH]
        run = ExtractionRun(
            extraction_id=f"ext_{uuid4().hex}",
            raw_posting_id=item.raw_posting_id,
            cleaned_posting_id=item.cleaned_posting_id,
            model_name=self._extractor.model_name,
            prompt_version=self._extractor.prompt_version,
            schema_version=self._extractor.schema_version,
            extraction_fingerprint=build_extraction_fingerprint(
                content_hash=item.content_hash,
                model_name=self._extractor.model_name,
                prompt_version=self._extractor.prompt_version,
                schema_version=self._extractor.schema_version,
                extractor_version=self._extractor.extractor_version,
            ),
            status=ExtractionStatus.FAILED.value,
            error_message=error_message,
            latency_ms=latency_ms,
            finished_at=finished_at,
        )

        if True:
            import_repository = self._import_repository_factory(session)
            extraction_repository = self._extraction_repository_factory(session)
            extraction_repository.add_run(run)
            await import_repository.record_item_outcome(
                item_id=item.item_id,
                raw_posting_id=item.raw_posting_id,
                succeeded=False,
                error_code="LLM_EXTRACTION_FAILED",
                error_message=error_message,
            )
            await session.commit()
            await self._refresh_task(task_id)

    async def _recover_processing_failure(
        self,
        *,
        task_id: str,
        item: ImportWorkItem,
        error: Exception,
    ) -> None:
        error_message = (f"岗位抽取处理异常：{type(error).__name__}: {error}")[
            :_MAX_ERROR_MESSAGE_LENGTH
        ]

        async with self._session_factory() as session:
            repository = self._import_repository_factory(session)
            await repository.record_processing_failure(
                item_id=item.item_id,
                raw_posting_id=item.raw_posting_id,
                error_code=_UNEXPECTED_PROCESSING_ERROR_CODE,
                error_message=error_message,
            )
            await session.commit()
        await self._refresh_task(task_id)

    async def _refresh_task(self, task_id: str) -> None:
        became_terminal = False
        async with self._session_factory() as session:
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
        task_id: str,
        *,
        claimed_at: datetime,
    ) -> None:
        async with self._session_factory() as session:
            repository = self._import_repository_factory(session)
            released = await repository.release_task_claim(
                task_id,
                claimed_at=claimed_at,
                now=datetime.now(UTC),
            )
            await session.commit()
        if not released:
            logger.warning(
                "Import worker claim was not released because ownership changed: "
                "task_id={}",
                task_id,
            )

    async def _wait_for_next_poll(self) -> None:
        try:
            await asyncio.wait_for(
                self._stop_event.wait(),
                timeout=self._poll_interval,
            )
        except TimeoutError:
            pass


def _build_evidences(
    *,
    extraction_id: str,
    item: ImportWorkItem,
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


def _stable_id(prefix: str, *parts: str) -> str:
    value = "\x1f".join(parts).encode("utf-8")
    return f"{prefix}_{sha256(value).hexdigest()[:32]}"


__all__ = ["ImportWorker"]
