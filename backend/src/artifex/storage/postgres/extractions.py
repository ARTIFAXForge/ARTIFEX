from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import (
    DateTime,
    Integer,
    String,
    case,
    column,
    func,
    literal,
    or_,
    select,
    tuple_,
    update,
    values,
)
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.extraction import (
    Evidence,
    ExtractionRevision,
    ExtractionRevisionIdempotency,
    ExtractionRun,
    ExtractionStatus,
)
from artifex.models.data_source import DataSource
from artifex.models.graph_projection import (
    GraphProjectionState,
    GraphProjectionStatus,
)
from artifex.models.job import Job, JobVersion
from artifex.models.raw_job_posting import RawJobPosting
from artifex.storage.postgres.sql_dialect import acquire_transaction_locks, is_mysql


@dataclass(frozen=True, slots=True)
class ExtractionRunRecord:
    extraction_id: str
    job_id: str | None
    job_number: str | None
    job_name: str
    source_name: str
    status: str
    model_name: str
    prompt_version: str
    schema_version: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int | None
    error_message: str | None
    created_at: datetime
    finished_at: datetime | None


class ExtractionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_fingerprint(self, extraction_fingerprint: str) -> None:
        lock_name = f"artifex:extraction-fingerprint:{extraction_fingerprint}"
        if is_mysql(self._session):
            await acquire_transaction_locks(self._session, [lock_name])
            return
        await self._session.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(lock_name, 0)))
        )

    async def find_succeeded_by_fingerprint(
        self,
        extraction_fingerprint: str,
    ) -> ExtractionRun | None:
        return await self._session.scalar(
            select(ExtractionRun)
            .where(
                ExtractionRun.extraction_fingerprint == extraction_fingerprint,
                ExtractionRun.status == ExtractionStatus.SUCCEEDED.value,
            )
            .order_by(ExtractionRun.created_at.asc())
            .limit(1)
        )

    async def list_runs(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None,
        keyword: str | None,
    ) -> tuple[list[ExtractionRunRecord], int]:
        """List extraction attempts with human-readable source and job context."""
        filters = []
        filters.append(ExtractionRun.deleted_at.is_(None))
        if status is not None:
            filters.append(ExtractionRun.status == status)
        if keyword is not None:
            pattern = f"%{keyword}%"
            filters.append(
                or_(
                    Job.job_number.ilike(pattern),
                    JobVersion.job_name.ilike(pattern),
                    RawJobPosting.title.ilike(pattern),
                    DataSource.name.ilike(pattern),
                )
            )

        def joined(statement):
            return (
                statement.join(
                    RawJobPosting,
                    RawJobPosting.raw_posting_id == ExtractionRun.raw_posting_id,
                )
                .join(DataSource, DataSource.source_id == RawJobPosting.source_id)
                .outerjoin(
                    JobVersion,
                    JobVersion.job_version_id == ExtractionRun.job_version_id,
                )
                .outerjoin(Job, Job.job_id == JobVersion.job_id)
            )

        total = await self._session.scalar(
            joined(select(func.count()).select_from(ExtractionRun)).where(*filters)
        )
        rows = (
            await self._session.execute(
                joined(
                    select(
                        ExtractionRun.extraction_id,
                        Job.job_id,
                        Job.job_number,
                        func.coalesce(
                            JobVersion.job_name,
                            RawJobPosting.title,
                            literal("未命名岗位"),
                        ).label("job_name"),
                        DataSource.name.label("source_name"),
                        ExtractionRun.status,
                        ExtractionRun.model_name,
                        ExtractionRun.prompt_version,
                        ExtractionRun.schema_version,
                        ExtractionRun.input_tokens,
                        ExtractionRun.output_tokens,
                        ExtractionRun.latency_ms,
                        ExtractionRun.error_message,
                        ExtractionRun.created_at,
                        ExtractionRun.finished_at,
                    )
                )
                .where(*filters)
                .order_by(
                    ExtractionRun.created_at.desc(),
                    ExtractionRun.extraction_id.desc(),
                )
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return (
            [
                ExtractionRunRecord(
                    extraction_id=row.extraction_id,
                    job_id=row.job_id,
                    job_number=row.job_number,
                    job_name=row.job_name,
                    source_name=row.source_name,
                    status=row.status,
                    model_name=row.model_name,
                    prompt_version=row.prompt_version,
                    schema_version=row.schema_version,
                    input_tokens=row.input_tokens,
                    output_tokens=row.output_tokens,
                    latency_ms=row.latency_ms,
                    error_message=row.error_message,
                    created_at=row.created_at,
                    finished_at=row.finished_at,
                )
                for row in rows
            ],
            int(total or 0),
        )

    async def soft_delete_runs(self, *, deleted_at: datetime) -> int:
        result = await self._session.execute(
            update(ExtractionRun)
            .where(ExtractionRun.deleted_at.is_(None))
            .values(deleted_at=deleted_at)
        )
        return int(result.rowcount or 0)

    async def get_current_revision(self, job_id: str) -> ExtractionRevision | None:
        return await self._session.scalar(
            select(ExtractionRevision)
            .join(
                Job,
                Job.current_extraction_revision_id == ExtractionRevision.revision_id,
            )
            .where(Job.job_id == job_id)
        )

    async def get_latest_revision_no(self, job_id: str) -> int | None:
        """Return the greatest persisted revision number for one job.

        The explicit Current pointer is the source of the active snapshot, but
        it is not a safe allocator for the unique historical revision number.
        A previously committed partial write or legacy data can leave a higher
        revision row behind the pointer.
        """

        return await self._session.scalar(
            select(func.max(ExtractionRevision.revision_no)).where(
                ExtractionRevision.job_id == job_id,
            )
        )

    async def get_revision(
        self,
        *,
        job_id: str,
        revision_no: int,
    ) -> ExtractionRevision | None:
        return await self._session.scalar(
            select(ExtractionRevision).where(
                ExtractionRevision.job_id == job_id,
                ExtractionRevision.revision_no == revision_no,
            )
        )

    async def list_revisions(
        self,
        *,
        job_id: str,
        page: int,
        page_size: int,
    ) -> tuple[list[ExtractionRevision], int]:
        filters = [ExtractionRevision.job_id == job_id]
        total = await self._session.scalar(
            select(func.count()).select_from(ExtractionRevision).where(*filters)
        )
        result = await self._session.scalars(
            select(ExtractionRevision)
            .where(*filters)
            .order_by(
                ExtractionRevision.revision_no.desc(),
                ExtractionRevision.revision_id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.all()), int(total or 0)

    async def get_job_for_update(self, job_id: str) -> Job | None:
        return await self._session.scalar(
            select(Job).where(Job.job_id == job_id).with_for_update()
        )

    async def get_current_job_version(self, job_id: str) -> JobVersion | None:
        return await self._session.scalar(
            select(JobVersion)
            .join(Job, Job.job_id == JobVersion.job_id)
            .where(
                Job.job_id == job_id,
                JobVersion.version == Job.current_version,
            )
        )

    async def get_idempotency(
        self,
        *,
        job_id: str,
        idempotency_key: str,
    ) -> ExtractionRevisionIdempotency | None:
        return await self._session.scalar(
            select(ExtractionRevisionIdempotency)
            .where(
                ExtractionRevisionIdempotency.job_id == job_id,
                ExtractionRevisionIdempotency.idempotency_key == idempotency_key,
            )
            .with_for_update()
        )

    def add_run(self, run: ExtractionRun) -> None:
        self._session.add(run)

    def add_revision(self, revision: ExtractionRevision) -> None:
        self._session.add(revision)

    def add_idempotency(self, record: ExtractionRevisionIdempotency) -> None:
        self._session.add(record)

    async def upsert_graph_projection_state(
        self,
        *,
        job_id: str,
        revision_no: int,
        revision_id: str,
    ) -> GraphProjectionState:
        state = await self._session.scalar(
            select(GraphProjectionState)
            .where(
                GraphProjectionState.resource_type == "job",
                GraphProjectionState.resource_id == job_id,
            )
            .with_for_update()
        )
        now = datetime.now(UTC)
        if state is None:
            state = GraphProjectionState(
                resource_type="job",
                resource_id=job_id,
                desired_revision_no=revision_no,
                desired_revision_id=revision_id,
                status=GraphProjectionStatus.PENDING.value,
                updated_at=now,
            )
            self._session.add(state)
        else:
            if revision_no > state.desired_revision_no:
                state.desired_revision_no = revision_no
                state.desired_revision_id = revision_id
                state.status = GraphProjectionStatus.PENDING.value
                state.retry_count = 0
                state.next_retry_at = None
                state.last_error = None
            elif revision_no == state.desired_revision_no:
                state.desired_revision_id = revision_id
            state.updated_at = now
        await self._session.flush()
        return state

    async def claim_graph_projection_states(
        self,
        *,
        limit: int,
        worker_id: str,
        lease_duration: timedelta,
        now: datetime,
    ) -> tuple[GraphProjectionStateClaim, ...]:
        if limit < 1:
            raise ValueError("graph projection batch size must be positive")
        statement = (
            select(GraphProjectionState)
            .where(
                GraphProjectionState.status == GraphProjectionStatus.PENDING.value,
                GraphProjectionState.desired_revision_no
                > GraphProjectionState.synced_revision_no,
                or_(
                    GraphProjectionState.next_retry_at.is_(None),
                    GraphProjectionState.next_retry_at <= now,
                ),
                or_(
                    GraphProjectionState.locked_by.is_(None),
                    GraphProjectionState.locked_until <= now,
                ),
            )
            .order_by(
                GraphProjectionState.updated_at.asc(),
                GraphProjectionState.state_id.asc(),
            )
            .with_for_update(skip_locked=True)
            .limit(limit)
        )
        states = list((await self._session.scalars(statement)).all())
        claims: list[GraphProjectionStateClaim] = []
        for state in states:
            reclaimed = state.locked_until is not None
            state.locked_by = worker_id
            state.locked_until = now + lease_duration
            state.attempt_count += 1
            claims.append(
                GraphProjectionStateClaim(
                    state_id=state.state_id,
                    workspace_id=state.workspace_id,
                    resource_type=state.resource_type,
                    resource_id=state.resource_id,
                    desired_revision_no=state.desired_revision_no,
                    desired_revision_id=state.desired_revision_id,
                    worker_id=worker_id,
                    attempt_count=state.attempt_count,
                    retry_count=state.retry_count,
                    reclaimed=reclaimed,
                )
            )
        await self._session.flush()
        return tuple(claims)

    async def mark_graph_projection_synced(
        self,
        claim: GraphProjectionStateClaim,
        *,
        synced_revision_no: int | None = None,
        now: datetime,
    ) -> bool:
        return (
            await self.mark_graph_projections_synced(
                ((claim, synced_revision_no),),
                now=now,
            )
            == 1
        )

    async def mark_graph_projections_synced(
        self,
        completions: tuple[
            tuple[GraphProjectionStateClaim, int | None],
            ...,
        ],
        *,
        now: datetime,
    ) -> int:
        if not completions:
            return 0
        if is_mysql(self._session):
            updated = 0
            for claim, synced_revision_no in completions:
                row = await self._session.scalar(
                    select(GraphProjectionState)
                    .where(
                        GraphProjectionState.state_id == claim.state_id,
                        GraphProjectionState.locked_by == claim.worker_id,
                        GraphProjectionState.attempt_count == claim.attempt_count,
                    )
                    .with_for_update()
                )
                if row is None:
                    continue
                target_revision_no = (
                    synced_revision_no
                    if synced_revision_no is not None
                    else claim.desired_revision_no
                )
                row.synced_revision_no = max(
                    int(row.synced_revision_no or 0),
                    int(target_revision_no),
                )
                row.status = (
                    GraphProjectionStatus.PENDING.value
                    if row.desired_revision_no > row.synced_revision_no
                    else GraphProjectionStatus.SYNCED.value
                )
                row.last_synced_at = now
                row.retry_count = 0
                row.next_retry_at = None
                row.last_error = None
                row.locked_by = None
                row.locked_until = None
                row.updated_at = now
                updated += 1
            await self._session.flush()
            return updated
        completion_rows = values(
            column("state_id", String),
            column("worker_id", String),
            column("attempt_count", Integer),
            column("target_revision_no", Integer),
            name="projection_completions",
        ).data(
            (
                claim.state_id,
                claim.worker_id,
                claim.attempt_count,
                synced_revision_no
                if synced_revision_no is not None
                else claim.desired_revision_no,
            )
            for claim, synced_revision_no in completions
        )
        effective_synced_revision_no = func.greatest(
            GraphProjectionState.synced_revision_no,
            completion_rows.c.target_revision_no,
        )
        newer_revision_pending = (
            GraphProjectionState.desired_revision_no > effective_synced_revision_no
        )
        result = await self._session.execute(
            update(GraphProjectionState)
            .where(
                GraphProjectionState.state_id == completion_rows.c.state_id,
                GraphProjectionState.locked_by == completion_rows.c.worker_id,
                GraphProjectionState.attempt_count == completion_rows.c.attempt_count,
            )
            .values(
                synced_revision_no=effective_synced_revision_no,
                status=case(
                    (
                        newer_revision_pending,
                        GraphProjectionStatus.PENDING.value,
                    ),
                    else_=GraphProjectionStatus.SYNCED.value,
                ),
                last_synced_at=now,
                retry_count=0,
                next_retry_at=None,
                last_error=None,
                locked_by=None,
                locked_until=None,
                updated_at=now,
            )
            .returning(GraphProjectionState.state_id)
        )
        return len(result.scalars().all())

    async def renew_graph_projection_claims(
        self,
        claims: tuple[GraphProjectionStateClaim, ...],
        *,
        locked_until: datetime,
    ) -> int:
        if not claims:
            return 0
        ownership = tuple(
            (claim.state_id, claim.worker_id, claim.attempt_count) for claim in claims
        )
        result = await self._session.execute(
            update(GraphProjectionState)
            .where(
                tuple_(
                    GraphProjectionState.state_id,
                    GraphProjectionState.locked_by,
                    GraphProjectionState.attempt_count,
                ).in_(ownership)
            )
            .values(locked_until=locked_until)
        )
        await self._session.flush()
        return int(result.rowcount or 0)

    async def mark_graph_projection_failure(
        self,
        claim: GraphProjectionStateClaim,
        *,
        error: BaseException,
        max_retries: int,
        next_retry_at: datetime,
        now: datetime,
    ) -> bool:
        return (
            await self.mark_graph_projection_failures(
                ((claim, error, next_retry_at),),
                max_retries=max_retries,
                now=now,
            )
            == 1
        )

    async def mark_graph_projection_failures(
        self,
        failures: tuple[
            tuple[GraphProjectionStateClaim, BaseException, datetime],
            ...,
        ],
        *,
        max_retries: int,
        now: datetime,
    ) -> int:
        if max_retries < 1:
            raise ValueError("graph projection max_retries must be positive")
        if not failures:
            return 0
        if is_mysql(self._session):
            updated = 0
            for claim, error, next_retry_at in failures:
                row = await self._session.scalar(
                    select(GraphProjectionState)
                    .where(
                        GraphProjectionState.state_id == claim.state_id,
                        GraphProjectionState.locked_by == claim.worker_id,
                        GraphProjectionState.attempt_count == claim.attempt_count,
                    )
                    .with_for_update()
                )
                if row is None:
                    continue
                message = f"{type(error).__name__}: {error}"[:4000]
                if row.desired_revision_no > claim.desired_revision_no:
                    row.status = GraphProjectionStatus.PENDING.value
                    row.retry_count = 0
                    row.next_retry_at = None
                    row.last_error = None
                else:
                    row.retry_count = int(row.retry_count or 0) + 1
                    if row.retry_count >= max_retries:
                        row.status = GraphProjectionStatus.FAILED.value
                        row.next_retry_at = None
                    else:
                        row.status = GraphProjectionStatus.PENDING.value
                        row.next_retry_at = next_retry_at
                    row.last_error = message
                row.locked_by = None
                row.locked_until = None
                row.updated_at = now
                updated += 1
            await self._session.flush()
            return updated
        failure_rows = values(
            column("state_id", String),
            column("worker_id", String),
            column("attempt_count", Integer),
            column("desired_revision_no", Integer),
            column("next_retry_at", DateTime(timezone=True)),
            column("error_message", String(4000)),
            name="projection_failures",
        ).data(
            (
                claim.state_id,
                claim.worker_id,
                claim.attempt_count,
                claim.desired_revision_no,
                next_retry_at,
                f"{type(error).__name__}: {error}"[:4000],
            )
            for claim, error, next_retry_at in failures
        )
        newer_revision_pending = (
            GraphProjectionState.desired_revision_no
            > failure_rows.c.desired_revision_no
        )
        next_retry_count = GraphProjectionState.retry_count + 1
        retry_limit_reached = next_retry_count >= max_retries
        result = await self._session.execute(
            update(GraphProjectionState)
            .where(
                GraphProjectionState.state_id == failure_rows.c.state_id,
                GraphProjectionState.locked_by == failure_rows.c.worker_id,
                GraphProjectionState.attempt_count == failure_rows.c.attempt_count,
            )
            .values(
                status=case(
                    (
                        newer_revision_pending,
                        GraphProjectionStatus.PENDING.value,
                    ),
                    (
                        retry_limit_reached,
                        GraphProjectionStatus.FAILED.value,
                    ),
                    else_=GraphProjectionStatus.PENDING.value,
                ),
                retry_count=case(
                    (newer_revision_pending, 0),
                    else_=next_retry_count,
                ),
                next_retry_at=case(
                    (newer_revision_pending, None),
                    (retry_limit_reached, None),
                    else_=failure_rows.c.next_retry_at,
                ),
                last_error=case(
                    (newer_revision_pending, None),
                    else_=failure_rows.c.error_message,
                ),
                locked_by=None,
                locked_until=None,
                updated_at=now,
            )
            .returning(GraphProjectionState.state_id)
        )
        return len(result.scalars().all())

    async def fail_exhausted_graph_projection_states(
        self,
        *,
        max_retries: int,
        now: datetime,
    ) -> int:
        if max_retries < 1:
            raise ValueError("graph projection max_retries must be positive")
        result = await self._session.execute(
            update(GraphProjectionState)
            .where(
                GraphProjectionState.status == GraphProjectionStatus.PENDING.value,
                GraphProjectionState.desired_revision_no
                > GraphProjectionState.synced_revision_no,
                GraphProjectionState.retry_count >= max_retries,
                or_(
                    GraphProjectionState.locked_by.is_(None),
                    GraphProjectionState.locked_until <= now,
                ),
            )
            .values(
                status=GraphProjectionStatus.FAILED.value,
                next_retry_at=None,
                locked_by=None,
                locked_until=None,
                updated_at=now,
            )
        )
        return int(result.rowcount or 0)

    async def requeue_failed_graph_projection_states(
        self,
        *,
        job_ids: tuple[str, ...] | None,
        now: datetime,
    ) -> int:
        if job_ids is not None and not job_ids:
            return 0
        filters = [
            GraphProjectionState.resource_type == "job",
            GraphProjectionState.status == GraphProjectionStatus.FAILED.value,
            GraphProjectionState.desired_revision_no
            > GraphProjectionState.synced_revision_no,
        ]
        if job_ids is not None:
            filters.append(
                GraphProjectionState.resource_id.in_(tuple(sorted(set(job_ids))))
            )
        result = await self._session.execute(
            update(GraphProjectionState)
            .where(*filters)
            .values(
                status=GraphProjectionStatus.PENDING.value,
                retry_count=0,
                next_retry_at=now,
                last_error=None,
                locked_by=None,
                locked_until=None,
                updated_at=now,
            )
        )
        return int(result.rowcount or 0)

    async def release_graph_projection_claim(
        self,
        claim: GraphProjectionStateClaim,
    ) -> bool:
        return await self.release_graph_projection_claims((claim,)) == 1

    async def release_graph_projection_claims(
        self,
        claims: tuple[GraphProjectionStateClaim, ...],
    ) -> int:
        if not claims:
            return 0
        ownership = tuple(
            (claim.state_id, claim.worker_id, claim.attempt_count) for claim in claims
        )
        result = await self._session.execute(
            update(GraphProjectionState)
            .where(
                tuple_(
                    GraphProjectionState.state_id,
                    GraphProjectionState.locked_by,
                    GraphProjectionState.attempt_count,
                ).in_(ownership)
            )
            .values(locked_by=None, locked_until=None)
        )
        return int(result.rowcount or 0)

    async def flush(self) -> None:
        await self._session.flush()

    def add_evidences(self, evidences: list[Evidence]) -> None:
        self._session.add_all(evidences)


@dataclass(frozen=True, slots=True)
class GraphProjectionStateClaim:
    state_id: str
    workspace_id: str
    resource_type: str
    resource_id: str
    desired_revision_no: int
    desired_revision_id: str | None
    worker_id: str
    attempt_count: int
    retry_count: int
    reclaimed: bool


__all__ = [
    "ExtractionRepository",
    "ExtractionRunRecord",
    "GraphProjectionStateClaim",
]
