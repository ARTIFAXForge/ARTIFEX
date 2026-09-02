"""Recoverable WebSearch -> fetch -> import -> re-analysis worker."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import os
import re
import socket
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from loguru import logger

from artifex.api.schemas.evolution import TimeWindow
from artifex.cleaning import JobPostingCleaner
from artifex.core.async_wait import cancel_and_wait, wait_for_event
from artifex.core.settings import Settings
from artifex.evolution.service import JobEvolutionService
from artifex.evolution.capability_schema import (
    CapabilityEvolutionConfig,
    PostingObservation,
)
from artifex.evolution.ecosystem_reviewer import EcosystemImpactReviewer
from artifex.evolution.web_supplement import (
    ParsedJobPage,
    SupplementWindow,
    build_supplement_queries,
    parse_job_page,
    role_title_match_confidence,
)
from artifex.ingestion.import_service import (
    ImportJobPostingsCommand,
    ImportService,
    ImportTaskNotFoundError,
    ImportTaskNotRerunnableError,
    RawJobPostingCommand,
)
from artifex.models.evolution import CapabilityRetrievalStatus
from artifex.ontology import normalize_ontology_name
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository
from artifex.storage.postgres.role_capability import RoleCapabilityRepository
from artifex.storage.postgres.role_capability_supplement import (
    RoleCapabilitySupplementRepository,
    SupplementClaim,
)
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)
from artifex.websearch.robots import RobotsPolicyCache, RobotsVerdict
from artifex.websearch import (
    SearchResponse,
    WebCrawlRequest,
    WebFetchError,
    WebFetchRequest,
    WebFetchResponse,
    WebSearchError,
    WebSearchService,
)


class SupplementProcessingError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class _RetrievalTarget:
    retrieval_id: str
    target_window: str
    requested_url: str
    source_domain: str


class RoleCapabilitySupplementWorker:
    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        web_search: WebSearchService,
        cleaner: JobPostingCleaner,
        settings: Settings,
        *,
        ecosystem_reviewer: EcosystemImpactReviewer | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._web_search = web_search
        self._robots = RobotsPolicyCache(web_search)
        self._cleaner = cleaner
        self._settings = settings
        self._ecosystem_reviewer = ecosystem_reviewer
        self._poll_interval = settings.role_capability_supplement_poll_interval_seconds
        self._lease_duration = timedelta(
            seconds=settings.role_capability_supplement_lease_seconds
        )
        self._lease_renew_interval = (
            settings.role_capability_supplement_lease_renew_interval_seconds
        )
        self._import_check_after = timedelta(
            seconds=settings.role_capability_supplement_import_check_seconds
        )
        self._import_retry_base = timedelta(
            seconds=settings.role_capability_supplement_import_retry_base_seconds
        )
        self._import_max_retries = (
            settings.role_capability_supplement_import_max_retries
        )
        self._retry_base = timedelta(
            seconds=settings.role_capability_supplement_retry_base_seconds
        )
        self._max_attempts = settings.role_capability_supplement_max_attempts
        self._queries_per_window = (
            settings.role_capability_supplement_queries_per_window
        )
        self._results_per_query = settings.role_capability_supplement_results_per_query
        self._search_concurrency = (
            settings.role_capability_supplement_search_concurrency
        )
        self._max_crawls = settings.role_capability_supplement_max_crawls_per_run
        self._max_corpus_replays = (
            settings.role_capability_supplement_max_corpus_replays_per_run
        )
        self._max_crawl4ai_fallbacks = (
            settings.role_capability_supplement_max_crawl4ai_fallbacks
        )
        self._fetch_concurrency = settings.role_capability_supplement_fetch_concurrency
        self._minimum_text_chars = (
            settings.role_capability_supplement_minimum_text_chars
        )
        self._title_match_min = settings.role_capability_supplement_title_match_min
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:capability-supplement:"
            f"{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()
        self._crawl4ai_budget_lock = asyncio.Lock()
        self._crawl4ai_remaining = 0

    async def run(self) -> None:
        logger.info(
            "Role capability supplement worker started: worker_id={}",
            self._worker_id,
        )
        try:
            while not self._stop_event.is_set():
                try:
                    processed = await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception(
                        "Role capability supplement worker iteration failed"
                    )
                    processed = False
                if not processed:
                    await wait_for_event(self._stop_event, timeout=self._poll_interval)
        finally:
            logger.info("Role capability supplement worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def run_once(self) -> bool:
        claim = await self._claim_next()
        if claim is None:
            return False
        await self._process_with_lease(claim)
        return True

    async def _claim_next(self) -> SupplementClaim | None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            try:
                now = datetime.now(UTC)
                claim = await RoleCapabilitySupplementRepository(session).claim_next(
                    worker_id=self._worker_id,
                    now=now,
                    locked_until=now + self._lease_duration,
                )
                await session.commit()
                return claim
            except BaseException:
                await session.rollback()
                raise

    async def _process_with_lease(self, claim: SupplementClaim) -> None:
        lease_lost = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._maintain_lease(claim, lease_lost),
            name=f"capability-supplement-lease-{claim.supplement_run_id}",
        )
        processing = asyncio.create_task(
            self._process_claim(claim),
            name=f"capability-supplement-work-{claim.supplement_run_id}",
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
                    "Capability supplement work cancelled after lease ownership "
                    "changed: run_id={}, worker_id={}, attempt_count={}",
                    claim.supplement_run_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return
            await processing
        except asyncio.CancelledError:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._shield_cleanup(self._release(claim))
            raise
        except SupplementProcessingError as error:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._fail(claim, code=error.code, message=str(error))
        except Exception as error:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._fail(
                claim,
                code=type(error).__name__.upper(),
                message=str(error) or type(error).__name__,
            )
        else:
            await _cancel_tasks(heartbeat, lost_waiter)

    async def _process_claim(self, claim: SupplementClaim) -> None:
        corpus_replay_count = await self._queue_corpus_replays(claim)
        if claim.previous_status == "waiting_imports" or corpus_replay_count:
            await self._reconcile_imports(claim)
        else:
            await self._discover_fetch_and_queue(claim)

    async def _discover_fetch_and_queue(self, claim: SupplementClaim) -> None:
        queries = build_supplement_queries(
            job_name=claim.job_name,
            role_field=claim.role_field,
            role_level=claim.role_level,
            windows=(
                SupplementWindow(
                    "baseline", claim.baseline_start.date(), claim.baseline_end.date()
                ),
                SupplementWindow(
                    "current", claim.current_start.date(), claim.current_end.date()
                ),
            ),
            maximum_per_window=self._queries_per_window,
        )
        search_semaphore = asyncio.Semaphore(self._search_concurrency)

        async def execute_search(planned):
            response: SearchResponse | None = None
            error_code: str | None = None
            error_message: str | None = None
            try:
                async with search_semaphore:
                    response = await self._web_search.search(
                        planned.query,
                        max_results=self._results_per_query,
                    )
            except asyncio.CancelledError:
                raise
            except Exception as error:
                error_code = type(error).__name__
                error_message = str(error)
            return planned, response, error_code, error_message

        attempts = await asyncio.gather(*(execute_search(item) for item in queries))
        successful_searches = 0
        total_search_hits = 0
        for planned, response, error_code, error_message in attempts:
            if response is not None:
                successful_searches += 1
                total_search_hits += len(response.results)
            await self._record_search(
                claim,
                target_window=planned.target_window,
                query=planned.query,
                response=response,
                error_code=error_code,
                error_message=error_message,
            )
        if successful_searches == 0:
            raise SupplementProcessingError(
                "WEBSEARCH_UNAVAILABLE",
                "全部 WebSearch 查询失败，未进入网页导入",
            )
        if total_search_hits == 0:
            raise SupplementProcessingError(
                "WEBSEARCH_EMPTY",
                "全部 WebSearch 查询均返回空结果，按上游退化处理并等待重试",
            )

        targets = await self._discovered_targets(claim)
        seen_urls: set[str] = set()
        accepted_targets: list[_RetrievalTarget] = []
        for target in targets:
            if target.requested_url in seen_urls:
                await self._update_retrieval(
                    claim,
                    target.retrieval_id,
                    {
                        "status": CapabilityRetrievalStatus.REJECTED.value,
                        "decision_reason_codes": ["duplicate_search_url"],
                    },
                )
                continue
            seen_urls.add(target.requested_url)
            if len(accepted_targets) >= self._max_crawls:
                await self._update_retrieval(
                    claim,
                    target.retrieval_id,
                    {
                        "status": CapabilityRetrievalStatus.REJECTED.value,
                        "decision_reason_codes": ["crawl_budget_exhausted"],
                    },
                )
                continue
            accepted_targets.append(target)

        semaphore = asyncio.Semaphore(self._fetch_concurrency)
        self._crawl4ai_remaining = self._max_crawl4ai_fallbacks

        async def process(target: _RetrievalTarget) -> None:
            async with semaphore:
                await self._fetch_and_queue_one(claim, target)

        await asyncio.gather(*(process(target) for target in accepted_targets))
        queued_count = await self._queued_count(claim)
        if queued_count:
            await self._mark_waiting(claim)
        else:
            await self._reanalyze_and_complete(claim, included_count=0)

    async def _queue_corpus_replays(self, claim: SupplementClaim) -> int:
        if self._max_corpus_replays <= 0:
            return 0
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                role_repository = RoleCapabilityRepository(session)
                source = await role_repository.load_analysis_input(
                    job_id=claim.job_id,
                    baseline_start=claim.baseline_start,
                    current_end=claim.current_end,
                    source_ids=None,
                )
                if source is None:
                    raise SupplementProcessingError(
                        "SUPPLEMENT_ROLE_MISSING",
                        "补齐任务的目标岗位不存在",
                    )
                supplement_repository = RoleCapabilitySupplementRepository(session)
                already_queued = await supplement_repository.corpus_replay_raw_ids(
                    claim
                )
                remaining_replays = max(
                    0,
                    self._max_corpus_replays - len(already_queued),
                )
                candidates = _corpus_replay_candidates(
                    claim,
                    source.observations,
                    excluded_posting_ids=already_queued,
                    limit=remaining_replays,
                )
                import_service = ImportService(
                    ImportTaskRepository(session),
                    session,
                    self._cleaner,
                )
                for rank, (target_window, observation) in enumerate(
                    candidates,
                    start=1,
                ):
                    result = await import_service.reprocess_raw_posting_in_transaction(
                        observation.posting_id,
                        reason=(
                            "岗位能力补齐固定抽取 cohort："
                            f"{claim.target_cohort.to_dict()}"
                        ),
                    )
                    now = datetime.now(UTC)
                    await supplement_repository.record_corpus_replay(
                        claim,
                        observation=observation,
                        target_window=target_window,
                        import_task_id=result.task_id,
                        import_attempts=[
                            _import_attempt(
                                result.task_id,
                                status=result.status,
                                at=now,
                                metadata={
                                    "source_cohort": (
                                        observation.cohort.to_dict()
                                        if observation.cohort is not None
                                        else None
                                    ),
                                    "target_cohort": claim.target_cohort.to_dict(),
                                },
                            )
                        ],
                        search_rank=rank,
                        now=now,
                    )
                await session.commit()
                return len(candidates)
            except BaseException:
                await session.rollback()
                raise

    async def _fetch_and_queue_one(
        self,
        claim: SupplementClaim,
        target: _RetrievalTarget,
    ) -> None:
        response: WebFetchResponse | None = None
        parsed: ParsedJobPage | None = None
        crawl4ai_used = False
        crawl_budget_exhausted = False
        fetch_mode = "http"
        # 主 HTTP 路径此前不看 robots.txt，只有 crawl4ai 回退路径校验；方案要求
        # 不得绕过站点反爬，所以两条路径都先过同一份按 origin 缓存的策略。
        robots = await self._robots.verdict(
            target.requested_url,
            allowed_domains=(target.source_domain,),
        )
        if robots in {RobotsVerdict.DISALLOWED, RobotsVerdict.FORBIDDEN}:
            await self._update_retrieval(
                claim,
                target.retrieval_id,
                {
                    "status": CapabilityRetrievalStatus.FETCH_FAILED.value,
                    "fetch_mode": fetch_mode,
                    "crawl4ai_used": False,
                    "error_code": "ROBOTS_DISALLOWED",
                    "error_message": (
                        "robots.txt 不允许抓取该地址"
                        if robots is RobotsVerdict.DISALLOWED
                        else "站点拒绝提供 robots.txt（401/403），按全站禁止处理"
                    ),
                    "decision_reason_codes": ["robots_disallowed"],
                    "fetched_at": datetime.now(UTC),
                },
            )
            return
        try:
            response = await self._web_search.fetch_page(
                WebFetchRequest(
                    url=target.requested_url,
                    allowed_ports=frozenset({80, 443}),
                    max_response_bytes=5 * 1024 * 1024,
                    total_timeout_seconds=20,
                ),
                allowed_domains=(target.source_domain,),
            )
            if 200 <= response.status_code < 300:
                parsed = parse_job_page(
                    response.content,
                    content_type=response.content_type,
                    minimum_text_chars=self._minimum_text_chars,
                    expected_role=claim.job_name,
                )
            if parsed is None and await self._take_crawl4ai_slot():
                crawl4ai_used = True
                fetch_mode = "crawl4ai"
                response = await self._web_search.crawl_page(
                    WebCrawlRequest(
                        url=target.requested_url,
                        render_javascript=True,
                        wait_for_min_text_chars=self._minimum_text_chars,
                        check_robots_txt=True,
                        allowed_ports=frozenset({80, 443}),
                        max_response_bytes=5 * 1024 * 1024,
                        total_timeout_seconds=20,
                    ),
                    allowed_domains=(target.source_domain,),
                )
                if 200 <= response.status_code < 300:
                    parsed = parse_job_page(
                        response.content,
                        content_type=response.content_type,
                        minimum_text_chars=self._minimum_text_chars,
                        expected_role=claim.job_name,
                    )
            elif parsed is None:
                crawl_budget_exhausted = True
        except (WebSearchError, ValueError) as error:
            values = {
                "status": CapabilityRetrievalStatus.FETCH_FAILED.value,
                "fetch_mode": fetch_mode,
                "crawl4ai_used": crawl4ai_used,
                "error_code": getattr(error, "code", type(error).__name__),
                "error_message": str(error)[:4000],
                "decision_reason_codes": ["page_fetch_failed"],
                "fetched_at": datetime.now(UTC),
            }
            if isinstance(error, WebFetchError):
                values["http_status_code"] = error.status_code
            await self._update_retrieval(claim, target.retrieval_id, values)
            return

        if response is None:
            raise RuntimeError("网页抓取未返回响应")
        common_values = {
            "final_url": response.final_url,
            "http_status_code": response.status_code,
            "content_type": response.content_type,
            "content_digest": response.content_digest,
            "content_bytes": len(response.content),
            "fetch_mode": fetch_mode,
            "crawl4ai_used": crawl4ai_used,
            "fetched_at": response.fetched_at,
        }
        if parsed is None:
            await self._update_retrieval(
                claim,
                target.retrieval_id,
                {
                    **common_values,
                    "status": CapabilityRetrievalStatus.REJECTED.value,
                    "decision_reason_codes": [
                        "page_not_auditable_job_posting",
                        *(
                            ["crawl4ai_budget_exhausted"]
                            if crawl_budget_exhausted
                            else []
                        ),
                    ],
                },
            )
            return
        title_confidence = role_title_match_confidence(claim.job_name, parsed.title)
        reasons: list[str] = []
        observed_window = _observed_window(claim, parsed.published_at)
        audit_codes: list[str] = []
        if observed_window is None:
            reasons.append("published_at_outside_analysis_windows")
        elif observed_window != target.target_window:
            audit_codes.append("search_window_reclassified")
        if title_confidence < self._title_match_min:
            reasons.append("title_role_mismatch")
        if _employment_track_mismatch(claim.role_level, parsed.title):
            reasons.append("employment_track_mismatch")
        observed_values = {
            **common_values,
            "observed_title": parsed.title,
            "observed_company": parsed.company,
            "observed_location": parsed.location,
            "observed_published_at": parsed.published_at,
            "observed_window": observed_window,
            "role_match_confidence": title_confidence,
        }
        if reasons:
            await self._update_retrieval(
                claim,
                target.retrieval_id,
                {
                    **observed_values,
                    "status": CapabilityRetrievalStatus.REJECTED.value,
                    "decision_reason_codes": reasons,
                },
            )
            return
        await self._queue_import(
            claim,
            target,
            parsed=parsed,
            final_url=response.final_url,
            observed_values=observed_values,
            audit_codes=audit_codes,
        )

    async def _queue_import(
        self,
        claim: SupplementClaim,
        target: _RetrievalTarget,
        *,
        parsed: ParsedJobPage,
        final_url: str,
        observed_values: dict[str, object],
        audit_codes: list[str],
    ) -> None:
        domain = (urlsplit(final_url).hostname or target.source_domain).casefold()
        scheme = urlsplit(final_url).scheme or "https"
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                repository = RoleCapabilitySupplementRepository(session)
                source = await repository.ensure_web_source(
                    workspace_id=claim.workspace_id,
                    domain=domain,
                    scheme=scheme,
                )
                external_id = "capability:" + sha256(final_url.encode()).hexdigest()
                result = await ImportService(
                    ImportTaskRepository(session),
                    session,
                    self._cleaner,
                ).create_job_postings_import_in_transaction(
                    ImportJobPostingsCommand(
                        source_id=source.source_id,
                        items=[
                            RawJobPostingCommand(
                                external_id=external_id,
                                title=parsed.title,
                                company=parsed.company,
                                location=parsed.location,
                                raw_text=parsed.raw_text,
                                url=final_url,
                                published_at=parsed.published_at,
                            )
                        ],
                    )
                )
                now = datetime.now(UTC)
                import_attempts = [
                    _import_attempt(result.task_id, status=result.status, at=now)
                ]
                if result.accepted_count != 1:
                    await repository.update_retrieval(
                        claim,
                        retrieval_id=target.retrieval_id,
                        now=now,
                        values={
                            **observed_values,
                            "source_id": source.source_id,
                            "import_task_id": result.task_id,
                            "import_attempts": import_attempts,
                            "status": CapabilityRetrievalStatus.REJECTED.value,
                            "decision_reason_codes": [
                                *audit_codes,
                                "import_not_accepted",
                            ],
                        },
                    )
                else:
                    await repository.update_retrieval(
                        claim,
                        retrieval_id=target.retrieval_id,
                        now=now,
                        values={
                            **observed_values,
                            "source_id": source.source_id,
                            "import_task_id": result.task_id,
                            "import_attempts": import_attempts,
                            "status": CapabilityRetrievalStatus.IMPORT_QUEUED.value,
                            "decision_reason_codes": [*audit_codes, "import_queued"],
                        },
                    )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _reconcile_imports(self, claim: SupplementClaim) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                repository = RoleCapabilitySupplementRepository(session)
                retrievals = await repository.list_retrievals(
                    claim,
                    statuses=(
                        CapabilityRetrievalStatus.IMPORT_QUEUED.value,
                        CapabilityRetrievalStatus.IMPORT_SUCCEEDED.value,
                    ),
                )
                next_check_after: timedelta | None = None
                for retrieval in retrievals:
                    now = datetime.now(UTC)
                    if retrieval.next_import_retry_at is not None:
                        retry_after = retrieval.next_import_retry_at - now
                        if retry_after.total_seconds() > 0:
                            next_check_after = _earliest_delay(
                                next_check_after,
                                retry_after,
                            )
                            continue
                        if retrieval.import_task_id is None:
                            await repository.update_retrieval(
                                claim,
                                retrieval_id=retrieval.retrieval_id,
                                now=now,
                                values={
                                    "status": (
                                        CapabilityRetrievalStatus.IMPORT_FAILED.value
                                    ),
                                    "next_import_retry_at": None,
                                    "error_code": "SUPPLEMENT_IMPORT_TASK_MISSING",
                                    "error_message": (
                                        "导入重试到期但原 ImportTask 标识缺失"
                                    ),
                                    "decision_reason_codes": [
                                        *retrieval.decision_reason_codes,
                                        "import_retry_failed",
                                    ],
                                },
                            )
                            continue
                        try:
                            replay = await ImportService(
                                ImportTaskRepository(session),
                                session,
                                self._cleaner,
                            ).retry_failed_task(retrieval.import_task_id)
                        except (
                            ImportTaskNotFoundError,
                            ImportTaskNotRerunnableError,
                        ) as error:
                            await repository.update_retrieval(
                                claim,
                                retrieval_id=retrieval.retrieval_id,
                                now=now,
                                values={
                                    "status": (
                                        CapabilityRetrievalStatus.IMPORT_FAILED.value
                                    ),
                                    "next_import_retry_at": None,
                                    "error_code": "SUPPLEMENT_IMPORT_RETRY_FAILED",
                                    "error_message": str(error)[:4000],
                                    "decision_reason_codes": [
                                        *retrieval.decision_reason_codes,
                                        "import_retry_failed",
                                    ],
                                },
                            )
                            continue
                        await repository.update_retrieval(
                            claim,
                            retrieval_id=retrieval.retrieval_id,
                            now=now,
                            values={
                                "import_task_id": replay.task_id,
                                "import_retry_count": retrieval.import_retry_count + 1,
                                "import_attempts": [
                                    *retrieval.import_attempts,
                                    _import_attempt(
                                        replay.task_id,
                                        status=replay.status,
                                        at=now,
                                    ),
                                ],
                                "next_import_retry_at": None,
                                "error_code": None,
                                "error_message": None,
                                "decision_reason_codes": _reason_codes(
                                    retrieval.decision_reason_codes,
                                    remove=("import_retry_scheduled",),
                                    add=("import_retry_queued",),
                                ),
                            },
                        )
                        next_check_after = _earliest_delay(
                            next_check_after,
                            self._import_check_after,
                        )
                        continue
                    outcome = await repository.import_outcome(retrieval)
                    if outcome.status == "pending":
                        next_check_after = _earliest_delay(
                            next_check_after,
                            self._import_check_after,
                        )
                        continue
                    if outcome.status != "succeeded":
                        attempts = [
                            *retrieval.import_attempts,
                            _import_attempt(
                                retrieval.import_task_id,
                                status="failed",
                                at=now,
                                error_code=outcome.error_code,
                                error_message=outcome.error_message,
                            ),
                        ]
                        if (
                            _retryable_import_error(outcome.error_code)
                            and retrieval.import_retry_count < self._import_max_retries
                        ):
                            retry_after = self._import_retry_base * (
                                2**retrieval.import_retry_count
                            )
                            await repository.update_retrieval(
                                claim,
                                retrieval_id=retrieval.retrieval_id,
                                now=now,
                                values={
                                    "status": (
                                        CapabilityRetrievalStatus.IMPORT_QUEUED.value
                                    ),
                                    "raw_posting_id": outcome.raw_posting_id,
                                    "import_attempts": attempts,
                                    "next_import_retry_at": now + retry_after,
                                    "error_code": outcome.error_code,
                                    "error_message": outcome.error_message,
                                    "decision_reason_codes": _reason_codes(
                                        retrieval.decision_reason_codes,
                                        remove=("import_retry_queued",),
                                        add=("import_retry_scheduled",),
                                    ),
                                },
                            )
                            next_check_after = _earliest_delay(
                                next_check_after,
                                retry_after,
                            )
                            continue
                        await repository.update_retrieval(
                            claim,
                            retrieval_id=retrieval.retrieval_id,
                            now=now,
                            values={
                                "status": CapabilityRetrievalStatus.IMPORT_FAILED.value,
                                "raw_posting_id": outcome.raw_posting_id,
                                "import_attempts": attempts,
                                "next_import_retry_at": None,
                                "error_code": outcome.error_code
                                or "SUPPLEMENT_IMPORT_FAILED",
                                "error_message": outcome.error_message,
                                "decision_reason_codes": _reason_codes(
                                    retrieval.decision_reason_codes,
                                    remove=(
                                        "import_retry_queued",
                                        "import_retry_scheduled",
                                    ),
                                    add=("import_failed",),
                                ),
                            },
                        )
                        continue
                    reasons = _post_import_reasons(claim, outcome)
                    included = not reasons
                    audit_codes = [
                        code
                        for code in retrieval.decision_reason_codes
                        if code != "import_queued"
                    ]
                    await repository.update_retrieval(
                        claim,
                        retrieval_id=retrieval.retrieval_id,
                        now=now,
                        values={
                            "status": (
                                CapabilityRetrievalStatus.INCLUDED.value
                                if included
                                else CapabilityRetrievalStatus.REJECTED.value
                            ),
                            "raw_posting_id": outcome.raw_posting_id,
                            "extraction_id": outcome.extraction_id,
                            "job_version_id": outcome.job_version_id,
                            "matched_job_id": outcome.matched_job_id,
                            "role_match_confidence": outcome.role_confidence,
                            "extraction_cohort": (
                                outcome.extraction_cohort.to_dict()
                                if outcome.extraction_cohort is not None
                                else None
                            ),
                            "duplicate_content": outcome.duplicate_content,
                            "import_attempts": [
                                *retrieval.import_attempts,
                                _import_attempt(
                                    retrieval.import_task_id,
                                    status="succeeded",
                                    at=now,
                                ),
                            ],
                            "next_import_retry_at": None,
                            "decision_reason_codes": (
                                [*audit_codes, "role_validated_after_extraction"]
                                if included
                                else [*audit_codes, *reasons]
                            ),
                        },
                    )
                if next_check_after is not None:
                    await repository.defer_waiting(
                        claim,
                        now=datetime.now(UTC),
                        check_after=next_check_after,
                    )
                    await session.commit()
                    return
                included_count = await repository.count_retrievals(
                    claim,
                    statuses=(CapabilityRetrievalStatus.INCLUDED.value,),
                )
                has_websearch = await repository.has_websearch_retrievals(claim)
                await session.commit()
            except BaseException:
                await session.rollback()
                raise
        baseline_count, current_count = await self._target_cohort_window_counts(claim)
        # Counts are diagnostic signals, not readiness gates.  Once the target
        # extraction cohort exists in both windows, re-run the analysis and let
        # temporal/statistical/evidence quality decide the result.
        if baseline_count > 0 and current_count > 0:
            await self._reanalyze_and_complete(claim, included_count=included_count)
            return
        if not has_websearch:
            await self._discover_fetch_and_queue(claim)
            return
        await self._reanalyze_and_complete(claim, included_count=included_count)

    async def _reanalyze_and_complete(
        self,
        claim: SupplementClaim,
        *,
        included_count: int,
    ) -> None:
        baseline_count, current_count = await self._target_cohort_window_counts(claim)
        cohort_complete = baseline_count > 0 and current_count > 0
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                role_repository = RoleCapabilityRepository(session)
                task = await JobEvolutionService(
                    role_repository,
                    session,
                    self._settings,
                    ecosystem_repository=EcosystemTrendRepository(session),
                    ecosystem_reviewer=self._ecosystem_reviewer,
                ).analyze(
                    job_id=claim.job_id,
                    baseline_window=TimeWindow(
                        start=claim.baseline_start.date(),
                        end=claim.baseline_end.date(),
                    ),
                    current_window=TimeWindow(
                        start=claim.current_start.date(),
                        end=claim.current_end.date(),
                    ),
                    source_ids=[],
                    min_confidence=claim.min_confidence,
                    allow_web_supplement=False,
                    preferred_cohort=claim.target_cohort,
                )
                if task is None:
                    raise SupplementProcessingError(
                        "SUPPLEMENT_ROLE_MISSING",
                        "补齐完成后目标岗位不存在",
                    )
                await RoleCapabilitySupplementRepository(session).complete(
                    claim,
                    now=datetime.now(UTC),
                    result_evolution_id=task.evolution_id,
                    result_ready=task.ready,
                    error_code=(
                        "TARGET_COHORT_WINDOW_INCOMPLETE"
                        if not cohort_complete
                        else ("NO_INCLUDED_JD" if included_count == 0 else None)
                    ),
                    error_message=(
                        (
                            "目标抽取 cohort 未覆盖全部分析窗口："
                            f"baseline={baseline_count}, current={current_count}"
                        )
                        if not cohort_complete
                        else (
                            "搜索与抓取已完成，但没有通过全部硬门槛的独立 JD"
                            if included_count == 0
                            else None
                        )
                    ),
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _record_search(
        self,
        claim: SupplementClaim,
        *,
        target_window: str,
        query: str,
        response: SearchResponse | None,
        error_code: str | None,
        error_message: str | None,
    ) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                await RoleCapabilitySupplementRepository(session).record_search(
                    claim,
                    target_window=target_window,
                    query=query,
                    response=response,
                    now=datetime.now(UTC),
                    error_code=error_code,
                    error_message=error_message,
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _take_crawl4ai_slot(self) -> bool:
        async with self._crawl4ai_budget_lock:
            if self._crawl4ai_remaining <= 0:
                return False
            self._crawl4ai_remaining -= 1
            return True

    async def _discovered_targets(
        self, claim: SupplementClaim
    ) -> list[_RetrievalTarget]:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            rows = await RoleCapabilitySupplementRepository(session).list_retrievals(
                claim,
                statuses=(CapabilityRetrievalStatus.DISCOVERED.value,),
            )
            targets = [
                _RetrievalTarget(
                    retrieval_id=row.retrieval_id,
                    target_window=row.target_window,
                    requested_url=row.requested_url,
                    source_domain=row.source_domain,
                )
                for row in rows
            ]
            await session.rollback()
            return targets

    async def _queued_count(self, claim: SupplementClaim) -> int:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            rows = await RoleCapabilitySupplementRepository(session).list_retrievals(
                claim,
                statuses=(CapabilityRetrievalStatus.IMPORT_QUEUED.value,),
            )
            await session.rollback()
            return len(rows)

    async def _target_cohort_window_counts(
        self,
        claim: SupplementClaim,
    ) -> tuple[int, int]:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            source = await RoleCapabilityRepository(session).load_analysis_input(
                job_id=claim.job_id,
                baseline_start=claim.baseline_start,
                current_end=claim.current_end,
                source_ids=None,
            )
            await session.rollback()
        if source is None:
            return (0, 0)
        return _target_cohort_counts(claim, source.observations)

    async def _update_retrieval(
        self,
        claim: SupplementClaim,
        retrieval_id: str,
        values: dict[str, object],
    ) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                await RoleCapabilitySupplementRepository(session).update_retrieval(
                    claim,
                    retrieval_id=retrieval_id,
                    now=datetime.now(UTC),
                    values=values,
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _mark_waiting(self, claim: SupplementClaim) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                await RoleCapabilitySupplementRepository(session).mark_waiting(
                    claim,
                    now=datetime.now(UTC),
                    check_after=self._import_check_after,
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _maintain_lease(
        self,
        claim: SupplementClaim,
        lease_lost: asyncio.Event,
    ) -> None:
        while True:
            await asyncio.sleep(self._lease_renew_interval)
            async with self._session_factory() as session:
                set_workspace_scope(session, claim.workspace_id)
                try:
                    now = datetime.now(UTC)
                    renewed = await RoleCapabilitySupplementRepository(
                        session
                    ).renew_claim(
                        claim,
                        now=now,
                        locked_until=now + self._lease_duration,
                    )
                    await session.commit()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    await session.rollback()
                    logger.exception(
                        "Capability supplement lease renewal failed: run_id={}",
                        claim.supplement_run_id,
                    )
                    continue
            if not renewed:
                lease_lost.set()
                logger.warning(
                    "Capability supplement lease ownership lost: run_id={}, "
                    "worker_id={}, attempt_count={}",
                    claim.supplement_run_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return

    async def _release(self, claim: SupplementClaim) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                await RoleCapabilitySupplementRepository(session).release_claim(
                    claim,
                    now=datetime.now(UTC),
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _fail(self, claim: SupplementClaim, *, code: str, message: str) -> None:
        multiplier = 2 ** max(claim.failure_count, 0)
        retry_after = min(self._retry_base * multiplier, timedelta(hours=1))
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                await RoleCapabilitySupplementRepository(session).fail(
                    claim,
                    now=datetime.now(UTC),
                    error_code=code[:100],
                    error_message=message,
                    retry_after=retry_after,
                    max_attempts=self._max_attempts,
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    @staticmethod
    async def _shield_cleanup(cleanup: object) -> None:
        with suppress(TimeoutError):
            await asyncio.shield(asyncio.wait_for(cleanup, timeout=5))  # type: ignore[arg-type]


def _corpus_replay_candidates(
    claim: SupplementClaim,
    observations: tuple[PostingObservation, ...],
    *,
    excluded_posting_ids: set[str],
    limit: int,
) -> tuple[tuple[str, PostingObservation], ...]:
    if limit <= 0:
        return ()
    role_confidence_min = CapabilityEvolutionConfig().minimum_role_confidence
    target_posting_ids = {
        item.posting_id for item in observations if item.cohort == claim.target_cohort
    }
    target_hashes = {
        item.content_hash
        for item in observations
        if item.cohort == claim.target_cohort
        and item.role_confidence >= role_confidence_min
        and item.published_at is not None
        and _observed_window(claim, item.published_at) is not None
    }
    by_window: dict[str, list[PostingObservation]] = {
        "baseline": [],
        "current": [],
    }
    seen_postings: set[str] = set(excluded_posting_ids)
    seen_hashes: set[str] = set(target_hashes)
    for item in sorted(
        observations,
        key=lambda value: (
            value.published_at or claim.current_end,
            value.posting_id,
            value.cohort.key if value.cohort is not None else "",
        ),
    ):
        if (
            item.posting_id in seen_postings
            or item.posting_id in target_posting_ids
            or item.content_hash in seen_hashes
            or item.published_at is None
            or item.role_confidence < role_confidence_min
        ):
            continue
        window = _observed_window(claim, item.published_at)
        if window is None:
            continue
        seen_postings.add(item.posting_id)
        seen_hashes.add(item.content_hash)
        by_window[window].append(item)

    baseline_count, current_count = _target_cohort_counts(claim, observations)
    order = (
        ("baseline", "current")
        if baseline_count <= current_count
        else ("current", "baseline")
    )
    selected: list[tuple[str, PostingObservation]] = []
    while len(selected) < limit and any(by_window.values()):
        for window in order:
            if by_window[window] and len(selected) < limit:
                selected.append((window, by_window[window].pop(0)))
    return tuple(selected)


def _target_cohort_counts(
    claim: SupplementClaim,
    observations: tuple[PostingObservation, ...],
) -> tuple[int, int]:
    role_confidence_min = CapabilityEvolutionConfig().minimum_role_confidence
    hashes: dict[str, set[str]] = {"baseline": set(), "current": set()}
    for item in observations:
        if (
            item.cohort != claim.target_cohort
            or item.published_at is None
            or item.role_confidence < role_confidence_min
        ):
            continue
        window = _observed_window(claim, item.published_at)
        if window is not None:
            hashes[window].add(item.content_hash)
    hashes["baseline"] -= hashes["current"]
    return len(hashes["baseline"]), len(hashes["current"])


def _observed_window(claim: SupplementClaim, published_at: datetime) -> str | None:
    if claim.baseline_start <= published_at <= claim.baseline_end:
        return "baseline"
    if claim.current_start <= published_at <= claim.current_end:
        return "current"
    return None


def _post_import_reasons(claim: SupplementClaim, outcome) -> list[str]:
    reasons: list[str] = []
    if outcome.duplicate_content:
        reasons.append("duplicate_content_reused")
    if normalize_ontology_name(
        outcome.normalized_name or ""
    ) != normalize_ontology_name(claim.job_name):
        reasons.append("extracted_role_name_mismatch")
    if (outcome.role_field or "") != claim.role_field:
        reasons.append("extracted_role_field_mismatch")
    if (outcome.role_level or "") != claim.role_level:
        reasons.append("extracted_role_level_mismatch")
    if (
        outcome.role_confidence or 0.0
    ) < CapabilityEvolutionConfig().minimum_role_confidence:
        reasons.append("extracted_role_confidence_low")
    if outcome.extraction_cohort != claim.target_cohort:
        reasons.append("extraction_cohort_mismatch")
    return reasons


def _employment_track_mismatch(role_level: str, title: str) -> bool:
    if role_level not in {"intermediate", "senior", "expert"}:
        return False
    return bool(
        re.search(
            r"(?:校招|校园招聘|应届|毕业生|实习|\b20\d{2}届\b)",
            title,
            re.IGNORECASE,
        )
    )


def _retryable_import_error(error_code: str | None) -> bool:
    if not error_code:
        return False
    normalized = error_code.upper()
    return normalized.endswith(("_RATE_LIMITED", "_TIMEOUT")) or normalized in {
        "LLM_RATE_LIMITED",
        "LLM_TIMEOUT",
        "LLM_UNAVAILABLE",
    }


def _import_attempt(
    task_id: str | None,
    *,
    status: str,
    at: datetime,
    error_code: str | None = None,
    error_message: str | None = None,
    metadata: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "task_id": task_id,
        "status": status,
        "error_code": error_code,
        "error_message": error_message[:1000] if error_message else None,
        "metadata": metadata or {},
        "recorded_at": at.isoformat(),
    }


def _reason_codes(
    current: list[str],
    *,
    remove: tuple[str, ...] = (),
    add: tuple[str, ...] = (),
) -> list[str]:
    removed = set(remove)
    return list(
        dict.fromkeys([*(item for item in current if item not in removed), *add])
    )


def _earliest_delay(
    current: timedelta | None,
    candidate: timedelta,
) -> timedelta:
    bounded = max(candidate, timedelta(milliseconds=100))
    return bounded if current is None else min(current, bounded)


async def _cancel_tasks(*tasks: asyncio.Task[Any]) -> None:
    for task in tasks:
        if task.done():
            if not task.cancelled():
                task.exception()
            continue
        await cancel_and_wait(task)


__all__ = ["RoleCapabilitySupplementWorker", "SupplementProcessingError"]
