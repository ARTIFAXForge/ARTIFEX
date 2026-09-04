from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.evaluation import (
    EvaluationAcceptanceRun,
    EvaluationAcceptanceRunStatus,
)


ACTIVE_STATUSES: tuple[str, ...] = (
    EvaluationAcceptanceRunStatus.PENDING.value,
    EvaluationAcceptanceRunStatus.RUNNING.value,
)


@dataclass(frozen=True, slots=True)
class EvaluationAcceptanceRunPage:
    items: list[EvaluationAcceptanceRun]
    page: int
    page_size: int
    total: int


@dataclass(frozen=True, slots=True)
class EvaluationAcceptanceClaim:
    """Immutable snapshot the worker carries while a run is leased to it."""

    run_id: str
    workspace_id: str
    phase: str
    sample_limit: int | None
    concurrency: int
    profile_scenario: str
    requested_model: str | None
    run_dir: str
    attempt_count: int
    total_cases: int


class EvaluationAcceptanceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, run: EvaluationAcceptanceRun) -> None:
        self._session.add(run)

    async def flush(self) -> None:
        await self._session.flush()

    async def rollback(self) -> None:
        await self._session.rollback()

    async def get(
        self,
        *,
        workspace_id: str,
        run_id: str,
    ) -> EvaluationAcceptanceRun | None:
        return await self._session.scalar(
            select(EvaluationAcceptanceRun).where(
                EvaluationAcceptanceRun.workspace_id == workspace_id,
                EvaluationAcceptanceRun.run_id == run_id,
            )
        )

    async def find_active(
        self,
        *,
        workspace_id: str,
    ) -> EvaluationAcceptanceRun | None:
        return await self._session.scalar(
            select(EvaluationAcceptanceRun)
            .where(
                EvaluationAcceptanceRun.workspace_id == workspace_id,
                EvaluationAcceptanceRun.status.in_(ACTIVE_STATUSES),
            )
            .order_by(EvaluationAcceptanceRun.created_at.desc())
            .limit(1)
        )

    async def list_active_run_ids(self, *, workspace_id: str) -> dict[str, str]:
        """``{phase: run_id}`` of the newest queued or running run per phase."""
        rows = await self._session.execute(
            select(
                EvaluationAcceptanceRun.phase,
                EvaluationAcceptanceRun.run_id,
            )
            .where(
                EvaluationAcceptanceRun.workspace_id == workspace_id,
                EvaluationAcceptanceRun.status.in_(ACTIVE_STATUSES),
            )
            .order_by(EvaluationAcceptanceRun.created_at.asc())
        )
        active: dict[str, str] = {}
        for phase, run_id in rows.all():
            active[str(phase)] = str(run_id)
        return active

    async def list_runs(
        self,
        *,
        workspace_id: str,
        page: int,
        page_size: int,
        phase: str | None = None,
    ) -> EvaluationAcceptanceRunPage:
        predicates = [EvaluationAcceptanceRun.workspace_id == workspace_id]
        if phase is not None:
            predicates.append(EvaluationAcceptanceRun.phase == phase)
        total = int(
            (await self._session.scalar(select(func.count()).where(*predicates))) or 0
        )
        statement = (
            select(EvaluationAcceptanceRun)
            .where(*predicates)
            .order_by(
                EvaluationAcceptanceRun.created_at.desc(),
                EvaluationAcceptanceRun.run_id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        items = list((await self._session.scalars(statement)).all())
        return EvaluationAcceptanceRunPage(
            items=items,
            page=page,
            page_size=page_size,
            total=total,
        )

    async def claim_next(
        self,
        *,
        worker_id: str,
        lease_seconds: float,
        now: datetime | None = None,
    ) -> EvaluationAcceptanceClaim | None:
        """Lease the oldest pending run to ``worker_id`` (``SKIP LOCKED``)."""
        now = now or datetime.now(UTC)
        run = await self._session.scalar(
            select(EvaluationAcceptanceRun)
            .where(
                EvaluationAcceptanceRun.status
                == EvaluationAcceptanceRunStatus.PENDING.value
            )
            .order_by(
                EvaluationAcceptanceRun.created_at,
                EvaluationAcceptanceRun.run_id,
            )
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if run is None:
            return None
        run.status = EvaluationAcceptanceRunStatus.RUNNING.value
        run.attempt_count += 1
        run.locked_by = worker_id
        run.locked_until = now + timedelta(seconds=lease_seconds)
        run.started_at = run.started_at or now
        run.error_message = None
        await self._session.flush()
        return EvaluationAcceptanceClaim(
            run_id=run.run_id,
            workspace_id=run.workspace_id,
            phase=run.phase,
            sample_limit=run.sample_limit,
            concurrency=run.concurrency,
            profile_scenario=run.profile_scenario,
            requested_model=run.requested_model,
            run_dir=run.run_dir,
            attempt_count=run.attempt_count,
            total_cases=run.total_cases,
        )

    async def lock_owned(
        self,
        *,
        run_id: str,
        worker_id: str,
        attempt_count: int,
    ) -> EvaluationAcceptanceRun | None:
        """Row-lock a running run still leased to this worker attempt, else ``None``."""
        return await self._session.scalar(
            select(EvaluationAcceptanceRun)
            .where(
                EvaluationAcceptanceRun.run_id == run_id,
                EvaluationAcceptanceRun.status
                == EvaluationAcceptanceRunStatus.RUNNING.value,
                EvaluationAcceptanceRun.locked_by == worker_id,
                EvaluationAcceptanceRun.attempt_count == attempt_count,
            )
            .with_for_update()
        )

    async def renew_lease(
        self,
        *,
        run_id: str,
        worker_id: str,
        attempt_count: int,
        lease_seconds: float,
        now: datetime | None = None,
    ) -> bool:
        run = await self.lock_owned(
            run_id=run_id,
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        if run is None:
            return False
        run.locked_until = (now or datetime.now(UTC)) + timedelta(seconds=lease_seconds)
        await self._session.flush()
        return True

    async def release(
        self,
        *,
        run_id: str,
        worker_id: str,
        attempt_count: int,
    ) -> bool:
        """Hand a leased run back to the queue (worker shutdown mid-run)."""
        run = await self.lock_owned(
            run_id=run_id,
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        if run is None:
            return False
        run.status = EvaluationAcceptanceRunStatus.PENDING.value
        run.locked_by = None
        run.locked_until = None
        await self._session.flush()
        return True

    async def requeue_expired(
        self,
        *,
        max_attempts: int,
        now: datetime | None = None,
    ) -> tuple[int, int]:
        """Return runs whose lease expired to the queue, or fail them past the budget.

        Returns ``(requeued, failed)``.  The runner resumes from its state files,
        so a requeued attempt only redoes the cases that never finished.
        """
        now = now or datetime.now(UTC)
        expired = (
            await self._session.scalars(
                select(EvaluationAcceptanceRun)
                .where(
                    EvaluationAcceptanceRun.status
                    == EvaluationAcceptanceRunStatus.RUNNING.value,
                    EvaluationAcceptanceRun.locked_until.is_not(None),
                    EvaluationAcceptanceRun.locked_until < now,
                )
                .with_for_update(skip_locked=True)
            )
        ).all()
        requeued = 0
        failed = 0
        for run in expired:
            run.locked_by = None
            run.locked_until = None
            if run.attempt_count >= max_attempts:
                run.status = EvaluationAcceptanceRunStatus.FAILED.value
                run.finished_at = now
                run.error_message = (
                    f"worker 租约在第 {run.attempt_count} 次尝试后仍然过期，已停止重试"
                )
                failed += 1
            else:
                run.status = EvaluationAcceptanceRunStatus.PENDING.value
                requeued += 1
        if expired:
            await self._session.flush()
        return requeued, failed

    @staticmethod
    def apply_progress(
        run: EvaluationAcceptanceRun,
        progress: dict[str, dict[str, Any]],
    ) -> None:
        """Fold per-phase counters into the aggregate columns the page reads."""
        run.progress = dict(progress)
        run.completed_cases = sum(int(item.get("finished") or 0) for item in progress.values())
        run.failed_cases = sum(int(item.get("failed") or 0) for item in progress.values())
        run.total_cases = max(
            run.total_cases,
            sum(int(item.get("total") or 0) for item in progress.values()),
        )


__all__ = [
    "ACTIVE_STATUSES",
    "EvaluationAcceptanceClaim",
    "EvaluationAcceptanceRepository",
    "EvaluationAcceptanceRunPage",
]
