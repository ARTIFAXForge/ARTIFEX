from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from html import unescape
import json
from inspect import isawaitable
import os
import re
import socket
from time import perf_counter
from typing import Any, cast
from urllib.parse import urlsplit
from uuid import uuid4

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.async_wait import cancel_and_wait, wait_for_event
from artifex.core.settings import Settings
from artifex.ingestion.job_status import (
    JobStatusClassification,
    JobStatusClassifier,
    JobStatusPostingContext,
    ObservedJobStatus,
    PermanentStatusFetchError,
    RetryableStatusFetchError,
    StatusRefreshPolicy,
    redact_url,
)
from artifex.models.job_comprehensive_quality import JobStatusObservation
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.job_status import (
    JobStatusRepository,
    StatusRefreshClaim,
    observation_confidence,
)
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)
from artifex.websearch import (
    InvalidWebUrlError,
    SSRFBlockedError,
    WebFetchError,
    WebFetchRequest,
    WebFetchResponse,
    WebSearchService,
)


JobStatusRepositoryFactory = Callable[[AsyncSession], JobStatusRepository]
_SAFE_EXCERPT_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]+")
_SCRIPT_STYLE_RE = re.compile(
    r"<(script|style)\b[^>]*>.*?</\1\s*>",
    flags=re.IGNORECASE | re.DOTALL,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SECRET_RE = re.compile(
    r"\b(cookie|authorization|token|secret|password)\b\s*[:=]\s*[^\s;,]+",
    flags=re.IGNORECASE,
)
_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
_WHITESPACE_RE = re.compile(r"\s+")
_MAX_EVIDENCE_EXCERPT_CHARS = 500
_MAX_EVIDENCE_PAYLOAD_BYTES = 8192
_RETRYABLE_HTTP_STATUSES = frozenset({401, 403, 407, 408, 425, 429})
_INHERITABLE_STATUSES = frozenset({"active", "inactive", "closed", "unknown"})
_NON_CACHEABLE_REASON_CODES = frozenset({"LLM_STATUS_UNAVAILABLE"})


class StatusRefreshWorker:
    """Periodically append source-backed job status observations."""

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        web_search: WebSearchService,
        classifier: JobStatusClassifier,
        settings: Settings,
        *,
        repository_factory: JobStatusRepositoryFactory = JobStatusRepository,
        policy: StatusRefreshPolicy | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._web_search = web_search
        self._classifier = classifier
        self._repository_factory = repository_factory
        self._policy = policy or StatusRefreshPolicy()
        self._poll_interval = settings.status_refresh_poll_interval_seconds
        self._lease_duration = timedelta(seconds=settings.status_refresh_lease_seconds)
        self._lease_renew_interval = (
            settings.status_refresh_lease_renew_interval_seconds
        )
        self._fetch_total_timeout = float(
            getattr(settings, "status_fetch_total_timeout_seconds", 15.0)
        )
        self._fetch_max_redirects = int(
            getattr(settings, "status_fetch_max_redirects", 3)
        )
        self._fetch_max_response_bytes = int(
            getattr(settings, "status_fetch_max_response_bytes", 1_000_000)
        )
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:status:{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()

    async def run(self) -> None:
        logger.info("Job status refresh worker started: worker_id={}", self._worker_id)
        try:
            while not self._stop_event.is_set():
                try:
                    processed = await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Job status refresh worker iteration failed")
                    processed = False
                if not processed:
                    await wait_for_event(
                        self._stop_event,
                        timeout=self._poll_interval,
                    )
        finally:
            logger.info("Job status refresh worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def run_once(self) -> bool:
        claim = await self._claim_due()
        if claim is None:
            return False
        started_at = perf_counter()
        lease_lost = asyncio.Event()
        heartbeat = asyncio.create_task(
            self._maintain_lease(claim, lease_lost),
            name=f"artifex-status-refresh-lease-{claim.raw_posting_id}",
        )
        refresh = asyncio.create_task(
            self._refresh_claim(claim, started_at=started_at),
            name=f"artifex-status-refresh-work-{claim.raw_posting_id}",
        )
        lost_waiter = asyncio.create_task(lease_lost.wait())
        try:
            done, _ = await asyncio.wait(
                (refresh, lost_waiter),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if lost_waiter in done and lease_lost.is_set() and not refresh.done():
                await cancel_and_wait(refresh)
                return True
            await refresh
        except asyncio.CancelledError:
            await _cancel_tasks(refresh, heartbeat, lost_waiter)
            await self._shield_cleanup(self._release_claim(claim))
            raise
        except RetryableStatusFetchError as error:
            await self._record_retryable_failure(
                claim,
                error,
                latency_ms=_elapsed_ms(started_at),
            )
        except PermanentStatusFetchError as error:
            await self._suspend_claim(
                claim,
                error,
                latency_ms=_elapsed_ms(started_at),
            )
        finally:
            await _cancel_tasks(refresh, heartbeat, lost_waiter)
        return True

    async def _refresh_claim(
        self,
        claim: StatusRefreshClaim,
        *,
        started_at: float,
    ) -> None:
        fetched = await self._fetch_page(
            WebFetchRequest(
                url=claim.source_url,
                etag=claim.etag,
                last_modified=claim.last_modified,
                allow_cross_origin_redirects=True,
                allowed_ports=frozenset({80, 443}),
                max_redirects=self._fetch_max_redirects,
                max_response_bytes=self._fetch_max_response_bytes,
                total_timeout_seconds=self._fetch_total_timeout,
            )
        )
        classification = self._inherit_unchanged_page(claim, fetched)
        if classification is None:
            classification = await self._classify(
                classifier=self._classifier,
                claim=claim,
                fetched=fetched,
            )
        if (
            classification.machine_reason_code == "SOURCE_NOT_MODIFIED"
            and claim.previous_observation_id is not None
        ):
            classification = replace(
                classification,
                matched_posting_identity=(
                    claim.previous_matched_posting_identity
                    or classification.matched_posting_identity
                ),
                confidence=claim.previous_confidence,
                inherited_from_observation_id=claim.previous_observation_id,
                inherited_machine_reason_code=claim.previous_machine_reason_code,
            )
        await self._persist_success(
            claim,
            fetched,
            classification,
            latency_ms=_elapsed_ms(started_at),
        )

    def _inherit_unchanged_page(
        self,
        claim: StatusRefreshClaim,
        fetched: WebFetchResponse,
    ) -> JobStatusClassification | None:
        if (
            not 200 <= fetched.status_code <= 299
            or claim.pending_status is not None
            or claim.previous_observation_id is None
            or claim.previous_status not in _INHERITABLE_STATUSES
            or claim.previous_body_digest is None
            or fetched.content_digest != claim.previous_body_digest
            or claim.previous_classification_policy_version != self._classifier.version
            or claim.previous_machine_reason_code in _NON_CACHEABLE_REASON_CODES
            or claim.previous_requested_url != redact_url(claim.source_url)
            or claim.previous_final_url != redact_url(fetched.final_url)
        ):
            return None
        return JobStatusClassification(
            observed_status=cast(ObservedJobStatus, claim.previous_status),
            evidence_type="http_state",
            machine_reason_code="PAGE_CONTENT_UNCHANGED",
            matched_marker_ids=("body-digest-unchanged",),
            matched_posting_identity=claim.previous_matched_posting_identity,
            confidence=claim.previous_confidence,
            limitations=("页面正文指纹未变化，继承上一条同策略状态观测",),
            inherited_from_observation_id=claim.previous_observation_id,
            inherited_machine_reason_code=claim.previous_machine_reason_code,
        )

    async def _fetch_page(self, request: WebFetchRequest) -> WebFetchResponse:
        try:
            response = await self._web_search.fetch_page(request)
        except InvalidWebUrlError as error:
            raise PermanentStatusFetchError(
                "URL_INVALID",
                str(error),
            ) from error
        except SSRFBlockedError as error:
            raise PermanentStatusFetchError(
                "SSRF_ADDRESS_BLOCKED",
                str(error),
            ) from error
        except WebFetchError as error:
            error_type = (
                RetryableStatusFetchError
                if error.retryable
                else PermanentStatusFetchError
            )
            raise error_type(
                error.code,
                str(error),
                http_status=error.status_code,
            ) from error
        if (
            response.status_code in _RETRYABLE_HTTP_STATUSES
            or 500 <= response.status_code <= 599
        ):
            raise RetryableStatusFetchError(
                f"HTTP_{response.status_code}",
                f"来源页面返回可重试 HTTP {response.status_code}",
                http_status=response.status_code,
            )
        return response

    @staticmethod
    async def _classify(
        *,
        classifier: JobStatusClassifier,
        claim: StatusRefreshClaim,
        fetched: WebFetchResponse,
    ) -> JobStatusClassification:
        try:
            result = classifier.classify(
                posting=JobStatusPostingContext(
                    workspace_id=claim.workspace_id,
                    raw_posting_id=claim.raw_posting_id,
                    external_id=claim.external_id,
                    title=claim.title,
                    company=claim.company,
                    source_url=claim.source_url,
                    previous_status=claim.previous_status,
                    previous_observed_at=claim.previous_observed_at,
                ),
                response=fetched,
            )
            classification = await result if isawaitable(result) else result
        except (PermanentStatusFetchError, RetryableStatusFetchError):
            raise
        except Exception as error:
            raise RetryableStatusFetchError(
                "STATUS_CLASSIFICATION_FAILED",
                f"状态分类器执行失败：{type(error).__name__}",
            ) from error
        if not isinstance(classification, JobStatusClassification):
            raise RetryableStatusFetchError(
                "STATUS_CLASSIFICATION_INVALID",
                "状态分类器返回了无效结果",
            )
        return classification

    async def _claim_due(self) -> StatusRefreshClaim | None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            try:
                now = datetime.now(UTC)
                claim = await self._repository_factory(session).claim_due(
                    worker_id=self._worker_id,
                    now=now,
                    locked_until=now + self._lease_duration,
                )
                if claim is None:
                    await session.rollback()
                    return None
                await session.commit()
                return claim
            except BaseException:
                await session.rollback()
                raise

    async def _persist_success(
        self,
        claim: StatusRefreshClaim,
        fetched: WebFetchResponse,
        classification: JobStatusClassification,
        latency_ms: float,
    ) -> None:
        persisted_at = datetime.now(UTC)
        (
            effective,
            pending_status,
            pending_count,
            pending_first_seen,
            next_refresh_at,
        ) = self._apply_confirmation_policy(
            claim,
            classification,
            now=fetched.fetched_at,
        )
        body_digest = (
            claim.previous_body_digest
            if fetched.status_code == 304 and claim.previous_body_digest is not None
            else fetched.content_digest
        )
        evidence_payload = _evidence_payload(
            fetched,
            effective,
            self._policy.version,
            body_digest=body_digest,
        )
        evidence_digest = sha256(
            json.dumps(
                evidence_payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        identity = f"{claim.workspace_id}\x1f{claim.refresh_attempt_id}"
        observation = JobStatusObservation(
            workspace_id=claim.workspace_id,
            observation_id=f"jobobs_{sha256(identity.encode()).hexdigest()[:24]}",
            refresh_attempt_id=claim.refresh_attempt_id,
            raw_posting_id=claim.raw_posting_id,
            observed_status=effective.observed_status,
            observed_at=fetched.fetched_at,
            evidence_type=effective.evidence_type,
            evidence_digest=evidence_digest,
            evidence_payload=evidence_payload,
            source_snapshot_ref=None,
            classification_policy_version=self._classifier.version,
            confidence=observation_confidence(effective.confidence),
            observation_origin="realtime",
        )
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                persisted = await self._repository_factory(session).complete_claim(
                    claim,
                    observation=observation,
                    next_refresh_at=next_refresh_at,
                    now=persisted_at,
                    http_status=fetched.status_code,
                    etag=fetched.etag,
                    last_modified=fetched.last_modified,
                    pending_status=pending_status,
                    pending_status_count=pending_count,
                    pending_status_first_seen_at=pending_first_seen,
                )
                if persisted:
                    await session.commit()
                else:
                    await session.rollback()
            except BaseException:
                await session.rollback()
                raise
        logger.info(
            "Job status refresh completed: refresh_attempt_id={}, "
            "raw_posting_id={}, worker_id={}, attempt_count={}, host={}, "
            "classifier_version={}, http_status={}, "
            "observed_status={}, machine_reason_code={}, response_bytes={}, "
            "latency_ms={}, persisted={}",
            claim.refresh_attempt_id,
            claim.raw_posting_id,
            claim.worker_id,
            claim.attempt_count,
            urlsplit(claim.source_url).hostname,
            self._classifier.version,
            fetched.status_code,
            effective.observed_status,
            effective.machine_reason_code,
            len(fetched.content),
            latency_ms,
            persisted,
        )

    def _apply_confirmation_policy(
        self,
        claim: StatusRefreshClaim,
        classification: JobStatusClassification,
        *,
        now: datetime,
    ) -> tuple[
        JobStatusClassification,
        str | None,
        int,
        datetime | None,
        datetime,
    ]:
        if not (
            classification.requires_confirmation
            and classification.observed_status in {"inactive", "closed"}
        ):
            return (
                classification,
                None,
                0,
                None,
                self._policy.next_refresh_at(
                    classification.observed_status,
                    now=now,
                    jitter_key=claim.raw_posting_id,
                ),
            )

        same_pending = claim.pending_status == classification.observed_status
        first_seen = claim.pending_status_first_seen_at if same_pending else now
        count = claim.pending_status_count if same_pending else 0
        if (
            not same_pending
            or first_seen is None
            or now - first_seen >= self._policy.confirmation_interval
        ):
            count += 1
        if count >= self._policy.confirmation_count:
            return (
                replace(classification, requires_confirmation=False),
                None,
                0,
                None,
                self._policy.next_refresh_at(
                    classification.observed_status,
                    now=now,
                    jitter_key=claim.raw_posting_id,
                ),
            )
        pending = replace(
            classification,
            observed_status="unknown",
            machine_reason_code="STATUS_CONFIRMATION_PENDING",
            requires_confirmation=False,
            limitations=tuple(
                dict.fromkeys(
                    (*classification.limitations, "关闭证据尚未达到连续确认门槛")
                )
            ),
        )
        return (
            pending,
            classification.observed_status,
            count,
            first_seen,
            now + self._policy.confirmation_interval,
        )

    async def _record_retryable_failure(
        self,
        claim: StatusRefreshClaim,
        error: RetryableStatusFetchError,
        *,
        latency_ms: float,
    ) -> None:
        now = datetime.now(UTC)
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                repository = self._repository_factory(session)
                result = await repository.record_retryable_failure(
                    claim,
                    now=now,
                    error_code=error.code,
                    http_status=error.http_status,
                    policy=self._policy,
                )
                persisted = result is not None
                if result is not None:
                    await session.commit()
                else:
                    await session.rollback()
            except BaseException:
                await session.rollback()
                raise
        logger.warning(
            "Job status refresh failed: refresh_attempt_id={}, raw_posting_id={}, "
            "worker_id={}, attempt_count={}, host={}, classifier_version={}, "
            "http_status={}, error_code={}, latency_ms={}, "
            "persisted={}",
            claim.refresh_attempt_id,
            claim.raw_posting_id,
            claim.worker_id,
            claim.attempt_count,
            urlsplit(claim.source_url).hostname,
            self._classifier.version,
            error.http_status,
            error.code,
            latency_ms,
            persisted,
        )

    async def _suspend_claim(
        self,
        claim: StatusRefreshClaim,
        error: PermanentStatusFetchError,
        *,
        latency_ms: float,
    ) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                persisted = await self._repository_factory(session).suspend_claim(
                    claim,
                    now=datetime.now(UTC),
                    error_code=error.code,
                    http_status=error.http_status,
                )
                if persisted:
                    await session.commit()
                else:
                    await session.rollback()
            except BaseException:
                await session.rollback()
                raise
        logger.warning(
            "Job status refresh suspended: refresh_attempt_id={}, "
            "raw_posting_id={}, worker_id={}, attempt_count={}, host={}, "
            "classifier_version={}, http_status={}, "
            "error_code={}, latency_ms={}, persisted={}",
            claim.refresh_attempt_id,
            claim.raw_posting_id,
            claim.worker_id,
            claim.attempt_count,
            urlsplit(claim.source_url).hostname,
            self._classifier.version,
            error.http_status,
            error.code,
            latency_ms,
            persisted,
        )

    async def _release_claim(self, claim: StatusRefreshClaim) -> None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            try:
                await self._repository_factory(session).release_claim(
                    claim,
                    now=datetime.now(UTC),
                )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def _maintain_lease(
        self,
        claim: StatusRefreshClaim,
        lease_lost: asyncio.Event,
    ) -> None:
        while True:
            await asyncio.sleep(self._lease_renew_interval)
            async with self._session_factory() as session:
                set_workspace_scope(session, claim.workspace_id)
                try:
                    now = datetime.now(UTC)
                    renewed = await self._repository_factory(session).renew_claim(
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
                        "Job status refresh lease renewal failed: "
                        "refresh_attempt_id={}",
                        claim.refresh_attempt_id,
                    )
                    continue
            if not renewed:
                lease_lost.set()
                logger.warning(
                    "Job status refresh lease ownership lost: "
                    "refresh_attempt_id={}, raw_posting_id={}, worker_id={}, "
                    "attempt_count={}, classifier_version={}",
                    claim.refresh_attempt_id,
                    claim.raw_posting_id,
                    claim.worker_id,
                    claim.attempt_count,
                    self._classifier.version,
                )
                return

    @staticmethod
    async def _shield_cleanup(cleanup: Any) -> None:
        with suppress(TimeoutError):
            await asyncio.shield(asyncio.wait_for(cleanup, timeout=5))


def _evidence_payload(
    fetched: WebFetchResponse,
    classification: JobStatusClassification,
    policy_version: str,
    *,
    body_digest: str,
) -> dict[str, Any]:
    excerpt = _sanitize_evidence_excerpt(classification.evidence_excerpt)
    payload: dict[str, Any] = {
        "requested_url": redact_url(fetched.requested_url),
        "final_url": redact_url(fetched.final_url),
        "http_status": fetched.status_code,
        "body_digest": body_digest,
        "matched_marker_ids": list(classification.matched_marker_ids),
        "matched_posting_identity": classification.matched_posting_identity,
        "evidence_excerpt": excerpt,
        "fetch_outcome": fetched.outcome,
        "machine_reason_code": classification.machine_reason_code,
        "policy_version": policy_version,
        "limitations": list(classification.limitations),
        "inheritance": (
            {
                "observation_id": classification.inherited_from_observation_id,
                "machine_reason_code": (classification.inherited_machine_reason_code),
            }
            if classification.inherited_from_observation_id is not None
            else None
        ),
        "llm": (
            {
                "model_name": classification.llm_model_name,
                "prompt_version": classification.llm_prompt_version,
                "requests": classification.llm_requests,
                "input_tokens": classification.llm_input_tokens,
                "output_tokens": classification.llm_output_tokens,
                "latency_ms": classification.llm_latency_ms,
            }
            if classification.llm_model_name is not None
            else None
        ),
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    if len(encoded) > _MAX_EVIDENCE_PAYLOAD_BYTES:
        payload["evidence_excerpt"] = None
        payload["limitations"] = []
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
    if len(encoded) > _MAX_EVIDENCE_PAYLOAD_BYTES:
        raise PermanentStatusFetchError(
            "EVIDENCE_PAYLOAD_TOO_LARGE",
            "状态证据负载超过大小限制",
        )
    return payload


async def _cancel_tasks(*tasks: asyncio.Task[Any]) -> None:
    for task in tasks:
        if task.done():
            if not task.cancelled():
                task.exception()
            continue
        await cancel_and_wait(task)


def _sanitize_evidence_excerpt(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = _SCRIPT_STYLE_RE.sub(" ", value)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = unescape(cleaned)
    cleaned = _SECRET_RE.sub(r"\1=<redacted>", cleaned)
    cleaned = _EMAIL_RE.sub("<redacted-email>", cleaned)
    cleaned = _PHONE_RE.sub("<redacted-phone>", cleaned)
    cleaned = _SAFE_EXCERPT_RE.sub(" ", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    return cleaned[:_MAX_EVIDENCE_EXCERPT_CHARS] or None


def _elapsed_ms(started_at: float) -> float:
    return round((perf_counter() - started_at) * 1000, 2)


__all__ = ["StatusRefreshWorker"]
