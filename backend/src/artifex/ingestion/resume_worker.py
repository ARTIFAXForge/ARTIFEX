from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import os
from pathlib import PurePosixPath
import socket
from typing import Any
from uuid import uuid4

from loguru import logger
from sqlalchemy import select

from artifex.cleaning.page_preview import render_page_previews
from artifex.cleaning.resume import ResumeCleaningResult, ResumeCleaningService
from artifex.core.async_wait import cancel_and_wait, wait_for_any_event
from artifex.core.settings import Settings
from artifex.extraction.candidate_evidence import (
    CANDIDATE_EVIDENCE_BUILDER_VERSION,
    CapabilityClaimDraft,
    ExperienceEpisodeDraft,
    build_candidate_evidence_profile,
)
from artifex.extraction.resume import (
    ResumeExtractor,
    build_resume_extraction_fingerprint,
)
from artifex.llm import LLMCapacityLimiter
from artifex.models.resume import (
    RESUME_PARSE_PROCESSING_STAGES,
    ResumeParseStage,
    ResumeParseStatus,
    ResumeReview,
    ResumeReviewStatus,
    ResumeRunSkill,
    transition_resume_parse_run,
)
from artifex.models.matching_evidence import (
    CandidateCapabilityClaim,
    CandidateEvidenceBuildRun,
    CandidateExperienceEpisode,
    EvidenceBuildStatus,
)
from artifex.models.resume import Resume, ResumeFileDeletion, ResumeParseRun
from artifex.ontology.skill import normalize_ontology_name
from artifex.ontology.resume_skill import (
    normalize_resume_skill_name,
    recall_resume_skill_candidates,
    ResumeSkillCandidate,
)
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.resumes import (
    ResumeAutoSkillProposal,
    ResumeParseClaim,
    ResumeRepository,
    _owns_claim,
)
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)


_RESUME_STAGE_PROGRESS = {
    ResumeParseStage.SOURCE_LOADING: Decimal("0.0500"),
    ResumeParseStage.TEXT_EXTRACTION: Decimal("0.1500"),
    ResumeParseStage.CLEANING: Decimal("0.3500"),
    ResumeParseStage.SKILL_RECALL: Decimal("0.4500"),
    ResumeParseStage.LLM_EXTRACTION: Decimal("0.6000"),
    ResumeParseStage.POST_PROCESSING: Decimal("0.8500"),
    ResumeParseStage.PERSISTING: Decimal("0.9500"),
}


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
        self._concurrency = settings.resume_worker_concurrency
        self._lease_seconds = settings.resume_parse_lease_seconds
        self._llm_semaphore = llm_capacity_limiter.semaphore
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:resume:{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()
        self._wakeup_event = asyncio.Event()

    def notify_work_available(self) -> None:
        wakeup = getattr(self, "_wakeup_event", None)
        if wakeup is not None:
            wakeup.set()

    def stop(self) -> None:
        self._stop_event.set()

    async def run(self) -> None:
        processing_tasks: set[asyncio.Task[None]] = set()
        logger.info(
            "Resume worker started: worker_id={}, concurrency={}, lease_seconds={}",
            self._worker_id,
            self._concurrency,
            self._lease_seconds,
        )
        try:
            while not self._stop_event.is_set():
                cleanup_processed = False
                try:
                    cleanup_processed = await self._cleanup_next_file()
                    self._reap_processing_tasks(processing_tasks)
                    while (
                        not self._stop_event.is_set()
                        and len(processing_tasks) < self._concurrency
                    ):
                        claim = await self._claim_next()
                        if claim is None:
                            break
                        processing_tasks.add(
                            asyncio.create_task(
                                self._process_claim(claim),
                                name=f"resume-processing:{claim.parse_run_id}",
                            )
                        )
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Resume worker iteration failed")

                self._reap_processing_tasks(processing_tasks)
                if self._stop_event.is_set():
                    break
                if processing_tasks:
                    timeout = (
                        None
                        if len(processing_tasks) >= self._concurrency
                        else self._poll_interval
                    )
                    await self._wait_for_processing_tasks(
                        processing_tasks,
                        timeout=timeout,
                    )
                elif not cleanup_processed:
                    await wait_for_any_event(
                        self._stop_event,
                        getattr(self, "_wakeup_event", None),
                        timeout=self._poll_interval,
                    )
        finally:
            await _cancel_tasks(*processing_tasks)
            logger.info("Resume worker stopped: worker_id={}", self._worker_id)

    async def _process_claim(self, claim: ResumeParseClaim) -> None:
        """Run one claimed resume without allowing one failure to stop the pool."""

        try:
            await self._process(claim)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.opt(exception=error).error(
                "Resume worker claim task failed: parse_run_id={}, worker_id={}, "
                "attempt_count={}",
                claim.parse_run_id,
                self._worker_id,
                claim.attempt_count,
            )

    @staticmethod
    def _reap_processing_tasks(
        processing_tasks: set[asyncio.Task[None]],
    ) -> None:
        for task in tuple(processing_tasks):
            if not task.done():
                continue
            processing_tasks.remove(task)
            if not task.cancelled():
                task.result()

    async def _wait_for_processing_tasks(
        self,
        processing_tasks: set[asyncio.Task[None]],
        *,
        timeout: float | None,
    ) -> None:
        stop_waiter = asyncio.create_task(
            self._stop_event.wait(),
            name="resume-worker-stop-waiter",
        )
        try:
            await asyncio.wait(
                (*processing_tasks, stop_waiter),
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            await _cancel_tasks(stop_waiter)

    async def _cleanup_next_file(self) -> bool:
        claimed = await self._claim_file_deletion()
        if claimed is None:
            return False
        (
            deletion_id,
            workspace_id,
            resume_id,
            object_key,
            attempt,
        ) = claimed
        if not _owned_object_key(workspace_id, resume_id, object_key):
            logger.error(
                "Resume file deletion rejected with invalid ownership: "
                "deletion_id={}, workspace_id={}, resume_id={}, object_key={}",
                deletion_id,
                workspace_id,
                resume_id,
                object_key,
            )
            await self._settle_file_deletion(
                deletion_id=deletion_id,
                workspace_id=workspace_id,
                attempt=attempt,
                error=None,
            )
            return True
        # Storage keys predate tenant prefixes, so the reference check must be
        # global across tenants: a surviving resume/parse run with the same
        # key or resume id still owns the file.
        if await self._object_key_referenced(
            resume_id=resume_id,
            object_key=object_key,
        ):
            logger.info(
                "Resume file deletion skipped because the key is still referenced: "
                "deletion_id={}, workspace_id={}, resume_id={}, object_key={}",
                deletion_id,
                workspace_id,
                resume_id,
                object_key,
            )
            await self._settle_file_deletion(
                deletion_id=deletion_id,
                workspace_id=workspace_id,
                attempt=attempt,
                error=None,
            )
            return True
        error: str | None = None
        try:
            await self._file_storage.delete(object_key)
        except FileNotFoundError:
            pass
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:1000]
            logger.warning(
                "Resume file deletion deferred: deletion_id={}, error_type={}",
                deletion_id,
                type(exc).__name__,
            )
        await self._settle_file_deletion(
            deletion_id=deletion_id,
            workspace_id=workspace_id,
            attempt=attempt,
            error=error,
        )
        return True

    async def _claim_file_deletion(
        self,
    ) -> tuple[str, str, str, str, int] | None:
        now = datetime.now(UTC)
        async with self._session_factory() as session, session.begin():
            set_workspace_scope_bypass(session)
            item = await session.scalar(
                select(ResumeFileDeletion)
                .where(ResumeFileDeletion.due_at <= now)
                .order_by(
                    ResumeFileDeletion.due_at,
                    ResumeFileDeletion.deletion_id,
                )
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if item is None:
                return None
            item.attempts += 1
            item.due_at = now + timedelta(seconds=self._lease_seconds)
            return (
                str(item.deletion_id),
                str(item.workspace_id or ""),
                str(item.resume_id),
                str(item.object_key),
                int(item.attempts),
            )

    async def _object_key_referenced(
        self,
        *,
        resume_id: str,
        object_key: str,
    ) -> bool:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            resume_reference = await session.scalar(
                select(Resume.resume_id)
                .where(
                    (Resume.resume_id == resume_id)
                    | (Resume.object_key == object_key)
                )
                .limit(1)
            )
            if resume_reference is not None:
                return True
            parse_reference = await session.scalar(
                select(ResumeParseRun.parse_run_id)
                .where(
                    (ResumeParseRun.resume_id == resume_id)
                    | (ResumeParseRun.source_object_key == object_key)
                )
                .limit(1)
            )
            return parse_reference is not None

    async def _settle_file_deletion(
        self,
        *,
        deletion_id: str,
        workspace_id: str,
        attempt: int,
        error: str | None,
    ) -> None:
        async with self._session_factory() as session, session.begin():
            if workspace_id:
                set_workspace_scope(session, workspace_id)
            else:
                set_workspace_scope_bypass(session)
            item = await session.scalar(
                select(ResumeFileDeletion)
                .where(
                    ResumeFileDeletion.deletion_id == deletion_id,
                    ResumeFileDeletion.attempts == attempt,
                )
                .with_for_update()
            )
            if item is None:
                return
            if error is None:
                await session.delete(item)
                return
            item.last_error = error
            item.due_at = datetime.now(UTC) + timedelta(
                seconds=min(2 ** min(attempt, 9), 300)
            )

    async def _claim_next(self) -> ResumeParseClaim | None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            async with session.begin():
                return await ResumeRepository(session).claim_next(
                    worker_id=self._worker_id,
                    lease_seconds=self._lease_seconds,
                )

    async def _process(self, claim: ResumeParseClaim) -> None:
        lease_lost = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._heartbeat(claim, lease_lost),
            name=f"resume-heartbeat:{claim.parse_run_id}",
        )
        processing = asyncio.create_task(
            self._parse_claim(claim),
            name=f"resume-processing:{claim.parse_run_id}",
        )
        lost_waiter = asyncio.create_task(lease_lost.wait())
        try:
            done, _ = await asyncio.wait(
                (processing, lost_waiter),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if lost_waiter in done and lease_lost.is_set() and not processing.done():
                logger.warning(
                    "Resume parsing cancelled after lease ownership changed: "
                    "parse_run_id={}, worker_id={}, attempt_count={}",
                    claim.parse_run_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return
            await processing
        except asyncio.CancelledError:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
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
            await _cancel_tasks(processing, heartbeat, lost_waiter)

    async def _parse_claim(self, claim: ResumeParseClaim) -> None:
        if not await self._advance_claim_stage(claim, ResumeParseStage.SOURCE_LOADING):
            return
        content = await self._file_storage.read(claim.object_key)
        if claim.file_size and len(content) != claim.file_size:
            raise ValueError("简历源文件大小与解析版本快照不一致")
        if claim.file_sha256 and sha256(content).hexdigest() != claim.file_sha256:
            raise ValueError("简历源文件摘要与解析版本快照不一致")
        if not await self._advance_claim_stage(claim, ResumeParseStage.TEXT_EXTRACTION):
            return
        cleaning = await self._cleaner.clean(
            content=content,
            media_type=claim.media_type,
            filename=claim.file_name,
        )
        # Page previews are what the review workbench draws evidence boxes on.
        # They are rendered once here, next to the run that produced the boxes,
        # so opening a review is a plain image fetch.
        await self._store_page_previews(claim, content, cleaning)
        if not await self._advance_claim_stage(claim, ResumeParseStage.CLEANING):
            return
        if not await self._advance_claim_stage(claim, ResumeParseStage.SKILL_RECALL):
            return
        candidates = (
            await self._recall_candidates(cleaning, claim.workspace_id)
            if claim.normalize_skills
            else []
        )
        if not await self._advance_claim_stage(claim, ResumeParseStage.LLM_EXTRACTION):
            return
        async with self._llm_semaphore:
            outcome = await self._extractor.extract(
                cleaning,
                candidates,
                hallucination_guard=claim.hallucination_guard,
            )
        if not await self._advance_claim_stage(claim, ResumeParseStage.POST_PROCESSING):
            return
        if not await self._advance_claim_stage(claim, ResumeParseStage.PERSISTING):
            return
        saved = await self._save_success(claim, cleaning, outcome)
        if not saved:
            logger.warning(
                "Resume parse claim lost before success save: {}",
                claim.parse_run_id,
            )

    async def _store_page_previews(
        self,
        claim: ResumeParseClaim,
        content: bytes,
        cleaning: ResumeCleaningResult,
    ) -> None:
        """Render and store one preview image per page the cleaner located.

        Best-effort by design: a resume whose pages will not render is still a
        perfectly good parse, so a failure here is logged and the review falls
        back to text-only evidence rather than failing the run.
        """

        if not cleaning.pages:
            return
        wanted = {page.page_no for page in cleaning.pages}
        try:
            previews = await asyncio.to_thread(
                render_page_previews,
                content=content,
                media_type=claim.media_type,
            )
        except Exception:
            logger.exception("简历页面预览渲染失败 parse_run_id={}", claim.parse_run_id)
            return
        for preview in previews:
            if preview.page_no not in wanted:
                continue
            try:
                await self._file_storage.save(
                    self._file_storage.page_image_object_key(
                        claim.resume_id, claim.parse_run_id, preview.page_no
                    ),
                    preview.content,
                )
            except Exception:
                logger.exception(
                    "简历页面预览写入失败 parse_run_id={} page={}",
                    claim.parse_run_id,
                    preview.page_no,
                )
                return

    async def _advance_claim_stage(
        self,
        claim: ResumeParseClaim,
        stage: ResumeParseStage,
    ) -> bool:
        stage_index = RESUME_PARSE_PROCESSING_STAGES.index(stage.value)
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            async with session.begin():
                advanced = await ResumeRepository(session).advance_claim_stage(
                    parse_run_id=claim.parse_run_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                    stage=stage,
                    progress=_RESUME_STAGE_PROGRESS[stage],
                    completed_stages=RESUME_PARSE_PROCESSING_STAGES[:stage_index],
                )
        if not advanced:
            logger.warning(
                "Resume parse claim lost or stage regressed: "
                "parse_run_id={}, worker_id={}, attempt_count={}, stage={}",
                claim.parse_run_id,
                self._worker_id,
                claim.attempt_count,
                stage.value,
            )
        return advanced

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

    async def _heartbeat(
        self,
        claim: ResumeParseClaim,
        lease_lost: asyncio.Event,
    ) -> None:
        interval = min(self._lease_seconds / 3, 60.0)
        while True:
            await asyncio.sleep(interval)
            try:
                async with self._session_factory() as session:
                    set_workspace_scope(session, claim.workspace_id)
                    async with session.begin():
                        renewed = await ResumeRepository(session).renew_claim(
                            parse_run_id=claim.parse_run_id,
                            worker_id=self._worker_id,
                            attempt_count=claim.attempt_count,
                            lease_seconds=self._lease_seconds,
                        )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "Resume parsing lease renewal failed: parse_run_id={}, "
                    "worker_id={}, attempt_count={}",
                    claim.parse_run_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                continue
            if not renewed:
                lease_lost.set()
                logger.warning(
                    "Resume parsing lease ownership lost: parse_run_id={}, "
                    "worker_id={}, attempt_count={}",
                    claim.parse_run_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return

    async def _save_success(self, claim, cleaning, outcome) -> bool:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            async with session.begin():
                repository = ResumeRepository(session)
                run = await repository.lock_claim(claim.parse_run_id)
                if not _owns_claim(run, self._worker_id, claim.attempt_count):
                    return False
                await repository.delete_run_skills(claim.parse_run_id)
                normalized_names = [
                    normalize_ontology_name(skill.name)
                    for skill in outcome.result.skills
                ]
                canonical_skills = (
                    await repository.resolve_canonical_skills(
                        list(dict.fromkeys(normalized_names))
                    )
                    if claim.normalize_skills
                    else {}
                )
                if not isinstance(canonical_skills, dict):
                    canonical_skills = {}
                auto_skill_proposals = tuple(
                    ResumeAutoSkillProposal(
                        resume_skill_id=f"rskill_{uuid4().hex}",
                        name=skill.name,
                        normalized_name=normalize_resume_skill_name(skill.name),
                        category=skill.category or "other",
                    )
                    for skill in outcome.result.skills
                    if claim.normalize_skills
                    if skill.resolution_status == "needs_review"
                    and skill.resume_skill_id is None
                )
                auto_skills = await repository.get_or_create_auto_skills(
                    auto_skill_proposals
                )
                rows: list[ResumeRunSkill] = []
                for index, skill in enumerate(outcome.result.skills):
                    normalized = normalize_resume_skill_name(skill.name)
                    canonical_skill = canonical_skills.get(
                        normalize_ontology_name(skill.name)
                    )
                    resume_skill_id = skill.resume_skill_id
                    resolution_status = skill.resolution_status
                    resolution_method = skill.resolution_method
                    if claim.normalize_skills and resolution_status == "needs_review":
                        if resume_skill_id is None:
                            created = auto_skills[normalized]
                            resume_skill_id = created.resume_skill_id
                            resolution_method = "auto_created"
                        resolution_status = "resolved"
                    rows.append(
                        ResumeRunSkill(
                            resume_run_skill_id=f"rrskill_{uuid4().hex}",
                            parse_run_id=claim.parse_run_id,
                            source_skill_index=index,
                            resume_skill_id=resume_skill_id,
                            canonical_skill_id=(
                                canonical_skill.skill_id
                                if canonical_skill is not None
                                else None
                            ),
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
                    request_variant=claim.request_variant,
                    normalize_skills=claim.normalize_skills,
                    hallucination_guard=claim.hallucination_guard,
                )
                parsed_result = outcome.result.model_dump(mode="json")
                extracted_profile = outcome.result.evidence_profile
                episode_drafts = (
                    [
                        ExperienceEpisodeDraft.model_validate(
                            episode.model_dump(mode="json", exclude={"episode_id"})
                        )
                        for episode in extracted_profile.episodes
                    ]
                    if extracted_profile is not None
                    else None
                )
                claim_drafts = (
                    [
                        CapabilityClaimDraft.model_validate(
                            claim.model_dump(
                                mode="json", exclude={"claim_id", "episode_id"}
                            )
                        )
                        for claim in extracted_profile.capability_claims
                    ]
                    if extracted_profile is not None
                    else None
                )
                evidence_profile = build_candidate_evidence_profile(
                    parse_run_id=claim.parse_run_id,
                    cleaning_result=run.cleaning_result,
                    work_experiences=outcome.result.work_experiences,
                    project_experiences=outcome.result.project_experiences,
                    skills=[
                        item.model_dump(mode="json") for item in outcome.result.skills
                    ],
                    episode_drafts=episode_drafts,
                    claim_drafts=claim_drafts,
                )
                parsed_result["evidence_profile"] = evidence_profile.model_dump(
                    mode="json"
                )
                parsed_skills = parsed_result.get("skills")
                if isinstance(parsed_skills, list):
                    for row, parsed_skill in zip(rows, parsed_skills, strict=True):
                        if isinstance(parsed_skill, dict):
                            parsed_skill["resume_skill_id"] = row.resume_skill_id
                            parsed_skill["resolution_status"] = row.resolution_status
                            parsed_skill["resolution_method"] = row.resolution_method
                            parsed_skill["canonical_skill_id"] = row.canonical_skill_id
                run.parsed_result = parsed_result
                run.overall_confidence = Decimal(str(outcome.result.overall_confidence))
                run.warnings = list(
                    dict.fromkeys([*cleaning.warnings, *outcome.result.warnings])
                )
                run.input_tokens = outcome.input_tokens
                run.output_tokens = outcome.output_tokens
                run.latency_ms = outcome.latency_ms
                run.finished_at = transition_resume_parse_run(
                    run,
                    status=ResumeParseStatus.SUCCEEDED,
                    stage=ResumeParseStage.COMPLETED,
                    progress=Decimal("1"),
                    completed_stages=list(RESUME_PARSE_PROCESSING_STAGES),
                )
                run.locked_by = None
                run.locked_until = None
                run.error_code = None
                run.error_message = None
                review = await session.scalar(
                    select(ResumeReview)
                    .where(ResumeReview.parse_run_id == claim.parse_run_id)
                    .with_for_update()
                )
                if isinstance(review, ResumeReview):
                    # A successful parse is the first published talent version.
                    # Confidence and unresolved-skill markers remain visible in
                    # the profile, but no longer form a separate admission gate.
                    review.status = ResumeReviewStatus.CONFIRMED.value
                    review.confirmation_source = "auto"
                    review.confirmed_by_actor_id = None
                    review.confirmed_at = run.finished_at
                    review.revision += 1
                    review.updated_at = run.finished_at
                evidence_run_id = (
                    "cev_"
                    + sha256(
                        (
                            claim.parse_run_id
                            + "\x1f"
                            + CANDIDATE_EVIDENCE_BUILDER_VERSION
                        ).encode("utf-8")
                    ).hexdigest()[:32]
                )
                evidence_run = CandidateEvidenceBuildRun(
                    workspace_id=claim.workspace_id,
                    evidence_run_id=evidence_run_id,
                    resume_id=claim.resume_id,
                    resume_parse_run_id=claim.parse_run_id,
                    status=EvidenceBuildStatus.SUCCEEDED.value,
                    builder_version=CANDIDATE_EVIDENCE_BUILDER_VERSION,
                    model_name=run.model_name,
                    prompt_version=run.prompt_version,
                    profile=parsed_result["evidence_profile"],
                    warnings=list(evidence_profile.warnings),
                    finished_at=run.finished_at,
                )
                episode_rows = [
                    CandidateExperienceEpisode(
                        workspace_id=claim.workspace_id,
                        episode_id=episode.episode_id,
                        evidence_run_id=evidence_run_id,
                        episode_type=episode.episode_type.value,
                        title=episode.title,
                        organization=episode.organization,
                        role=episode.role,
                        ownership=episode.ownership.value,
                        evidence_segment_ids=list(episode.evidence_segment_ids),
                        episode_data=episode.model_dump(mode="json"),
                    )
                    for episode in evidence_profile.episodes
                ]
                claim_rows = [
                    CandidateCapabilityClaim(
                        workspace_id=claim.workspace_id,
                        claim_id=item.claim_id,
                        evidence_run_id=evidence_run_id,
                        episode_id=item.episode_id,
                        capability=item.capability,
                        ownership=item.ownership.value,
                        depth=item.depth,
                        inference_state=item.inference_state.value,
                        evidence_segment_ids=list(item.evidence_segment_ids),
                        claim_data=item.model_dump(mode="json"),
                    )
                    for item in evidence_profile.capability_claims
                ]
                await repository.add_candidate_evidence(
                    evidence_run, episode_rows, claim_rows
                )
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
                run.finished_at = transition_resume_parse_run(
                    run,
                    status=ResumeParseStatus.FAILED,
                    stage=ResumeParseStage.FAILED,
                    progress=run.progress or Decimal("0"),
                )
                run.error_code = "RESUME_PARSE_FAILED"
                run.error_message = f"简历解析失败：{type(error).__name__}: {error}"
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
                transition_resume_parse_run(
                    run,
                    status=ResumeParseStatus.PENDING,
                    stage=ResumeParseStage.QUEUED,
                    progress=Decimal("0"),
                    completed_stages=[],
                )
                run.locked_by = None
                run.locked_until = None
                await repository.flush()


async def _cancel_tasks(*tasks: asyncio.Task[Any]) -> None:
    for task in tasks:
        if task.done():
            if not task.cancelled():
                task.exception()
            continue
        await cancel_and_wait(task)


def _owned_object_key(workspace_id: str, resume_id: str, key: str) -> bool:
    path = PurePosixPath(key)
    return bool(
        workspace_id
        and resume_id
        and key == str(path)
        and not path.is_absolute()
        and ".." not in path.parts
        and "\\" not in key
        and len(path.parts) >= 3
        and path.parts[:2] == ("resumes", resume_id)
    )
