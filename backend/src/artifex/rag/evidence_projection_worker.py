from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
import os
import socket
from typing import Any
from uuid import uuid4

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.async_wait import cancel_and_wait, wait_for_event
from artifex.core.retry import capped_exponential_backoff
from artifex.core.settings import Settings
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.models.outbox import OutboxEventType
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.outbox import OutboxEventClaim, OutboxRepository
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)
from artifex.storage.qdrant.evidence import EvidenceVectorProjectionBuilder
from artifex.rag.catalog_projection import CatalogProjectionBuilder


OutboxRepositoryFactory = Callable[[AsyncSession], OutboxRepository]
_EVIDENCE_PROJECTION_EVENT_TYPES = (
    OutboxEventType.KNOWLEDGE_UPDATED,
    OutboxEventType.KNOWLEDGE_DELETED,
)
_CATALOG_PROJECTION_EVENT_TYPES = (
    OutboxEventType.JOB_RETRIEVAL_UPDATED,
    OutboxEventType.JOB_RETRIEVAL_DELETED,
    OutboxEventType.SKILL_RETRIEVAL_UPDATED,
    OutboxEventType.SKILL_RETRIEVAL_DELETED,
)


class NonRetryableEvidenceProjectionError(ValueError):
    pass


class EvidenceProjectionFailed(RuntimeError):
    pass


class EvidenceProjectionWorker:
    """Incrementally reconcile committed knowledge evidence into Qdrant."""

    def __init__(
        self,
        postgres_session_factory: AsyncSessionFactory,
        projector: EvidenceVectorProjectionBuilder,
        settings: Settings,
        *,
        catalog_projector: CatalogProjectionBuilder | None = None,
        outbox_repository_factory: OutboxRepositoryFactory = OutboxRepository,
        worker_id: str | None = None,
    ) -> None:
        self._postgres_session_factory = postgres_session_factory
        self._projector = projector
        self._catalog_projector = catalog_projector
        self._event_types = (
            (*_EVIDENCE_PROJECTION_EVENT_TYPES, *_CATALOG_PROJECTION_EVENT_TYPES)
            if catalog_projector is not None
            else _EVIDENCE_PROJECTION_EVENT_TYPES
        )
        self._poll_interval = settings.evidence_projection_poll_interval_seconds
        self._lease_duration = timedelta(
            seconds=settings.evidence_projection_lease_seconds
        )
        self._lease_renew_interval = (
            settings.evidence_projection_lease_renew_interval_seconds
        )
        self._max_retries = settings.evidence_projection_max_retries
        self._retry_base = settings.evidence_projection_retry_base_seconds
        self._retry_max = settings.evidence_projection_retry_max_seconds
        self._outbox_repository_factory = outbox_repository_factory
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:evidence:{uuid4().hex[:8]}"
        )
        self._stop_event = asyncio.Event()

    async def run(self) -> None:
        logger.info("Evidence projection worker started: worker_id={}", self._worker_id)
        try:
            while not self._stop_event.is_set():
                try:
                    processed = await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Evidence projection worker iteration failed")
                    processed = False
                if not processed:
                    await wait_for_event(self._stop_event, timeout=self._poll_interval)
        finally:
            logger.info("Evidence projection worker stopped")

    def stop(self) -> None:
        self._stop_event.set()

    async def run_once(self) -> bool:
        claim = await self._claim_next_event()
        if claim is None:
            return False
        heartbeat = asyncio.create_task(
            self._maintain_event_lease(claim),
            name=f"artifex-evidence-projection-lease-{claim.event_id}",
        )
        try:
            await self._process_event(claim)
        except asyncio.CancelledError:
            await cancel_and_wait(heartbeat)
            await self._shield_cleanup(self._release_claim(claim))
            raise
        except Exception as error:
            await cancel_and_wait(heartbeat)
            finalized = await self._record_failure(claim, error)
            if finalized is None:
                logger.warning(
                    "Evidence projection failure ignored after lease ownership changed: "
                    "event_id={}, attempt_count={}",
                    claim.event_id,
                    claim.attempt_count,
                )
            else:
                logger.warning(
                    "Evidence projection failed: event_id={}, retry_count={}, "
                    "status={}, error_type={}",
                    claim.event_id,
                    finalized[0],
                    finalized[1],
                    type(error).__name__,
                )
        else:
            await cancel_and_wait(heartbeat)
            await self._mark_processed(claim)
        return True

    async def _claim_next_event(self) -> OutboxEventClaim | None:
        async with self._postgres_session_factory() as session:
            set_workspace_scope_bypass(session)
            repository = self._outbox_repository_factory(session)
            try:
                claim = await repository.claim_next_event_with_lease(
                    event_types=self._event_types,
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
        workspace_id = event.workspace_id or DEFAULT_WORKSPACE_ID
        if event.event_type in {
            OutboxEventType.JOB_RETRIEVAL_UPDATED.value,
            OutboxEventType.JOB_RETRIEVAL_DELETED.value,
        }:
            await self._process_job_catalog_event(event, workspace_id=workspace_id)
            return
        if event.event_type in {
            OutboxEventType.SKILL_RETRIEVAL_UPDATED.value,
            OutboxEventType.SKILL_RETRIEVAL_DELETED.value,
        }:
            await self._process_skill_catalog_event(event, workspace_id=workspace_id)
            return
        document_id = _required_string(event.payload, "document_id")
        if (
            event.aggregate_type != "knowledge_document"
            or event.aggregate_id != document_id
        ):
            raise NonRetryableEvidenceProjectionError(
                "knowledge event aggregate does not match its document_id"
            )

        if event.event_type == OutboxEventType.KNOWLEDGE_UPDATED.value:
            _required_string(event.payload, "version_id")
            report = await self._projector.project_document(
                workspace_id=workspace_id,
                document_id=document_id,
            )
            if report.failed:
                detail = "; ".join(report.errors) or "unknown projection failure"
                raise EvidenceProjectionFailed(detail)
            return

        if event.event_type == OutboxEventType.KNOWLEDGE_DELETED.value:
            await self._projector.delete_evidence(
                evidence_ids=_required_string_list(event.payload, "evidence_ids")
            )
            return

        raise NonRetryableEvidenceProjectionError(
            f"unsupported evidence projection event: {event.event_type}"
        )

    async def _process_job_catalog_event(
        self,
        event: OutboxEventClaim,
        *,
        workspace_id: str,
    ) -> None:
        projector = self._catalog_projector
        if projector is None:
            raise NonRetryableEvidenceProjectionError(
                "catalog projector is not configured"
            )
        job_id = _required_string(event.payload, "job_id")
        if event.aggregate_type != "job" or event.aggregate_id != job_id:
            raise NonRetryableEvidenceProjectionError(
                "job retrieval event aggregate does not match its job_id"
            )
        expected_version_id = _required_string(event.payload, "job_version_id")
        await projector.project_job(
            workspace_id=workspace_id,
            job_id=job_id,
            expected_version_id=(
                expected_version_id
                if event.event_type == OutboxEventType.JOB_RETRIEVAL_UPDATED.value
                else None
            ),
        )

    async def _process_skill_catalog_event(
        self,
        event: OutboxEventClaim,
        *,
        workspace_id: str,
    ) -> None:
        projector = self._catalog_projector
        if projector is None:
            raise NonRetryableEvidenceProjectionError(
                "catalog projector is not configured"
            )
        skill_ids = tuple(_required_string_list(event.payload, "skill_ids"))
        if event.aggregate_type != "skill" or event.aggregate_id not in skill_ids:
            raise NonRetryableEvidenceProjectionError(
                "skill retrieval event aggregate is not present in skill_ids"
            )
        await projector.project_skills(
            workspace_id=workspace_id,
            skill_ids=skill_ids,
        )

    async def _mark_processed(self, claim: OutboxEventClaim) -> bool:
        async with self._postgres_session_factory() as session:
            set_workspace_scope(session, claim.workspace_id or DEFAULT_WORKSPACE_ID)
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
    ) -> tuple[int, str] | None:
        async with self._postgres_session_factory() as session:
            set_workspace_scope(session, claim.workspace_id or DEFAULT_WORKSPACE_ID)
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
                    return None
                max_retries = (
                    1
                    if isinstance(error, NonRetryableEvidenceProjectionError)
                    else self._max_retries
                )
                repository.mark_retry_or_failed(
                    event,
                    error=error,
                    max_retries=max_retries,
                    retry_delay=capped_exponential_backoff(
                        base_seconds=self._retry_base,
                        maximum_seconds=self._retry_max,
                        retry_count=event.retry_count,
                    ),
                )
                result = (event.retry_count, event.status)
                await session.commit()
                return result
            except BaseException:
                await session.rollback()
                raise

    async def _release_claim(self, claim: OutboxEventClaim) -> None:
        async with self._postgres_session_factory() as session:
            set_workspace_scope(session, claim.workspace_id or DEFAULT_WORKSPACE_ID)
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

    async def _maintain_event_lease(self, claim: OutboxEventClaim) -> None:
        while True:
            await asyncio.sleep(self._lease_renew_interval)
            try:
                async with self._postgres_session_factory() as session:
                    set_workspace_scope(
                        session,
                        claim.workspace_id or DEFAULT_WORKSPACE_ID,
                    )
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
            except Exception as error:
                logger.error(
                    "Evidence projection lease renewal failed: event_id={}, "
                    "attempt_count={}, error_type={}",
                    claim.event_id,
                    claim.attempt_count,
                    type(error).__name__,
                )
                continue
            if not renewed:
                logger.warning(
                    "Evidence projection lease ownership lost: event_id={}, "
                    "attempt_count={}",
                    claim.event_id,
                    claim.attempt_count,
                )
                return

    @staticmethod
    async def _shield_cleanup(cleanup: Any) -> None:
        with suppress(TimeoutError):
            await asyncio.shield(asyncio.wait_for(cleanup, timeout=5))


def _required_string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise NonRetryableEvidenceProjectionError(
            f"knowledge event payload requires non-empty {key}"
        )
    return value


def _required_string_list(payload: dict[str, Any], key: str) -> list[str]:
    value = payload.get(key)
    if (
        not isinstance(value, list)
        or not value
        or any(not isinstance(item, str) or not item.strip() for item in value)
    ):
        raise NonRetryableEvidenceProjectionError(
            f"knowledge event payload requires non-empty string list {key}"
        )
    return list(dict.fromkeys(value))


__all__ = [
    "EvidenceProjectionFailed",
    "EvidenceProjectionWorker",
    "NonRetryableEvidenceProjectionError",
]
