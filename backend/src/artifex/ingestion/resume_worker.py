from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import UTC, datetime
from decimal import Decimal
import os
import socket
from uuid import uuid4

from loguru import logger

from artifex.cleaning.resume import ResumeCleaningResult, ResumeCleaningService
from artifex.core.settings import Settings
from artifex.extraction.resume import (
    ResumeExtractor,
    build_resume_extraction_fingerprint,
)
from artifex.llm import LLMCapacityLimiter
from artifex.models.resume import (
    ResumeParseStatus,
    ResumeRunSkill,
    ResumeSkillReviewMode,
)
from artifex.ontology.resume_skill import (
    normalize_resume_skill_name,
    recall_resume_skill_candidates,
    ResumeSkillCandidate,
)
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.resumes import (
    ResumeParseClaim,
    ResumeRepository,
    _owns_claim,
)
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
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
            try:
                claim = await self._claim_next()
                if claim is not None:
                    await self._process(claim)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Resume worker iteration failed")
                claim = None

            if claim is None:
                await self._wait_for_next_poll()

    async def _claim_next(self) -> ResumeParseClaim | None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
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
            candidates = await self._recall_candidates(cleaning, claim.workspace_id)
            async with self._llm_semaphore:
                outcome = await self._extractor.extract(cleaning, candidates)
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

    async def _recall_candidates(
        self,
        cleaning: ResumeCleaningResult,
        workspace_id: str,
    ) -> list[ResumeSkillCandidate]:
        async with self._session_factory() as session:
            set_workspace_scope(session, workspace_id)
            repository = ResumeRepository(session)
            catalog = await repository.list_skill_catalog()
            relations = await repository.list_skill_relations()
        return recall_resume_skill_candidates(cleaning, catalog, relations)

    async def _heartbeat(self, claim: ResumeParseClaim) -> None:
        interval = min(self._lease_seconds / 3, 60.0)
        while True:
            await asyncio.sleep(interval)
            async with self._session_factory() as session:
                set_workspace_scope(session, claim.workspace_id)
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
            set_workspace_scope(session, claim.workspace_id)
            async with session.begin():
                repository = ResumeRepository(session)
                run = await repository.lock_claim(claim.parse_run_id)
                if not _owns_claim(run, self._worker_id, claim.attempt_count):
                    return False
                assert run is not None
                await repository.delete_run_skills(claim.parse_run_id)
                rows: list[ResumeRunSkill] = []
                for index, skill in enumerate(outcome.result.skills):
                    normalized = normalize_resume_skill_name(skill.name)
                    resume_skill_id = skill.resume_skill_id
                    resolution_status = skill.resolution_status
                    resolution_method = skill.resolution_method
                    review_candidate_id = None
                    if resume_skill_id is None and resolution_status == "needs_review":
                        if claim.skill_review_mode == ResumeSkillReviewMode.SKIP.value:
                            resolution_status = "unresolved"
                            resolution_method = None
                        else:
                            review_state = await repository.upsert_review_candidate(
                                candidate_id=f"rscand_{uuid4().hex}",
                                proposed_name=skill.name,
                                normalized_name=normalized,
                                proposed_category=skill.category,
                                confidence=skill.confidence,
                            )
                            review_candidate_id = review_state.candidate_id
                            if review_state.status == "approved":
                                if review_state.approved_resume_skill_id is None:
                                    raise RuntimeError(
                                        "已通过的新技能候选缺少正式 resume_skill_id"
                                    )
                                resume_skill_id = review_state.approved_resume_skill_id
                                resolution_status = "resolved"
                                resolution_method = "manual_review"
                            elif review_state.status == "rejected":
                                resolution_status = "unresolved"
                                resolution_method = None
                    rows.append(
                        ResumeRunSkill(
                            resume_run_skill_id=f"rrskill_{uuid4().hex}",
                            parse_run_id=claim.parse_run_id,
                            source_skill_index=index,
                            resume_skill_id=resume_skill_id,
                            review_candidate_id=review_candidate_id,
                            extracted_name=skill.name,
                            normalized_name=normalized,
                            extracted_category=skill.category,
                            level=skill.level,
                            experience_months=skill.experience_months,
                            confidence=Decimal(str(skill.confidence)),
                            evidence_segment_ids=skill.evidence_segment_ids,
                            resolution_status=resolution_status,
                            resolution_method=resolution_method,
                        )
                    )
                repository.add_run_skills(rows)
                run.cleaning_result = cleaning.model_dump(mode="json")
                run.cleaned_content_hash = cleaning.content_hash
                run.extraction_fingerprint = build_resume_extraction_fingerprint(
                    content_hash=cleaning.content_hash,
                    model_name=run.model_name,
                    runtime_provider=self._extractor.runtime_provider,
                    endpoint_hostname=self._extractor.endpoint_hostname,
                    output_strategy=self._extractor.output_strategy,
                    runtime_version=self._extractor.runtime_version,
                    graph_version=self._extractor.graph_version,
                    prompt_version=run.prompt_version,
                    schema_version=run.schema_version,
                    extractor_version=run.extractor_version,
                    skill_review_mode=run.skill_review_mode,
                )
                run.parsed_result = outcome.result.model_dump(mode="json")
                run.overall_confidence = Decimal(str(outcome.result.overall_confidence))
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
            set_workspace_scope(session, claim.workspace_id)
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
            set_workspace_scope(session, claim.workspace_id)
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

    async def _wait_for_next_poll(self) -> None:
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=self._poll_interval)
        except TimeoutError:
            pass


__all__ = ["ResumeWorker"]
