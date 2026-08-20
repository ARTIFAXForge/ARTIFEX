"""Claim and fencing primitives for dynamic knowledge extraction jobs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from sqlalchemy import and_, func, or_, select

from artifex.models.knowledge_store import IngestionJob, IngestionJobStatus


@dataclass(frozen=True, slots=True)
class KnowledgeIngestionClaim:
    job_id: str
    workspace_id: str
    document_id: str
    version_id: str
    attempt_count: int
    worker_id: str


class KnowledgeIngestionRepository:
    def __init__(self, session):
        self._session = session

    async def claim_next(self, *, worker_id: str, lease_seconds: float) -> KnowledgeIngestionClaim | None:
        now = datetime.now(UTC)
        job = await self._session.scalar(
            select(IngestionJob)
            .where(
                IngestionJob.document_id.is_not(None),
                IngestionJob.version_id.is_not(None),
                or_(
                    IngestionJob.next_attempt_at.is_(None),
                    IngestionJob.next_attempt_at <= func.now(),
                ),
                or_(
                    IngestionJob.status == IngestionJobStatus.PENDING.value,
                    and_(
                        IngestionJob.status == IngestionJobStatus.RUNNING.value,
                        IngestionJob.locked_until < func.now(),
                    ),
                ),
            )
            .order_by(IngestionJob.created_at, IngestionJob.job_id)
            .with_for_update(skip_locked=True)
        )
        if job is None:
            return None
        job.status = IngestionJobStatus.RUNNING.value
        job.attempt_count += 1
        job.locked_by = worker_id
        job.locked_until = now + timedelta(seconds=lease_seconds)
        job.started_at = job.started_at or now
        job.error_message = None
        await self._session.flush()
        assert job.document_id is not None and job.version_id is not None
        return KnowledgeIngestionClaim(
            job_id=job.job_id,
            workspace_id=job.workspace_id or "",
            document_id=job.document_id,
            version_id=job.version_id,
            attempt_count=job.attempt_count,
            worker_id=worker_id,
        )

    async def lock_claim(self, job_id: str) -> IngestionJob | None:
        return await self._session.scalar(
            select(IngestionJob).where(IngestionJob.job_id == job_id).with_for_update()
        )

    async def renew_claim(self, claim: KnowledgeIngestionClaim, *, lease_seconds: float) -> bool:
        job = await self.lock_claim(claim.job_id)
        if not _owns_claim(job, claim):
            return False
        job.locked_until = datetime.now(UTC) + timedelta(seconds=lease_seconds)
        await self._session.flush()
        return True

    async def finish_success(self, claim: KnowledgeIngestionClaim, *, quality_score: float) -> bool:
        job = await self.lock_claim(claim.job_id)
        if not _owns_claim(job, claim):
            return False
        assert job is not None
        job.status = IngestionJobStatus.SUCCEEDED.value
        job.finished_at = datetime.now(UTC)
        job.locked_by = None
        job.locked_until = None
        job.metrics = {**job.metrics, "quality_score": quality_score}
        await self._session.flush()
        return True

    async def finish_failure(
        self,
        claim: KnowledgeIngestionClaim,
        error: Exception,
        *,
        retry: bool,
        metrics: dict | None = None,
    ) -> bool:
        job = await self.lock_claim(claim.job_id)
        if not _owns_claim(job, claim):
            return False
        assert job is not None
        job.status = IngestionJobStatus.PENDING.value if retry else IngestionJobStatus.FAILED.value
        job.finished_at = None if retry else datetime.now(UTC)
        job.next_attempt_at = datetime.now(UTC) + timedelta(seconds=min(60, 2 ** min(job.attempt_count, 5)))
        job.locked_by = None
        job.locked_until = None
        if metrics:
            job.metrics = _merge_attempt_metrics(job.metrics, metrics)
        job.error_message = f"动态知识抽取失败：{type(error).__name__}: {error}"
        await self._session.flush()
        return True


def _owns_claim(job: IngestionJob | None, claim: KnowledgeIngestionClaim) -> bool:
    return bool(
        job is not None
        and job.status == IngestionJobStatus.RUNNING.value
        and job.locked_by == claim.worker_id
        and job.attempt_count == claim.attempt_count
    )


def _merge_attempt_metrics(existing: dict, attempt: dict) -> dict:
    merged = {**existing}
    for key in ("llm_calls", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"):
        if key in attempt:
            merged[key] = int(existing.get(key, 0)) + int(attempt[key])
    for key in ("cache_hit",):
        if key in attempt:
            merged[key] = bool(attempt[key])
    return merged


__all__ = ["KnowledgeIngestionClaim", "KnowledgeIngestionRepository", "_owns_claim"]
