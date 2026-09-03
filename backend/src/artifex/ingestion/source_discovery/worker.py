from __future__ import annotations

import asyncio
from collections.abc import Sequence
from contextlib import suppress
from copy import deepcopy
from datetime import UTC, datetime, timedelta
import json
import os
import re
import socket
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from bs4 import BeautifulSoup
from loguru import logger

from artifex.cleaning import JobPostingCleaner
from artifex.core.async_wait import cancel_and_wait, wait_for_event
from artifex.core.retry import capped_exponential_backoff
from artifex.core.settings import Settings
from artifex.ingestion.import_service import (
    DiscoveryImportPreparationError,
    ImportService,
    RawJobPostingCommand,
)
from artifex.ingestion.source_discovery.identity import build_source_job_identity
from artifex.ingestion.source_discovery.parser import CrawlExecutor, initial_page_state
from artifex.ingestion.source_discovery.profiles import (
    CrawlProfileSpec,
    EndpointProfile,
)
from artifex.ingestion.source_discovery.profiler import (
    SourceProfileError,
    SourceProfiler,
)
from artifex.models.data_source import DataSourceStatus
from artifex.models.outbox import OutboxEventType
from artifex.models.source_discovery import CandidateStatus, CrawlRunType
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.import_tasks import ImportTaskRepository
from artifex.storage.postgres.job_status import (
    DiscoveryListingObservation,
    JobStatusRepository,
)
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.source_discovery import (
    CandidateClaim,
    CheckpointRecord,
    CrawlRunClaim,
    DiscoveryRunContext,
    EndpointRecord,
    ObservedCandidate,
    PagePersistenceResult,
    SourceDiscoveryRepository,
)
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)
from artifex.websearch.encoding import decode_http_body
from artifex.websearch import (
    InvalidWebUrlError,
    SSRFBlockedError,
    WebCrawlRequest,
    WebFetchError,
    WebSearchService,
)


_ERROR_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_ERROR_SECRET_RE = re.compile(
    r"\b(cookie|authorization|access[_-]?token|refresh[_-]?token|token|secret|"
    r"password|api[_-]?key|signature|credential|jwt|session)\b\s*[:=]\s*"
    r"(?:bearer\s+)?[^\s,;]+",
    re.IGNORECASE,
)
_ERROR_EMAIL_RE = re.compile(
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    re.IGNORECASE,
)
_ERROR_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
_ERROR_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]+")
_ERROR_WHITESPACE_RE = re.compile(r"\s+")


class CandidateProcessingError(RuntimeError):
    def __init__(self, code: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class SourceDiscoveryRunError(RuntimeError):
    """整轮发现运行失败：没有任何入口回放成功，附带逐入口诊断。

    ``endpoint_reports`` 与 Probe 路径 ``SourceProfileError.endpoint_reports`` 同形，
    由 ``_fail_run`` 经 ``_safe_endpoint_reports`` 写入 ``crawl_runs.stats_json``。
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool,
        endpoint_reports: Sequence[dict[str, Any]] = (),
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.endpoint_reports = tuple(deepcopy(report) for report in endpoint_reports)


class SourceDiscoveryWorker:
    """Run discovery, package review batches, and stage human-selected candidates."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        profiler: SourceProfiler,
        executor: CrawlExecutor,
        web_search: WebSearchService,
        cleaner: JobPostingCleaner,
        settings: Settings,
        *,
        worker_id: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._profiler = profiler
        self._executor = executor
        self._web_search = web_search
        self._cleaner = cleaner
        self._poll_interval = settings.source_discovery_poll_interval_seconds
        self._lease_duration = timedelta(
            seconds=settings.source_discovery_lease_seconds
        )
        self._lease_renew_interval = (
            settings.source_discovery_lease_renew_interval_seconds
        )
        self._max_candidate_attempts = settings.source_discovery_max_candidate_attempts
        self._retry_base = timedelta(
            seconds=settings.source_discovery_retry_base_seconds
        )
        self._retry_max = timedelta(hours=1)
        self._import_check_after = timedelta(
            seconds=settings.source_discovery_import_check_seconds
        )
        self._schedule_batch_size = settings.source_discovery_schedule_batch_size
        self._full_scan_interval = timedelta(
            seconds=settings.source_discovery_full_scan_interval_seconds
        )
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:source-discovery:{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()
        self._prefer_candidate = False

    async def run(self) -> None:
        logger.info("Source discovery worker started: worker_id={}", self._worker_id)
        try:
            while not self._stop_event.is_set():
                try:
                    processed = await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Source discovery worker iteration failed")
                    processed = False
                if not processed:
                    await wait_for_event(self._stop_event, timeout=self._poll_interval)
        finally:
            logger.info("Source discovery worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def run_once(self) -> bool:
        await self._schedule_due_runs()
        packaged = await self._package_discovered_candidates()
        self._prefer_candidate = not self._prefer_candidate
        if self._prefer_candidate:
            candidate = await self._claim_candidate()
            if candidate is not None:
                await self._process_candidate_with_lease(candidate)
                return True
        run_claim = await self._claim_run()
        if run_claim is not None:
            await self._process_run_with_lease(run_claim)
            return True
        candidate = await self._claim_candidate()
        if candidate is not None:
            await self._process_candidate_with_lease(candidate)
            return True
        return packaged > 0

    async def _schedule_due_runs(self) -> None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            try:
                await SourceDiscoveryRepository(session).schedule_due_runs(
                    now=datetime.now(UTC),
                    limit=self._schedule_batch_size,
                    full_scan_interval=self._full_scan_interval,
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _package_discovered_candidates(self) -> int:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            try:
                task_ids = await SourceDiscoveryRepository(
                    session
                ).package_discovered_candidates(now=datetime.now(UTC))
                await session.commit()
                return len(task_ids)
            except BaseException:
                await session.rollback()
                raise

    async def _claim_run(self) -> CrawlRunClaim | None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            try:
                now = datetime.now(UTC)
                claim = await SourceDiscoveryRepository(session).claim_next_run(
                    worker_id=self._worker_id,
                    now=now,
                    locked_until=now + self._lease_duration,
                )
                await session.commit()
                return claim
            except BaseException:
                await session.rollback()
                raise

    async def _claim_candidate(self) -> CandidateClaim | None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            try:
                now = datetime.now(UTC)
                claim = await SourceDiscoveryRepository(session).claim_next_candidate(
                    worker_id=self._worker_id,
                    now=now,
                    locked_until=now + self._lease_duration,
                    max_attempts=self._max_candidate_attempts,
                )
                await session.commit()
                return claim
            except BaseException:
                await session.rollback()
                raise

    async def _process_run_with_lease(self, claim: CrawlRunClaim) -> None:
        lease_lost = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._maintain_run_lease(claim, lease_lost),
            name=f"source-discovery-run-lease-{claim.run_id}",
        )
        context: DiscoveryRunContext | None = None

        async def process() -> None:
            nonlocal context
            context = await self._load_run_context(claim)
            if context is None:
                raise RuntimeError("发现运行上下文不存在")
            if claim.run_type in {
                CrawlRunType.PROBE.value,
                CrawlRunType.REPROFILE.value,
            }:
                await self._profile_source(claim, context)
            else:
                await self._discover_source(claim, context)

        processing = asyncio.create_task(
            process(),
            name=f"source-discovery-run-work-{claim.run_id}",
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
                    "Source discovery run cancelled after lease ownership changed: "
                    "run_id={}, worker_id={}, attempt_count={}",
                    claim.run_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return
            await processing
        except asyncio.CancelledError:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._shield_cleanup(self._release_run(claim))
            raise
        except SourceProfileError as error:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            source_status = _source_status(error.source_status)
            if context is not None and context.active_profile_id is not None:
                # The previous active Profile remains usable when a new
                # probe, generation, or replay fails.
                source_status = DataSourceStatus.DEGRADED
            await self._fail_run(
                claim,
                error,
                source_status=source_status,
                retryable=error.retryable,
            )
        except Exception as error:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._fail_run(
                claim,
                error,
                retryable=_is_retryable_source_error(error),
            )
        else:
            await _cancel_tasks(heartbeat, lost_waiter)

    async def _load_run_context(
        self, claim: CrawlRunClaim
    ) -> DiscoveryRunContext | None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            context = await SourceDiscoveryRepository(session).load_run_context(claim)
            await session.rollback()
            return context

    async def _profile_source(
        self,
        claim: CrawlRunClaim,
        context: DiscoveryRunContext,
    ) -> None:
        generated = await self._profiler.generate(context)
        now = datetime.now(UTC)
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                repository = SourceDiscoveryRepository(session)
                profile_id = await repository.save_active_profile(
                    claim,
                    profile_json=generated.profile.model_dump(mode="json"),
                    confidence=generated.confidence,
                    report_json=generated.report,
                    active_endpoint_ids=generated.active_endpoint_ids,
                    now=now,
                    created_by=generated.created_by,
                )
                completed = await repository.complete_run(
                    claim,
                    now=now,
                    stats_json={
                        "profile_id": profile_id,
                        "active_endpoint_ids": list(generated.active_endpoint_ids),
                    },
                )
                if not completed:
                    await session.rollback()
                    return
                outbox = OutboxRepository(session)
                outbox.enqueue(
                    event_type=OutboxEventType.SOURCE_PROFILE_ACTIVATED,
                    aggregate_type="data_source",
                    aggregate_id=claim.source_id,
                    payload={
                        "source_id": claim.source_id,
                        "profile_id": profile_id,
                        "crawl_run_id": claim.run_id,
                    },
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _discover_source(
        self,
        claim: CrawlRunClaim,
        context: DiscoveryRunContext,
    ) -> None:
        if context.profile_json is None or context.active_profile_id is None:
            raise RuntimeError("发现运行没有可回放的 Crawl Profile")
        spec = CrawlProfileSpec.model_validate(context.profile_json)
        profile_by_endpoint = {
            profile.endpoint_id: profile for profile in spec.endpoints
        }
        checkpoint_by_endpoint = {
            checkpoint.endpoint_id: checkpoint for checkpoint in context.checkpoints
        }
        stats: dict[str, Any] = {"endpoints": []}
        succeeded_endpoints = 0
        failed_endpoints = 0
        for endpoint in context.endpoints:
            profile = profile_by_endpoint.get(endpoint.endpoint_id)
            if profile is None:
                stats["endpoints"].append(
                    {
                        "endpoint_id": endpoint.endpoint_id,
                        "status": "profile_missing",
                    }
                )
                continue
            try:
                endpoint_stats = await self._discover_endpoint(
                    claim,
                    context,
                    endpoint,
                    profile,
                    profile_id=context.active_profile_id,
                    checkpoint=checkpoint_by_endpoint.get(endpoint.endpoint_id),
                )
            except Exception as error:
                # 单个入口失败不再拖垮整轮运行：与 Probe 路径的 endpoint_reports
                # 一致，把失败记进该入口的统计里，继续回放其余入口。已持久化的
                # 页面和 checkpoint 保留，下一轮从该入口的 checkpoint 续扫。
                failed_endpoints += 1
                stats["endpoints"].append(
                    _failed_endpoint_report(endpoint.endpoint_id, error)
                )
                logger.warning(
                    "Source discovery endpoint failed: run_id={}, source_id={}, "
                    "endpoint_id={}, error_code={}, retryable={}",
                    claim.run_id,
                    claim.source_id,
                    endpoint.endpoint_id,
                    _error_code(error),
                    _is_retryable_source_error(error),
                )
                continue
            stats["endpoints"].append(endpoint_stats)
            succeeded_endpoints += 1
        # 规则与 SourceProfiler.generate 保持一致：只要有一个入口回放成功，运行就按
        # succeeded 完结并把失败入口以 status=failed 留在 stats_json.endpoints 里
        # （失败入口不会被 _fully_scanned_endpoint_ids 视为已完整扫描，因而不会误判
        # 其岗位下线）；只有没有任何入口成功时才让运行失败、来源降级。
        if succeeded_endpoints == 0:
            if failed_endpoints:
                endpoint_reports = stats["endpoints"]
                raise SourceDiscoveryRunError(
                    "SOURCE_DISCOVERY_ENDPOINTS_FAILED",
                    "所有启用入口均回放失败",
                    retryable=any(
                        report.get("retryable") is True for report in endpoint_reports
                    ),
                    endpoint_reports=endpoint_reports,
                )
            raise RuntimeError("没有任何启用入口可由当前 Crawl Profile 回放")
        now = datetime.now(UTC)
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                repository = SourceDiscoveryRepository(session)
                completed = await repository.complete_run(
                    claim,
                    now=now,
                    stats_json=stats,
                )
                if not completed:
                    await session.rollback()
                    return
                OutboxRepository(session).enqueue(
                    event_type=OutboxEventType.SOURCE_DISCOVERY_COMPLETED,
                    aggregate_type="crawl_run",
                    aggregate_id=claim.run_id,
                    payload={
                        "source_id": claim.source_id,
                        "crawl_run_id": claim.run_id,
                        "run_type": claim.run_type,
                    },
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _discover_endpoint(
        self,
        claim: CrawlRunClaim,
        context: DiscoveryRunContext,
        endpoint: EndpointRecord,
        profile: EndpointProfile,
        *,
        profile_id: str,
        checkpoint: CheckpointRecord | None,
    ) -> dict[str, Any]:
        previous_checkpoint = checkpoint.checkpoint_json if checkpoint else {}
        state = initial_page_state(profile, previous_checkpoint)
        seen_states: set[tuple[str, int, str | None, int]] = set()
        seen_page_identities: set[tuple[str, ...]] = set()
        seen_job_keys: set[str] = set()
        known_page_streak = 0
        previous_boundary = _optional_str(
            previous_checkpoint.get("last_boundary_job_key")
        )
        boundary_observed = previous_boundary is None
        head_job_keys: list[str] = []
        raw_cursor_states = previous_checkpoint.get("cursor_states")
        cursor_states = (
            [str(item) for item in raw_cursor_states if isinstance(item, str)]
            if isinstance(raw_cursor_states, list)
            else []
        )
        pages = 0
        items = 0
        invalid_items = 0
        duplicate_items = 0
        active_status_observations = 0
        total_available: int | None = None
        repeated_page = False
        listing_exhausted = False
        maximum_pages = _maximum_pages(claim.run_type, profile)
        while state is not None and pages < maximum_pages:
            state_key = (state.url, state.page_no, state.cursor_token, state.offset)
            if state_key in seen_states:
                break
            seen_states.add(state_key)
            page = await self._executor.fetch(
                profile,
                state,
                allowed_domains=context.allowed_domains,
            )
            if page.total_items is not None:
                total_available = page.total_items
            page_identity = tuple(
                item.external_job_id or item.detail_url or item.api_resource_url or ""
                for item in page.items
            )
            if page_identity and page_identity in seen_page_identities:
                duplicate_items += len(page_identity)
                repeated_page = True
                break
            if page_identity:
                seen_page_identities.add(page_identity)
            observations: list[ObservedCandidate] = []
            for item in page.items:
                try:
                    identity = build_source_job_identity(
                        source_id=context.source_id,
                        endpoint_id=endpoint.endpoint_id,
                        external_job_id=item.external_job_id,
                        detail_url=item.detail_url,
                        api_resource_url=item.api_resource_url,
                        title=item.title,
                        location=item.location,
                    )
                except ValueError:
                    invalid_items += 1
                    continue
                if identity.source_job_key in seen_job_keys:
                    duplicate_items += 1
                    continue
                seen_job_keys.add(identity.source_job_key)
                observations.append(
                    ObservedCandidate(
                        source_job_key=identity.source_job_key,
                        identity_kind=identity.kind,
                        external_job_id=item.external_job_id,
                        detail_url=item.detail_url,
                        canonical_url=item.canonical_url,
                        api_resource_url=item.api_resource_url,
                        title=item.title,
                        location=item.location,
                        date_posted=item.date_posted,
                        description=item.description,
                        listing_url=item.listing_url,
                        page_no=item.page_no,
                        cursor_token=item.cursor_token,
                        item_index=item.item_index,
                        scope_json=endpoint.scope_json,
                        page_param=profile.pagination.page_param,
                        cursor_param=profile.pagination.cursor_param,
                    )
                )
            if pages == 0:
                head_job_keys = [
                    observation.source_job_key for observation in observations[:50]
                ]
            if profile.pagination.type == "cursor":
                cursor_states.append(state.cursor_token or "")
                cursor_states = cursor_states[-100:]
            next_cursor = (
                page.next_state.cursor_token if page.next_state is not None else None
            )
            persistence = await self._persist_page(
                claim,
                endpoint,
                profile_id=profile_id,
                observations=observations,
                fetched_at=datetime.now(UTC),
                checkpoint_type=_checkpoint_type(profile),
                checkpoint_json={
                    "url": page.fetched_url,
                    "page_no": page.page_no,
                    "cursor_token": page.cursor_token,
                    "etag": page.response_etag,
                    "last_modified": page.response_last_modified,
                    "last_scanned_page": page.page_no,
                    "last_scanned_offset": state.offset,
                    "last_head_job_keys": head_job_keys,
                    "last_boundary_job_key": (
                        head_job_keys[-1] if head_job_keys else previous_boundary
                    ),
                    "cursor_states": cursor_states,
                    "next_cursor_token": next_cursor,
                },
                boundary_job_key=previous_boundary,
                full_scan=claim.run_type == CrawlRunType.FULL.value,
            )
            pages += 1
            items += len(observations)
            active_status_observations += persistence.active_status_count
            boundary_observed = boundary_observed or persistence.boundary_observed
            if observations and persistence.known_count == len(observations):
                known_page_streak += 1
            else:
                known_page_streak = 0
            if not observations:
                listing_exhausted = (
                    not page.items
                    and page.total_items == 0
                    and invalid_items == 0
                )
                break
            if page.next_state is None:
                listing_exhausted = True
                break
            if (
                claim.run_type == CrawlRunType.INCREMENTAL.value
                and pages >= profile.incremental.minimum_pages
                and known_page_streak >= profile.incremental.stop_after_known_pages
                and boundary_observed
            ):
                break
            state = page.next_state
        return {
            "endpoint_id": endpoint.endpoint_id,
            "status": "succeeded",
            "pages": pages,
            "items": items,
            "invalid_items": invalid_items,
            "duplicate_items": duplicate_items,
            "active_status_observations": active_status_observations,
            "repeated_page": repeated_page,
            "listing_exhausted": listing_exhausted,
            "total_available": total_available,
            "page_size": profile.pagination.page_size,
            "pagination_type": profile.pagination.type,
            "boundary_observed": boundary_observed,
            "maximum_pages": maximum_pages,
            "stopped_by_known_streak": (
                claim.run_type == CrawlRunType.INCREMENTAL.value
                and known_page_streak >= profile.incremental.stop_after_known_pages
            ),
        }

    async def _persist_page(
        self,
        claim: CrawlRunClaim,
        endpoint: EndpointRecord,
        *,
        profile_id: str,
        observations: list[ObservedCandidate],
        fetched_at: datetime,
        checkpoint_type: str,
        checkpoint_json: dict[str, Any],
        boundary_job_key: str | None,
        full_scan: bool,
    ) -> PagePersistenceResult:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                result = await SourceDiscoveryRepository(
                    session
                ).persist_discovery_page(
                    claim=claim,
                    endpoint=endpoint,
                    profile_id=profile_id,
                    observations=observations,
                    fetched_at=fetched_at,
                    checkpoint_type=checkpoint_type,
                    checkpoint_json=checkpoint_json,
                    boundary_job_key=boundary_job_key,
                    full_scan=full_scan,
                )
                outbox = OutboxRepository(session)
                for candidate_id in result.new_candidate_ids:
                    outbox.enqueue(
                        event_type=OutboxEventType.JOB_CANDIDATE_DISCOVERED,
                        aggregate_type="job_candidate",
                        aggregate_id=candidate_id,
                        payload={
                            "candidate_id": candidate_id,
                            "source_id": claim.source_id,
                            "crawl_run_id": claim.run_id,
                            "endpoint_id": endpoint.endpoint_id,
                        },
                    )
                await session.commit()
                return result
            except BaseException:
                await session.rollback()
                raise

    async def _process_candidate_with_lease(self, claim: CandidateClaim) -> None:
        lease_lost = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._maintain_candidate_lease(claim, lease_lost),
            name=f"source-candidate-lease-{claim.candidate_id}",
        )
        processing = asyncio.create_task(
            self._process_candidate(claim),
            name=f"source-candidate-work-{claim.candidate_id}",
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
                    "Source candidate work cancelled after lease ownership changed: "
                    "candidate_id={}, worker_id={}, attempt_count={}",
                    claim.candidate_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return
            await processing
        except asyncio.CancelledError:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._shield_cleanup(self._release_candidate(claim))
            raise
        except CandidateProcessingError as error:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._fail_candidate(claim, error, retryable=error.retryable)
        except DiscoveryImportPreparationError as error:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._fail_candidate(claim, error, retryable=False)
        except WebFetchError as error:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._fail_candidate(claim, error, retryable=error.retryable)
        except (InvalidWebUrlError, SSRFBlockedError) as error:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._fail_candidate(claim, error, retryable=False)
        except Exception as error:
            await _cancel_tasks(processing, heartbeat, lost_waiter)
            await self._fail_candidate(claim, error, retryable=True)
        else:
            await _cancel_tasks(heartbeat, lost_waiter)

    async def _process_candidate(self, claim: CandidateClaim) -> None:
        if claim.previous_status == CandidateStatus.QUEUED.value:
            await self._reconcile_candidate_import(claim)
        else:
            await self._queue_candidate_import(claim)

    async def _queue_candidate_import(self, claim: CandidateClaim) -> None:
        if claim.import_task_id is None:
            raise CandidateProcessingError(
                "DISCOVERY_IMPORT_TASK_MISSING",
                "人工已选择的候选岗位没有关联导入任务",
                retryable=False,
            )
        raw_text, source_url, title = await self._candidate_content(claim)
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                raw_posting_id = await ImportService(
                    ImportTaskRepository(session),
                    session,
                    self._cleaner,
                ).stage_discovered_candidate_in_transaction(
                    task_id=claim.import_task_id,
                    candidate_id=claim.candidate_id,
                    command=RawJobPostingCommand(
                        external_id=claim.source_job_key,
                        title=title,
                        company=None,
                        location=claim.location,
                        raw_text=raw_text,
                        url=source_url,
                        published_at=claim.date_posted,
                    ),
                )
                now = datetime.now(UTC)
                await JobStatusRepository(session).record_discovery_observations(
                    workspace_id=claim.workspace_id,
                    observations=(
                        DiscoveryListingObservation(
                            raw_posting_id=raw_posting_id,
                            source_id=claim.source_id,
                            source_job_key=claim.source_job_key,
                            crawl_run_id=claim.crawl_run_id,
                            endpoint_id=claim.endpoint_id,
                            observed_status="active",
                            observed_at=claim.listing_observed_at or now,
                            listing_url=_optional_str(
                                claim.discovery_context_json.get("listing_url")
                            ),
                        ),
                    ),
                    now=now,
                )
                queued = await SourceDiscoveryRepository(
                    session
                ).queue_candidate_import(
                    claim,
                    import_task_id=claim.import_task_id,
                    now=now,
                    check_after=self._import_check_after,
                )
                if not queued:
                    await session.rollback()
                    return
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _candidate_content(
        self, claim: CandidateClaim
    ) -> tuple[str, str | None, str]:
        description = _optional_str(claim.discovery_context_json.get("description"))
        if description is not None and len(description.strip()) >= 100:
            return description, claim.detail_url, claim.title or claim.source_name
        target_url = claim.detail_url or _optional_str(
            claim.discovery_context_json.get("api_resource_url")
        )
        if target_url is None:
            raise CandidateProcessingError(
                "CANDIDATE_DETAIL_MISSING",
                "新岗位候选没有可抓取的详情 URL 或 API 资源 URL",
                retryable=False,
            )
        endpoint_profile = _candidate_endpoint_profile(claim)
        render_javascript = (
            endpoint_profile.detail.fetch_mode == "browser"
            if endpoint_profile is not None
            else True
        )
        content_selector = (
            endpoint_profile.detail.content_selector
            if endpoint_profile is not None
            else None
        )
        response = await self._web_search.crawl_page(
            WebCrawlRequest(
                url=target_url,
                render_javascript=render_javascript,
                wait_for_selector=content_selector,
                wait_for_min_text_chars=(
                    300 if render_javascript and content_selector is None else None
                ),
                check_robots_txt=True,
                allowed_ports=frozenset({80, 443}),
                max_response_bytes=5 * 1024 * 1024,
                total_timeout_seconds=20,
            ),
            allowed_domains=claim.allowed_domains,
        )
        if not 200 <= response.status_code < 300:
            raise WebFetchError(
                f"岗位详情返回 HTTP {response.status_code}",
                code=f"HTTP_{response.status_code}",
                retryable=response.status_code == 429
                or 500 <= response.status_code <= 599,
                status_code=response.status_code,
            )
        body = decode_http_body(response.content, response.content_type)
        raw_text = _extract_detail_text(
            body,
            content_type=response.content_type,
            selector=content_selector,
        )
        if not raw_text:
            raise CandidateProcessingError(
                "CANDIDATE_DETAIL_EMPTY",
                "岗位详情抓取后没有可导入文本",
                retryable=True,
            )
        title = claim.title or _html_title(body) or claim.source_name
        return raw_text, response.final_url, title

    async def _reconcile_candidate_import(self, claim: CandidateClaim) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                repository = SourceDiscoveryRepository(session)
                outcome = await repository.candidate_import_outcome(claim)
                now = datetime.now(UTC)
                if outcome.status == "pending":
                    await repository.defer_queued_candidate(
                        claim,
                        now=now,
                        check_after=self._import_check_after,
                    )
                elif outcome.status == "succeeded" and outcome.job_id is not None:
                    finalized = await repository.finalize_candidate(
                        claim,
                        job_id=outcome.job_id,
                        now=now,
                    )
                    if finalized is not None:
                        binding_id, locator_ids = finalized
                        outbox = OutboxRepository(session)
                        for locator_id in locator_ids:
                            outbox.enqueue(
                                event_type=OutboxEventType.JOB_LOCATOR_CREATED,
                                aggregate_type="job_source_binding",
                                aggregate_id=binding_id,
                                payload={
                                    "job_id": outcome.job_id,
                                    "binding_id": binding_id,
                                    "locator_id": locator_id,
                                    "source_id": claim.source_id,
                                },
                            )
                elif outcome.status == "failed":
                    raise CandidateProcessingError(
                        outcome.error_code or "CANDIDATE_IMPORT_FAILED",
                        outcome.error_message or "现有岗位导入任务失败",
                        retryable=False,
                    )
                else:
                    raise CandidateProcessingError(
                        "CANDIDATE_IMPORT_MISSING",
                        "候选岗位关联的导入任务或落库结果不存在",
                        # Task and candidate are linked in one transaction. If
                        # that durable row is now missing, polling cannot heal
                        # it and must not leave the candidate queued forever.
                        retryable=False,
                    )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _fail_run(
        self,
        claim: CrawlRunClaim,
        error: BaseException,
        *,
        source_status: DataSourceStatus = DataSourceStatus.DEGRADED,
        retryable: bool,
    ) -> None:
        error_code = _error_code(error)
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                failed = await SourceDiscoveryRepository(session).fail_run(
                    claim,
                    now=datetime.now(UTC),
                    error_summary=_safe_error_summary(error),
                    source_status=source_status,
                    retryable=retryable,
                    retry_base=self._retry_base,
                    retry_max=self._retry_max,
                    error_code=error_code,
                    endpoint_reports=_safe_endpoint_reports(error),
                )
                if failed:
                    OutboxRepository(session).enqueue(
                        event_type=OutboxEventType.SOURCE_DEGRADED,
                        aggregate_type="data_source",
                        aggregate_id=claim.source_id,
                        payload={
                            "source_id": claim.source_id,
                            "crawl_run_id": claim.run_id,
                            "error_code": error_code,
                            "error_type": type(error).__name__,
                            "retryable": retryable,
                        },
                    )
                    await session.commit()
                else:
                    await session.rollback()
            except BaseException:
                await session.rollback()
                raise

    async def _fail_candidate(
        self,
        claim: CandidateClaim,
        error: BaseException,
        *,
        retryable: bool,
    ) -> None:
        retry_after = capped_exponential_backoff(
            base_seconds=min(
                self._retry_base.total_seconds(),
                self._retry_max.total_seconds(),
            ),
            maximum_seconds=self._retry_max.total_seconds(),
            retry_count=max(claim.attempt_count - 1, 0),
        )
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                await SourceDiscoveryRepository(session).fail_candidate(
                    claim,
                    now=datetime.now(UTC),
                    error_summary=_safe_error_summary(error),
                    error_code=_error_code(error),
                    retryable=retryable,
                    retry_after=retry_after,
                    max_attempts=self._max_candidate_attempts,
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _maintain_run_lease(
        self,
        claim: CrawlRunClaim,
        lease_lost: asyncio.Event,
    ) -> None:
        while True:
            await asyncio.sleep(self._lease_renew_interval)
            async with self._session_factory() as session:
                set_workspace_scope(session, claim.workspace_id)
                try:
                    now = datetime.now(UTC)
                    renewed = await SourceDiscoveryRepository(session).renew_run_claim(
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
                        "Source discovery run lease renewal failed: run_id={}",
                        claim.run_id,
                    )
                    continue
            if not renewed:
                lease_lost.set()
                logger.warning(
                    "Source discovery run lease ownership lost: run_id={}, "
                    "worker_id={}, attempt_count={}",
                    claim.run_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return

    async def _maintain_candidate_lease(
        self,
        claim: CandidateClaim,
        lease_lost: asyncio.Event,
    ) -> None:
        while True:
            await asyncio.sleep(self._lease_renew_interval)
            async with self._session_factory() as session:
                set_workspace_scope(session, claim.workspace_id)
                try:
                    now = datetime.now(UTC)
                    renewed = await SourceDiscoveryRepository(
                        session
                    ).renew_candidate_claim(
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
                        "Source candidate lease renewal failed: candidate_id={}",
                        claim.candidate_id,
                    )
                    continue
            if not renewed:
                lease_lost.set()
                logger.warning(
                    "Source candidate lease ownership lost: candidate_id={}, "
                    "worker_id={}, attempt_count={}",
                    claim.candidate_id,
                    self._worker_id,
                    claim.attempt_count,
                )
                return

    async def _release_run(self, claim: CrawlRunClaim) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                await SourceDiscoveryRepository(session).release_run_claim(
                    claim,
                    now=datetime.now(UTC),
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _release_candidate(self, claim: CandidateClaim) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                await SourceDiscoveryRepository(session).release_candidate_claim(
                    claim,
                    now=datetime.now(UTC),
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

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


def _error_code(error: BaseException) -> str:
    raw = getattr(error, "code", None)
    value = raw if isinstance(raw, str) and raw.strip() else type(error).__name__
    normalized = re.sub(r"[^A-Z0-9_]+", "_", value.upper()).strip("_")
    return normalized[:100] or "SOURCE_DISCOVERY_FAILED"


def _safe_error_summary(error: BaseException) -> str:
    message = _redact_error_message(str(error))
    return f"{_error_code(error)}: {message or type(error).__name__}"[:4000]


def _redact_error_message(message: str) -> str:
    message = _ERROR_URL_RE.sub(_redact_error_url, message)
    message = _ERROR_SECRET_RE.sub(r"\1=<redacted>", message)
    message = _ERROR_EMAIL_RE.sub("<redacted-email>", message)
    message = _ERROR_PHONE_RE.sub("<redacted-phone>", message)
    message = _ERROR_CONTROL_RE.sub(" ", message)
    return _ERROR_WHITESPACE_RE.sub(" ", message).strip()


def _failed_endpoint_report(endpoint_id: str, error: BaseException) -> dict[str, Any]:
    """按 Probe 路径 endpoint_reports 的形状记录一个入口的回放失败。"""

    return {
        "endpoint_id": endpoint_id,
        "status": "failed",
        "error_code": _error_code(error),
        "message": _redact_error_message(str(error))[:500],
        "retryable": _is_retryable_source_error(error),
    }


def _safe_endpoint_reports(error: BaseException) -> tuple[dict[str, Any], ...]:
    reports = getattr(error, "endpoint_reports", ())
    if not isinstance(reports, (list, tuple)):
        return ()
    return tuple(
        {
            "endpoint_id": str(report.get("endpoint_id") or "")[:200],
            "status": str(report.get("status") or "failed")[:30],
            "error_code": str(report.get("error_code") or "")[:100],
            "message": _redact_error_message(str(report.get("message") or ""))[:500],
            "retryable": bool(report.get("retryable", False)),
        }
        for report in reports[:50]
        if isinstance(report, dict)
    )


def _redact_error_url(match: re.Match[str]) -> str:
    parsed = urlsplit(match.group(0))
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", "", ""))


def _is_retryable_source_error(error: BaseException) -> bool:
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (SourceProfileError, SourceDiscoveryRunError)):
            return current.retryable
        if isinstance(current, WebFetchError):
            return current.retryable
        current = current.__cause__ or current.__context__
    return False


def _checkpoint_type(profile: EndpointProfile) -> str:
    if profile.method == "sitemap":
        return "sitemap"
    if profile.pagination.type == "cursor":
        return "cursor"
    if profile.pagination.type in {"page_number", "offset", "next_link"}:
        return "page"
    return "none"


def _maximum_pages(run_type: str, profile: EndpointProfile) -> int:
    configured = profile.incremental.maximum_pages
    if run_type == CrawlRunType.EXTENDED.value:
        return min(configured, 20)
    return configured


def _candidate_endpoint_profile(claim: CandidateClaim) -> EndpointProfile | None:
    if claim.profile_json is None:
        return None
    spec = CrawlProfileSpec.model_validate(claim.profile_json)
    return next(
        (
            profile
            for profile in spec.endpoints
            if profile.endpoint_id == claim.endpoint_id
        ),
        None,
    )


def _extract_detail_text(
    body: str,
    *,
    content_type: str | None,
    selector: str | None,
) -> str:
    if "json" in (content_type or "").casefold() or body.lstrip().startswith(
        ("{", "[")
    ):
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            return body.strip()
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)
    soup = BeautifulSoup(body, "html.parser")
    if selector:
        selected = soup.select_one(selector)
        if selected is not None:
            soup = BeautifulSoup(str(selected), "html.parser")
    for node in soup.find_all(["script", "style", "noscript", "nav", "footer"]):
        node.decompose()
    return "\n".join(
        line for line in (part.strip() for part in soup.stripped_strings) if line
    )


def _html_title(body: str) -> str | None:
    title = BeautifulSoup(body, "html.parser").title
    if title is None:
        return None
    value = " ".join(title.get_text(" ", strip=True).split())
    return value[:300] or None


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _source_status(value: str) -> DataSourceStatus:
    try:
        return DataSourceStatus(value)
    except ValueError:
        return DataSourceStatus.DEGRADED


__all__ = [
    "CandidateProcessingError",
    "SourceDiscoveryRunError",
    "SourceDiscoveryWorker",
]
