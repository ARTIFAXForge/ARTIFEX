"""Durable state machine for leaf-role WebSearch supplementation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Any, Iterable
from urllib.parse import urlsplit

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.data_source import (
    DataSource,
    DataSourceStatus,
    SourceType,
    TrustLevel,
)
from artifex.models.evolution import (
    CapabilityRetrievalStatus,
    CapabilitySupplementStatus,
    RoleCapabilitySupplementRun,
    RoleCapabilityWebRetrieval,
)
from artifex.models.extraction import ExtractionRun, ExtractionStatus
from artifex.models.import_task import (
    CleanedJobPosting,
    ImportItemStatus,
    ImportTask,
    ImportTaskItem,
    TaskStatus,
)
from artifex.models.job import Job, JobVersion, JobVersionSource
from artifex.websearch import SearchResponse


@dataclass(frozen=True, slots=True)
class SupplementClaim:
    supplement_run_id: str
    workspace_id: str
    source_evolution_id: str
    job_id: str
    job_name: str
    role_field: str
    role_level: str
    baseline_start: datetime
    baseline_end: datetime
    current_start: datetime
    current_end: datetime
    min_confidence: float
    worker_id: str
    attempt_count: int
    previous_status: str
    failure_count: int = 0


@dataclass(frozen=True, slots=True)
class ImportOutcome:
    status: str
    raw_posting_id: str | None = None
    extraction_id: str | None = None
    job_version_id: str | None = None
    matched_job_id: str | None = None
    normalized_name: str | None = None
    role_field: str | None = None
    role_level: str | None = None
    role_confidence: float | None = None
    duplicate_content: bool = False
    error_code: str | None = None
    error_message: str | None = None


def _stable_id(prefix: str, *parts: str) -> str:
    value = "\x1f".join(parts).encode("utf-8")
    return f"{prefix}_{sha256(value).hexdigest()[:32]}"


class RoleCapabilitySupplementRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def claim_next(
        self,
        *,
        worker_id: str,
        now: datetime,
        locked_until: datetime,
    ) -> SupplementClaim | None:
        run = await self._session.scalar(
            select(RoleCapabilitySupplementRun)
            .where(
                or_(
                    and_(
                        RoleCapabilitySupplementRun.status.in_(
                            (
                                CapabilitySupplementStatus.PENDING.value,
                                CapabilitySupplementStatus.WAITING_IMPORTS.value,
                            )
                        ),
                        or_(
                            RoleCapabilitySupplementRun.next_check_at.is_(None),
                            RoleCapabilitySupplementRun.next_check_at <= now,
                        ),
                    ),
                    and_(
                        RoleCapabilitySupplementRun.status
                        == CapabilitySupplementStatus.RUNNING.value,
                        or_(
                            RoleCapabilitySupplementRun.locked_until.is_(None),
                            RoleCapabilitySupplementRun.locked_until <= now,
                        ),
                    ),
                )
            )
            .order_by(
                RoleCapabilitySupplementRun.next_check_at.asc().nullsfirst(),
                RoleCapabilitySupplementRun.created_at.asc(),
                RoleCapabilitySupplementRun.supplement_run_id.asc(),
            )
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if run is None:
            return None
        previous_status = run.status
        run.status = CapabilitySupplementStatus.RUNNING.value
        run.locked_by = worker_id
        run.locked_until = locked_until
        run.attempt_count = int(run.attempt_count or 0) + 1
        run.started_at = run.started_at or now
        run.finished_at = None
        run.error_code = None
        run.error_message = None
        run.updated_at = now
        return SupplementClaim(
            supplement_run_id=run.supplement_run_id,
            workspace_id=run.workspace_id,
            source_evolution_id=run.source_evolution_id,
            job_id=run.job_id,
            job_name=run.job_name,
            role_field=run.role_field,
            role_level=run.role_level,
            baseline_start=_at_start(run.baseline_start),
            baseline_end=_at_end(run.baseline_end),
            current_start=_at_start(run.current_start),
            current_end=_at_end(run.current_end),
            min_confidence=float(run.min_confidence),
            worker_id=worker_id,
            attempt_count=run.attempt_count,
            previous_status=previous_status,
            failure_count=run.failure_count,
        )

    async def renew_claim(
        self,
        claim: SupplementClaim,
        *,
        now: datetime,
        locked_until: datetime,
    ) -> bool:
        run = await self._lock_claim(claim, now=now)
        if run is None:
            return False
        run.locked_until = locked_until
        run.updated_at = now
        return True

    async def release_claim(self, claim: SupplementClaim, *, now: datetime) -> bool:
        run = await self._lock_claim(claim, now=now, allow_expired=True)
        if run is None:
            return False
        run.status = CapabilitySupplementStatus.PENDING.value
        run.next_check_at = now
        _clear_lease(run)
        run.updated_at = now
        return True

    async def record_search(
        self,
        claim: SupplementClaim,
        *,
        target_window: str,
        query: str,
        response: SearchResponse | None,
        now: datetime,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> int:
        run = await self._required_claim(claim, now=now)
        results = response.results if response is not None else ()
        provider = response.provider if response is not None else "unavailable"
        log_entry = {
            "target_window": target_window,
            "query": query,
            "provider": provider,
            "result_count": len(results),
            "truncated": bool(response.truncated) if response is not None else False,
            "notice": response.notice if response is not None else None,
            "provider_metadata": (response.metadata if response is not None else {}),
            "error_code": error_code,
            "error_message": error_message,
            "attempt_count": claim.attempt_count,
            "searched_at": now.isoformat(),
        }
        run.search_log = [*run.search_log, log_entry]
        run.updated_at = now
        for hit in results:
            domain = (urlsplit(hit.url).hostname or "").casefold().rstrip(".")
            await self._session.execute(
                postgres_insert(RoleCapabilityWebRetrieval)
                .values(
                    retrieval_id=_stable_id(
                        "capret",
                        claim.supplement_run_id,
                        target_window,
                        query,
                        hit.url,
                    ),
                    workspace_id=claim.workspace_id,
                    supplement_run_id=claim.supplement_run_id,
                    target_window=target_window,
                    query=query,
                    provider=provider,
                    search_rank=hit.rank,
                    result_title=hit.title,
                    result_snippet=hit.snippet,
                    result_source=hit.source,
                    requested_url=hit.url,
                    source_domain=domain,
                    status=CapabilityRetrievalStatus.DISCOVERED.value,
                    decision_reason_codes=[],
                    searched_at=now,
                )
                .on_conflict_do_nothing(
                    constraint="uq_role_capability_web_retrievals_run_query_url"
                )
            )
        return len(results)

    async def list_retrievals(
        self,
        claim: SupplementClaim,
        *,
        statuses: Iterable[str],
    ) -> list[RoleCapabilityWebRetrieval]:
        values = tuple(sorted(set(statuses)))
        if not values:
            return []
        return list(
            (
                await self._session.scalars(
                    select(RoleCapabilityWebRetrieval)
                    .where(
                        RoleCapabilityWebRetrieval.supplement_run_id
                        == claim.supplement_run_id,
                        RoleCapabilityWebRetrieval.status.in_(values),
                    )
                    .order_by(
                        RoleCapabilityWebRetrieval.target_window.asc(),
                        RoleCapabilityWebRetrieval.query.asc(),
                        RoleCapabilityWebRetrieval.search_rank.asc(),
                    )
                )
            ).all()
        )

    async def count_retrievals(
        self,
        claim: SupplementClaim,
        *,
        statuses: Iterable[str],
    ) -> int:
        values = tuple(sorted(set(statuses)))
        if not values:
            return 0
        count = await self._session.scalar(
            select(func.count())
            .select_from(RoleCapabilityWebRetrieval)
            .where(
                RoleCapabilityWebRetrieval.supplement_run_id == claim.supplement_run_id,
                RoleCapabilityWebRetrieval.status.in_(values),
            )
        )
        return int(count or 0)

    async def update_retrieval(
        self,
        claim: SupplementClaim,
        *,
        retrieval_id: str,
        now: datetime,
        values: dict[str, Any],
    ) -> bool:
        await self._required_claim(claim, now=now)
        retrieval = await self._session.scalar(
            select(RoleCapabilityWebRetrieval)
            .where(
                RoleCapabilityWebRetrieval.retrieval_id == retrieval_id,
                RoleCapabilityWebRetrieval.supplement_run_id == claim.supplement_run_id,
            )
            .with_for_update()
        )
        if retrieval is None:
            return False
        for key, value in values.items():
            if not hasattr(retrieval, key):
                raise ValueError(f"unknown retrieval field: {key}")
            setattr(retrieval, key, value)
        retrieval.updated_at = now
        return True

    async def ensure_web_source(
        self,
        *,
        workspace_id: str,
        domain: str,
        scheme: str,
    ) -> DataSource:
        name = f"WebSearch:{domain}"[:200]
        source = await self._session.scalar(
            select(DataSource).where(
                DataSource.name == name,
                DataSource.source_type == SourceType.COMPANY_SITE.value,
            )
        )
        if source is not None:
            return source
        await self._session.execute(
            postgres_insert(DataSource)
            .values(
                source_id=_stable_id("source", workspace_id, "websearch", domain),
                workspace_id=workspace_id,
                name=name,
                source_type=SourceType.COMPANY_SITE.value,
                base_url=f"{scheme}://{domain}",
                allowed_domains=[domain],
                crawl_enabled=False,
                trust_level=TrustLevel.LOW.value,
                description="岗位能力叶子岗补齐：WebSearch 发现、受限抓取并保留逐条审计",
                status=DataSourceStatus.ACTIVE.value,
            )
            .on_conflict_do_nothing(constraint="uq_data_sources_name_type")
        )
        source = await self._session.scalar(
            select(DataSource).where(
                DataSource.name == name,
                DataSource.source_type == SourceType.COMPANY_SITE.value,
            )
        )
        if source is None:
            raise RuntimeError("WebSearch 数据源创建失败")
        return source

    async def mark_waiting(
        self,
        claim: SupplementClaim,
        *,
        now: datetime,
        check_after: timedelta,
    ) -> bool:
        run = await self._lock_claim(claim, now=now, allow_expired=True)
        if run is None:
            return False
        run.status = CapabilitySupplementStatus.WAITING_IMPORTS.value
        run.next_check_at = now + check_after
        run.updated_at = now
        _clear_lease(run)
        return True

    async def defer_waiting(
        self,
        claim: SupplementClaim,
        *,
        now: datetime,
        check_after: timedelta,
    ) -> bool:
        return await self.mark_waiting(claim, now=now, check_after=check_after)

    async def import_outcome(
        self,
        retrieval: RoleCapabilityWebRetrieval,
    ) -> ImportOutcome:
        if retrieval.import_task_id is None:
            return ImportOutcome(status="missing")
        row = (
            await self._session.execute(
                select(
                    ImportTask.status.label("task_status"),
                    ImportTaskItem.status.label("item_status"),
                    ImportTaskItem.error_code,
                    ImportTaskItem.error_message,
                    ImportTaskItem.raw_posting_id,
                )
                .join(ImportTaskItem, ImportTaskItem.task_id == ImportTask.task_id)
                .where(ImportTask.task_id == retrieval.import_task_id)
                .limit(1)
            )
        ).one_or_none()
        if row is None:
            return ImportOutcome(status="missing")
        if row.item_status == ImportItemStatus.SUCCEEDED.value and row.raw_posting_id:
            result = (
                await self._session.execute(
                    select(
                        JobVersionSource.job_version_id,
                        JobVersion.job_id,
                        JobVersion.confidence,
                        Job.normalized_name,
                        Job.field,
                        Job.level,
                        ExtractionRun.extraction_id,
                        CleanedJobPosting.canonical_raw_posting_id,
                    )
                    .join(
                        JobVersion,
                        JobVersion.job_version_id == JobVersionSource.job_version_id,
                    )
                    .join(Job, Job.job_id == JobVersion.job_id)
                    .join(
                        ExtractionRun,
                        and_(
                            ExtractionRun.job_version_id == JobVersion.job_version_id,
                            ExtractionRun.status == ExtractionStatus.SUCCEEDED.value,
                        ),
                    )
                    .join(
                        CleanedJobPosting,
                        CleanedJobPosting.raw_posting_id == row.raw_posting_id,
                    )
                    .where(JobVersionSource.raw_posting_id == row.raw_posting_id)
                    .order_by(
                        JobVersion.version.desc(),
                        ExtractionRun.created_at.asc(),
                    )
                    .limit(1)
                )
            ).one_or_none()
            if result is None:
                return ImportOutcome(
                    status="failed",
                    raw_posting_id=row.raw_posting_id,
                    error_code="SUPPLEMENT_IMPORT_RESULT_MISSING",
                    error_message="导入成功但无法追溯 JobVersionSource/ExtractionRun",
                )
            return ImportOutcome(
                status="succeeded",
                raw_posting_id=row.raw_posting_id,
                extraction_id=result.extraction_id,
                job_version_id=result.job_version_id,
                matched_job_id=result.job_id,
                normalized_name=result.normalized_name,
                role_field=result.field,
                role_level=result.level,
                role_confidence=float(result.confidence),
                duplicate_content=result.canonical_raw_posting_id is not None,
            )
        if row.item_status in {
            ImportItemStatus.FAILED.value,
            ImportItemStatus.REJECTED.value,
        } or row.task_status in {
            TaskStatus.FAILED.value,
            TaskStatus.CANCELLED.value,
        }:
            return ImportOutcome(
                status="failed",
                raw_posting_id=row.raw_posting_id,
                error_code=row.error_code,
                error_message=row.error_message,
            )
        return ImportOutcome(status="pending", raw_posting_id=row.raw_posting_id)

    async def complete(
        self,
        claim: SupplementClaim,
        *,
        now: datetime,
        result_evolution_id: str,
        result_ready: bool,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> bool:
        run = await self._lock_claim(claim, now=now, allow_expired=True)
        if run is None:
            return False
        run.status = CapabilitySupplementStatus.SUCCEEDED.value
        run.result_evolution_id = result_evolution_id
        run.result_ready = result_ready
        run.error_code = error_code
        run.error_message = error_message
        run.next_check_at = None
        run.finished_at = now
        run.updated_at = now
        _clear_lease(run)
        return True

    async def fail(
        self,
        claim: SupplementClaim,
        *,
        now: datetime,
        error_code: str,
        error_message: str,
        retry_after: timedelta,
        max_attempts: int,
    ) -> bool:
        run = await self._lock_claim(claim, now=now, allow_expired=True)
        if run is None:
            return False
        run.failure_count = int(run.failure_count or 0) + 1
        retry = run.failure_count < max_attempts
        run.status = (
            CapabilitySupplementStatus.PENDING.value
            if retry
            else CapabilitySupplementStatus.FAILED.value
        )
        run.next_check_at = now + retry_after if retry else None
        run.error_code = error_code
        run.error_message = error_message[:4000]
        run.finished_at = None if retry else now
        run.updated_at = now
        _clear_lease(run)
        return True

    async def _required_claim(
        self,
        claim: SupplementClaim,
        *,
        now: datetime,
    ) -> RoleCapabilitySupplementRun:
        run = await self._lock_claim(claim, now=now)
        if run is None:
            raise RuntimeError("岗位能力补齐任务 lease 已丢失")
        return run

    async def _lock_claim(
        self,
        claim: SupplementClaim,
        *,
        now: datetime,
        allow_expired: bool = False,
    ) -> RoleCapabilitySupplementRun | None:
        filters = [
            RoleCapabilitySupplementRun.supplement_run_id == claim.supplement_run_id,
            RoleCapabilitySupplementRun.status
            == CapabilitySupplementStatus.RUNNING.value,
            RoleCapabilitySupplementRun.locked_by == claim.worker_id,
            RoleCapabilitySupplementRun.attempt_count == claim.attempt_count,
        ]
        if not allow_expired:
            filters.append(RoleCapabilitySupplementRun.locked_until > now)
        return await self._session.scalar(
            select(RoleCapabilitySupplementRun).where(*filters).with_for_update()
        )


def _clear_lease(run: RoleCapabilitySupplementRun) -> None:
    run.locked_by = None
    run.locked_until = None


def _at_start(value) -> datetime:
    from datetime import UTC, time

    return datetime.combine(value, time.min, tzinfo=UTC)


def _at_end(value) -> datetime:
    from datetime import UTC, time

    return datetime.combine(value, time.max, tzinfo=UTC)


__all__ = [
    "ImportOutcome",
    "RoleCapabilitySupplementRepository",
    "SupplementClaim",
]
