from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import UTC, datetime
from decimal import Decimal
import os
import socket
from uuid import uuid4

from loguru import logger

from artifex.cleaning.resume import ResumeCleaningService
from artifex.core.settings import Settings
from artifex.extraction.resume import ResumeExtractor, build_resume_extraction_fingerprint
from artifex.llm import LLMCapacityLimiter
from artifex.models.resume import (
    ResumeParseStatus,
    ResumeRunSkill,
    ResumeSkillResolutionMethod,
    ResumeSkillResolutionStatus,
)
from artifex.ontology.resume_skill import normalize_resume_skill_name
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.resumes import (
    ResumeParseClaim,
    ResumeRepository,
    _owns_claim,
)


class ResumeWorker:
    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        file_storage: ResumeFileStorage,
        cleaner: ResumeCleaningService,
        extractor: ResumeExtractor,
        settings: Settings,
        llm_capacity_limiter: LLMCapacityLimiter,
        *,
        worker_id: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._file_storage = file_storage
        self._cleaner = cleaner
        self._extractor = extractor
        self._poll_interval = settings.resume_worker_poll_interval_seconds
        self._lease_seconds = settings.resume_parse_lease_seconds
        self._llm_semaphore = llm_capacity_limiter.semaphore
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:resume:{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()

    def stop(self) -> None:
        self._stop_event.set()

    async def run(self) -> None:
        while not self._stop_event.is_set():
            claim = await self._claim_next()
            if claim is None:
                try:
                    await asyncio.wait_for(
                        self._stop_event.wait(), timeout=self._poll_interval
                    )
                except TimeoutError:
                    continue
                continue
            await self._process(claim)

    async def _claim_next(self) -> ResumeParseClaim | None:
        async with self._session_factory() as session:
            async with session.begin():
                return await ResumeRepository(session).claim_next(
                    worker_id=self._worker_id,
                    lease_seconds=self._lease_seconds,
                )

    async def _process(self, claim: ResumeParseClaim) -> None:
        heartbeat = asyncio.create_task(
            self._heartbeat(claim), name=f"resume-heartbeat:{claim.parse_run_id}"
        )
        try:
            content = await self._file_storage.read(claim.object_key)
            cleaning = await self._cleaner.clean(
                content=content,
                media_type=claim.media_type,
                filename=claim.file_name,
            )
            async with self._llm_semaphore:
                outcome = await self._extractor.extract(cleaning)
            saved = await self._save_success(claim, cleaning, outcome)
            if not saved:
                logger.warning(
                    "Resume parse claim lost before success save: {}",
                    claim.parse_run_id,
                )
        except asyncio.CancelledError:
            with suppress(TimeoutError):
                await asyncio.shield(
                    asyncio.wait_for(self._release_claim(claim), timeout=5)
                )
            raise
        except Exception as error:
            logger.opt(exception=error).error(
                "Resume parsing failed: {}", claim.parse_run_id
            )
            await self._save_failure(claim, error)
        finally:
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat

    async def _heartbeat(self, claim: ResumeParseClaim) -> None:
        interval = min(self._lease_seconds / 3, 60.0)
        while True:
            await asyncio.sleep(interval)
            async with self._session_factory() as session:
                async with session.begin():
                    renewed = await ResumeRepository(session).renew_claim(
                        parse_run_id=claim.parse_run_id,
                        worker_id=self._worker_id,
                        attempt_count=claim.attempt_count,
                        lease_seconds=self._lease_seconds,
                    )
            if not renewed:
                return

    async def _save_success(self, claim, cleaning, outcome) -> bool:
        async with self._session_factory() as session:
            async with session.begin():
                repository = ResumeRepository(session)
                run = await repository.lock_claim(claim.parse_run_id)
                if not _owns_claim(run, self._worker_id, claim.attempt_count):
                    return False
                assert run is not None
                await repository.delete_run_skills(claim.parse_run_id)
                resolved_ids: set[str] = set()
                rows: list[ResumeRunSkill] = []
                for index, skill in enumerate(outcome.result.skills):
                    normalized = normalize_resume_skill_name(skill.name)
                    target, method, ambiguous = await repository.resolve_skill(normalized)
                    if target is not None and target.resume_skill_id in resolved_ids:
                        target = None
                        method = None
                        ambiguous = True
                    if target is not None:
                        resolved_ids.add(target.resume_skill_id)
                    status = (
                        ResumeSkillResolutionStatus.RESOLVED.value
                        if target is not None
                        else ResumeSkillResolutionStatus.AMBIGUOUS.value
                        if ambiguous
                        else ResumeSkillResolutionStatus.UNRESOLVED.value
                    )
                    rows.append(
                        ResumeRunSkill(
                            resume_run_skill_id=f"rrskill_{uuid4().hex}",
                            parse_run_id=claim.parse_run_id,
                            source_skill_index=index,
                            resume_skill_id=(
                                target.resume_skill_id if target is not None else None
                            ),
                            extracted_name=skill.name,
                            normalized_name=normalized,
                            extracted_category=skill.category,
                            level=skill.level,
                            experience_months=skill.experience_months,
                            confidence=Decimal(str(skill.confidence)),
                            evidence_segment_ids=skill.evidence_segment_ids,
                            resolution_status=status,
                            resolution_method=(
                                ResumeSkillResolutionMethod(method).value
                                if method is not None
                                else None
                            ),
                        )
                    )
                repository.add_run_skills(rows)
                run.cleaning_result = cleaning.model_dump(mode="json")
                run.cleaned_content_hash = cleaning.content_hash
                run.extraction_fingerprint = build_resume_extraction_fingerprint(
                    content_hash=cleaning.content_hash,
                    model_name=run.model_name,
                    prompt_version=run.prompt_version,
                    schema_version=run.schema_version,
                    extractor_version=run.extractor_version,
                )
                run.parsed_result = outcome.result.model_dump(mode="json")
                run.overall_confidence = Decimal(
                    str(outcome.result.overall_confidence)
                )
                run.warnings = list(
                    dict.fromkeys([*cleaning.warnings, *outcome.result.warnings])
                )
                run.input_tokens = outcome.input_tokens
                run.output_tokens = outcome.output_tokens
                run.latency_ms = outcome.latency_ms
                run.status = ResumeParseStatus.SUCCEEDED.value
                run.finished_at = datetime.now(UTC)
                run.locked_by = None
                run.locked_until = None
                run.error_code = None
                run.error_message = None
                await repository.flush()
                return True

    async def _save_failure(self, claim: ResumeParseClaim, error: Exception) -> None:
        async with self._session_factory() as session:
            async with session.begin():
                repository = ResumeRepository(session)
                run = await repository.lock_claim(claim.parse_run_id)
                if not _owns_claim(run, self._worker_id, claim.attempt_count):
                    return
                assert run is not None
                run.status = ResumeParseStatus.FAILED.value
                run.error_code = "RESUME_PARSE_FAILED"
                run.error_message = f"简历解析失败：{type(error).__name__}"
                run.finished_at = datetime.now(UTC)
                run.locked_by = None
                run.locked_until = None
                await repository.flush()

    async def _release_claim(self, claim: ResumeParseClaim) -> None:
        async with self._session_factory() as session:
            async with session.begin():
                repository = ResumeRepository(session)
                run = await repository.lock_claim(claim.parse_run_id)
                if not _owns_claim(run, self._worker_id, claim.attempt_count):
                    return
                assert run is not None
                run.status = ResumeParseStatus.PENDING.value
                run.locked_by = None
                run.locked_until = None
                await repository.flush()


__all__ = ["ResumeWorker"]
