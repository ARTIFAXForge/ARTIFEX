from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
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
)
from artifex.models.extraction import (
    Evidence,
    ExtractionRun,
    ExtractionStatus,
)
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.extractions import ExtractionRepository
from artifex.storage.postgres.import_tasks import (
    ImportTaskRepository,
    ImportWorkItem,
)


ImportRepositoryFactory = Callable[[AsyncSession], ImportTaskRepository]
ExtractionRepositoryFactory = Callable[[AsyncSession], ExtractionRepository]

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
    ) -> None:
        self._session_factory = session_factory
        self._extractor = extractor
        self._poll_interval = settings.import_worker_poll_interval_seconds
        self._stale_after = settings.import_worker_stale_after_seconds
        self._import_repository_factory = import_repository_factory
        self._extraction_repository_factory = extraction_repository_factory
        self._stop_event = asyncio.Event()

    async def run(self) -> None:
        logger.info("Import worker started")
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

        async with self._session_factory() as session:
            repository = self._import_repository_factory(session)
            work_items = await repository.list_processable_items(task_id)

        if not work_items:
            await self._refresh_task(task_id)
            return True

        for item in work_items:
            await self._mark_item_processing(item)
            started_at = perf_counter()
            try:
                try:
                    outcome = await self._extractor.extract(item.cleaning_result)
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
                        task_id=task_id,
                        item=item,
                        error=error,
                        latency_ms=latency_ms,
                    )
                else:
                    await self._store_success(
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

        return True

    async def _mark_item_processing(self, item: ImportWorkItem) -> None:
        async with self._session_factory() as session:
            repository = self._import_repository_factory(session)
            await repository.mark_item_processing(
                item_id=item.item_id,
                raw_posting_id=item.raw_posting_id,
            )
            await session.commit()

    async def _store_success(
        self,
        *,
        task_id: str,
        item: ImportWorkItem,
        outcome: JobExtractionOutcome,
    ) -> None:
        finished_at = datetime.now(UTC)
        extraction_id = f"ext_{uuid4().hex}"
        run = ExtractionRun(
            extraction_id=extraction_id,
            raw_posting_id=item.raw_posting_id,
            cleaned_posting_id=item.cleaned_posting_id,
            model_name=self._extractor.model_name,
            prompt_version=self._extractor.prompt_version,
            schema_version=outcome.result.schema_version,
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

        async with self._session_factory() as session:
            import_repository = self._import_repository_factory(session)
            extraction_repository = self._extraction_repository_factory(session)
            extraction_repository.add_run(run)
            await extraction_repository.flush()
            extraction_repository.add_evidences(evidences)
            await import_repository.record_item_outcome(
                item_id=item.item_id,
                raw_posting_id=item.raw_posting_id,
                succeeded=True,
            )
            await import_repository.refresh_task_progress(task_id, now=finished_at)
            await session.commit()

    async def _store_failure(
        self,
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
            status=ExtractionStatus.FAILED.value,
            error_message=error_message,
            latency_ms=latency_ms,
            finished_at=finished_at,
        )

        async with self._session_factory() as session:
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
            await import_repository.refresh_task_progress(task_id, now=finished_at)
            await session.commit()

    async def _recover_processing_failure(
        self,
        *,
        task_id: str,
        item: ImportWorkItem,
        error: Exception,
    ) -> None:
        finished_at = datetime.now(UTC)
        error_message = (
            f"岗位抽取处理异常：{type(error).__name__}: {error}"
        )[:_MAX_ERROR_MESSAGE_LENGTH]

        async with self._session_factory() as session:
            repository = self._import_repository_factory(session)
            await repository.record_processing_failure(
                item_id=item.item_id,
                raw_posting_id=item.raw_posting_id,
                error_code=_UNEXPECTED_PROCESSING_ERROR_CODE,
                error_message=error_message,
            )
            await repository.refresh_task_progress(task_id, now=finished_at)
            await session.commit()

    async def _refresh_task(self, task_id: str) -> None:
        async with self._session_factory() as session:
            repository = self._import_repository_factory(session)
            await repository.refresh_task_progress(task_id)
            await session.commit()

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


__all__ = ["ImportWorker"]
