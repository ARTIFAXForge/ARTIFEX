"""PostgreSQL persistence for the Agent control and fenced Run lease planes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.agent import (
    AgentMessage,
    AgentRun,
    AgentRunEvent,
    AgentRunLease,
    AgentRunStatus,
    AgentSession,
    AgentSupervisionSession,
    AgentSupervisionStatus,
)


_RUNNABLE_RUN_STATUSES = (
    AgentRunStatus.QUEUED.value,
    AgentRunStatus.RUNNING.value,
    AgentRunStatus.CANCELLING.value,
)


class AgentRunLeaseIntegrityError(RuntimeError):
    """A Run cannot be fenced because its required control rows are incomplete."""


class AgentRunSettlementConflictError(RuntimeError):
    """An attempt outcome conflicts with a newer supervision or Run state."""


class AgentAttemptOutcome(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    RETRY = "retry"
    MANUAL_REPAIR = "manual_repair"


class RunWakeupDisposition(StrEnum):
    CLAIMABLE = "claimable"
    ACTIVE_OR_NOT_DUE = "active_or_not_due"
    RECOVERY_EXHAUSTED = "recovery_exhausted"
    TERMINAL_OR_WAITING = "terminal_or_waiting"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class CheckpointHead:
    namespace: str
    checkpoint_id: str
    attempt_count: int
    version: int


@dataclass(frozen=True, slots=True)
class RunLeaseClaim:
    """Detached immutable Run ownership and checkpoint recovery coordinates."""

    run_id: str
    workspace_id: str
    session_id: str
    supervision_session_id: str
    worker_id: str
    attempt_count: int
    claimed_at: datetime
    locked_until: datetime
    reclaimed: bool
    recovery_count: int
    status: AgentRunStatus
    checkpoint_head: CheckpointHead | None
    supervision_status: AgentSupervisionStatus = AgentSupervisionStatus.ACTIVE


@dataclass(frozen=True, slots=True)
class RunWakeupClassification:
    """Read-only exact Run snapshot used to ack or defer a wakeup safely."""

    workspace_id: str
    run_id: str
    disposition: RunWakeupDisposition
    status: AgentRunStatus | None
    supervision_status: AgentSupervisionStatus | None
    next_attempt_at: datetime | None
    active_worker_id: str | None
    attempt_count: int | None
    locked_until: datetime | None
    recovery_count: int | None
    recovery_limit_reached: bool


@dataclass(frozen=True, slots=True)
class AgentAttemptSettlementResult:
    """Detached result of one exact-fence atomic attempt settlement."""

    workspace_id: str
    run_id: str
    attempt_count: int
    requested_outcome: AgentAttemptOutcome
    outcome: AgentAttemptOutcome
    status: AgentRunStatus
    supervision_status: AgentSupervisionStatus
    settled_at: datetime
    next_attempt_at: datetime | None
    recovery_count: int


@dataclass(slots=True)
class _LockedRunLease:
    run: AgentRun
    supervision: AgentSupervisionSession
    lease: AgentRunLease
    database_now: datetime


class AgentControlRepository:
    """Persist control-plane records without owning transaction boundaries."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_session(self, session: AgentSession) -> None:
        self._session.add(session)

    async def add_run_bundle(
        self,
        *,
        run: AgentRun,
        supervision: AgentSupervisionSession,
        message: AgentMessage,
        first_event: AgentRunEvent,
    ) -> None:
        # These models intentionally use composite tenant FKs without ORM
        # relationships. SQLAlchemy cannot infer a safe INSERT order from
        # ``add_all`` alone, so materialize the parent rows before children.
        if run.status in _RUNNABLE_RUN_STATUSES and run.next_attempt_at is None:
            run.next_attempt_at = run.created_at or datetime.now(UTC)
        self._session.add(run)
        await self._session.flush()
        self._session.add(
            AgentRunLease(
                run_id=run.run_id,
                workspace_id=run.workspace_id,
                attempt_count=0,
            )
        )
        self._session.add(supervision)
        await self._session.flush()
        self._session.add(message)
        self._session.add(first_event)

    def add_event(self, event: AgentRunEvent) -> None:
        self._session.add(event)

    async def flush(self) -> None:
        await self._session.flush()

    async def get_session_for_owner(
        self,
        *,
        workspace_id: str,
        session_id: str,
        actor_type: str,
        actor_id: str,
        for_update: bool = False,
    ) -> AgentSession | None:
        statement = select(AgentSession).where(
            AgentSession.workspace_id == workspace_id,
            AgentSession.session_id == session_id,
            AgentSession.owner_actor_type == actor_type,
            AgentSession.owner_actor_id == actor_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_run_for_owner(
        self,
        *,
        workspace_id: str,
        run_id: str,
        actor_type: str,
        actor_id: str,
        for_update: bool = False,
    ) -> AgentRun | None:
        statement = select(AgentRun).where(
            AgentRun.workspace_id == workspace_id,
            AgentRun.run_id == run_id,
            AgentRun.created_by_actor_type == actor_type,
            AgentRun.created_by_actor_id == actor_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def get_idempotent_run(
        self,
        *,
        workspace_id: str,
        session_id: str,
        idempotency_key: str,
        actor_type: str,
        actor_id: str,
    ) -> AgentRun | None:
        return await self._session.scalar(
            select(AgentRun).where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.session_id == session_id,
                AgentRun.request_idempotency_key == idempotency_key,
                AgentRun.created_by_actor_type == actor_type,
                AgentRun.created_by_actor_id == actor_id,
            )
        )

    async def get_supervision_for_run(
        self,
        *,
        workspace_id: str,
        run_id: str,
        for_update: bool = False,
    ) -> AgentSupervisionSession | None:
        statement = select(AgentSupervisionSession).where(
            AgentSupervisionSession.workspace_id == workspace_id,
            AgentSupervisionSession.run_id == run_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def list_events(
        self,
        *,
        workspace_id: str,
        run_id: str,
        after_sequence: int,
        limit: int,
    ) -> tuple[AgentRunEvent, ...]:
        result = await self._session.scalars(
            select(AgentRunEvent)
            .where(
                AgentRunEvent.workspace_id == workspace_id,
                AgentRunEvent.run_id == run_id,
                AgentRunEvent.sequence > after_sequence,
            )
            .order_by(AgentRunEvent.sequence)
            .limit(limit)
        )
        return tuple(result.all())


class AgentRunLeaseRepository:
    """Coordinate durable Run ownership without committing worker transactions."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def probe_schema_readiness(self) -> bool:
        """Read-only proof that migration 0030's lease/runtime columns exist."""

        try:
            await self._session.execute(
                text(
                    "SELECT r.next_attempt_at, r.recovery_count, "
                    "l.attempt_count, l.locked_until "
                    "FROM agent_runs AS r "
                    "JOIN agent_run_leases AS l ON l.run_id = r.run_id "
                    "AND l.workspace_id = r.workspace_id LIMIT 0"
                )
            )
        except Exception:
            return False
        return True

    async def claim_runnable_run(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        lease_duration: timedelta,
        max_recoveries: int = 10,
    ) -> RunLeaseClaim | None:
        """Claim one exact due Run, as used by an Outbox handoff transaction."""

        return await self._claim_candidate(
            workspace_id=workspace_id,
            run_id=run_id,
            worker_id=worker_id,
            lease_duration=lease_duration,
            recovery_scan=False,
            max_recoveries=max_recoveries,
        )

    async def claim_recoverable_run(
        self,
        *,
        worker_id: str,
        lease_duration: timedelta,
        max_recoveries: int = 10,
    ) -> RunLeaseClaim | None:
        """Claim the oldest due runnable Run with no active unexpired owner."""

        return await self._claim_candidate(
            workspace_id=None,
            run_id=None,
            worker_id=worker_id,
            lease_duration=lease_duration,
            recovery_scan=True,
            max_recoveries=max_recoveries,
        )

    async def classify_wakeup_run(
        self,
        *,
        workspace_id: str,
        run_id: str,
        max_recoveries: int = 10,
    ) -> RunWakeupClassification:
        """Classify one exact wakeup target without taking persistence locks."""

        _validate_max_recoveries(max_recoveries)
        statement = (
            select(
                AgentRun,
                AgentSupervisionSession,
                AgentRunLease,
                func.clock_timestamp(),
            )
            .outerjoin(
                AgentSupervisionSession,
                (AgentSupervisionSession.workspace_id == AgentRun.workspace_id)
                & (AgentSupervisionSession.run_id == AgentRun.run_id),
            )
            .outerjoin(
                AgentRunLease,
                (AgentRunLease.workspace_id == AgentRun.workspace_id)
                & (AgentRunLease.run_id == AgentRun.run_id),
            )
            .where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.run_id == run_id,
            )
        )
        result = await self._session.execute(statement)
        row = result.one_or_none()
        if row is None:
            return _missing_wakeup_classification(
                workspace_id=workspace_id,
                run_id=run_id,
            )

        run, supervision, lease, database_now = row
        if not isinstance(run, AgentRun):
            raise AgentRunLeaseIntegrityError(
                f"Wakeup lookup for Run {run_id} returned an invalid Run row"
            )
        if not isinstance(supervision, AgentSupervisionSession):
            raise AgentRunLeaseIntegrityError(
                f"Run {run_id} has no supervision session"
            )
        if not isinstance(lease, AgentRunLease):
            raise AgentRunLeaseIntegrityError(f"Run {run_id} has no durable lease row")
        if not isinstance(database_now, datetime):
            raise AgentRunLeaseIntegrityError("PostgreSQL did not return its clock")
        _validate_lease_shape(lease)
        return _classify_wakeup_snapshot(
            run=run,
            supervision=supervision,
            lease=lease,
            database_now=database_now,
            max_recoveries=max_recoveries,
        )

    async def renew_run_lease(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        attempt_count: int,
        lease_duration: timedelta,
    ) -> bool:
        """Renew only an unexpired exact fencing identity."""

        _validate_claim_arguments(
            worker_id=worker_id,
            attempt_count=attempt_count,
            lease_duration=lease_duration,
        )
        database_now = await self._database_now()
        result = await self._session.execute(
            update(AgentRunLease)
            .where(
                AgentRunLease.workspace_id == workspace_id,
                AgentRunLease.run_id == run_id,
                AgentRunLease.locked_by == worker_id,
                AgentRunLease.attempt_count == attempt_count,
                AgentRunLease.locked_until > database_now,
            )
            .values(
                heartbeat_at=database_now,
                locked_until=database_now + lease_duration,
            )
        )
        return result.rowcount == 1

    async def validate_run_lease(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        attempt_count: int,
    ) -> RunLeaseClaim | None:
        """Lock Run -> Supervision -> Lease and verify the exact active owner."""

        _validate_claim_arguments(
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        locked = await self._lock_exact_active_claim(
            workspace_id=workspace_id,
            run_id=run_id,
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        if locked is None:
            return None
        return _build_lease_claim(locked, reclaimed=False)

    async def release_run_lease(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        attempt_count: int,
    ) -> bool:
        """Release only an unexpired exact owner; never clear a replacement lease."""

        _validate_claim_arguments(
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        locked = await self._lock_exact_active_claim(
            workspace_id=workspace_id,
            run_id=run_id,
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        if locked is None:
            return False
        _clear_run_lease(locked.lease)
        return True

    async def settle_run_attempt(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        attempt_count: int,
        outcome: AgentAttemptOutcome,
        budget_state: Mapping[str, Any],
        retry_at: datetime | None = None,
        error_code: str | None = None,
        terminal_reason: str | None = None,
        max_recoveries: int = 10,
    ) -> AgentAttemptSettlementResult | None:
        """Settle one exact active attempt and release its lease atomically."""

        _validate_claim_arguments(
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        requested_outcome = AgentAttemptOutcome(outcome)
        _validate_max_recoveries(max_recoveries)
        _validate_settlement_arguments(
            outcome=requested_outcome,
            retry_at=retry_at,
            error_code=error_code,
            terminal_reason=terminal_reason,
        )
        locked = await self._lock_exact_active_claim(
            workspace_id=workspace_id,
            run_id=run_id,
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        if locked is None:
            return None

        actual_outcome = requested_outcome
        if (
            requested_outcome is AgentAttemptOutcome.RETRY
            and locked.run.recovery_count >= max_recoveries
        ):
            actual_outcome = AgentAttemptOutcome.MANUAL_REPAIR
            error_code = error_code or "AGENT_RUN_RECOVERY_EXHAUSTED"
            terminal_reason = "recovery_limit_exceeded"
            retry_at = None

        _validate_settlement_barrier(
            locked,
            outcome=actual_outcome,
        )
        _apply_attempt_settlement(
            locked,
            outcome=actual_outcome,
            budget_state=budget_state,
            retry_at=retry_at,
            error_code=error_code,
            terminal_reason=terminal_reason,
        )
        _clear_run_lease(locked.lease)
        return AgentAttemptSettlementResult(
            workspace_id=workspace_id,
            run_id=run_id,
            attempt_count=attempt_count,
            requested_outcome=requested_outcome,
            outcome=actual_outcome,
            status=AgentRunStatus(locked.run.status),
            supervision_status=AgentSupervisionStatus(locked.supervision.status),
            settled_at=locked.database_now,
            next_attempt_at=locked.run.next_attempt_at,
            recovery_count=locked.run.recovery_count,
        )

    async def settle_exhausted_recovery(
        self,
        *,
        workspace_id: str,
        run_id: str,
        max_recoveries: int = 10,
        error_code: str = "AGENT_RUN_RECOVERY_EXHAUSTED",
        terminal_reason: str = "recovery_limit_exceeded",
    ) -> AgentAttemptSettlementResult | None:
        """Reconcile one ownerless exhausted Run into manual repair."""

        _validate_max_recoveries(max_recoveries)
        _validate_terminal_metadata(
            error_code=error_code,
            terminal_reason=terminal_reason,
        )
        run = await self._session.scalar(
            select(AgentRun)
            .where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.run_id == run_id,
            )
            .with_for_update()
        )
        if run is None:
            return None
        supervision = await self._lock_supervision(run)
        lease = await self._lock_lease_row(run)
        database_now = await self._database_now()
        _validate_lease_shape(lease)
        if (
            run.status not in _RUNNABLE_RUN_STATUSES
            or not _control_state_allows_claim(run, supervision)
            or run.recovery_count < max_recoveries
            or (lease.locked_until is not None and lease.locked_until > database_now)
        ):
            return None

        locked = _LockedRunLease(
            run=run,
            supervision=supervision,
            lease=lease,
            database_now=database_now,
        )
        _apply_attempt_settlement(
            locked,
            outcome=AgentAttemptOutcome.MANUAL_REPAIR,
            budget_state=run.budget_state,
            retry_at=None,
            error_code=error_code,
            terminal_reason=terminal_reason,
        )
        _clear_run_lease(lease)
        return AgentAttemptSettlementResult(
            workspace_id=workspace_id,
            run_id=run_id,
            attempt_count=lease.attempt_count,
            requested_outcome=AgentAttemptOutcome.MANUAL_REPAIR,
            outcome=AgentAttemptOutcome.MANUAL_REPAIR,
            status=AgentRunStatus.MANUAL_REPAIR,
            supervision_status=AgentSupervisionStatus.MANUAL_REPAIR,
            settled_at=database_now,
            next_attempt_at=None,
            recovery_count=run.recovery_count,
        )

    async def publish_checkpoint_head(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        attempt_count: int,
        checkpoint_namespace: str,
        checkpoint_id: str,
        expected_head_version: int | None,
    ) -> int | None:
        """CAS-publish an attempt-local candidate as the authoritative Run head."""

        _validate_claim_arguments(
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        if expected_head_version is not None and expected_head_version < 0:
            raise ValueError("Agent checkpoint head version cannot be negative")
        expected_namespace = f"run:{run_id}:attempt:{attempt_count}"
        if checkpoint_namespace != expected_namespace:
            raise ValueError(
                "Agent checkpoint namespace must match the active Run attempt"
            )
        if not checkpoint_id:
            raise ValueError("Agent checkpoint_id cannot be empty")

        locked = await self._lock_exact_active_claim(
            workspace_id=workspace_id,
            run_id=run_id,
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        if locked is None:
            return None
        if locked.run.checkpoint_head_version != expected_head_version:
            return None

        next_version = (expected_head_version or 0) + 1
        locked.run.checkpoint_head_namespace = checkpoint_namespace
        locked.run.checkpoint_head_id = checkpoint_id
        locked.run.checkpoint_head_attempt = attempt_count
        locked.run.checkpoint_head_version = next_version
        locked.run.updated_at = locked.database_now
        return next_version

    async def _claim_candidate(
        self,
        *,
        workspace_id: str | None,
        run_id: str | None,
        worker_id: str,
        lease_duration: timedelta,
        recovery_scan: bool,
        max_recoveries: int,
    ) -> RunLeaseClaim | None:
        _validate_claim_arguments(
            worker_id=worker_id,
            lease_duration=lease_duration,
        )
        _validate_max_recoveries(max_recoveries)
        database_clock = func.clock_timestamp()
        filters = [
            AgentRun.status.in_(_RUNNABLE_RUN_STATUSES),
            AgentRun.next_attempt_at.is_not(None),
            AgentRun.next_attempt_at <= database_clock,
        ]
        if workspace_id is not None:
            filters.append(AgentRun.workspace_id == workspace_id)
        if run_id is not None:
            filters.append(AgentRun.run_id == run_id)

        statement = select(AgentRun)
        if recovery_scan:
            statement = statement.join(
                AgentRunLease,
                (AgentRunLease.workspace_id == AgentRun.workspace_id)
                & (AgentRunLease.run_id == AgentRun.run_id),
            )
            filters.append(
                or_(
                    AgentRunLease.locked_until.is_(None),
                    AgentRunLease.locked_until <= database_clock,
                )
            )
            filters.append(AgentRun.recovery_count < max_recoveries)
        statement = (
            statement.where(*filters)
            .order_by(
                AgentRun.next_attempt_at,
                AgentRun.created_at,
                AgentRun.run_id,
            )
            .with_for_update(of=AgentRun, skip_locked=True)
            .limit(1)
        )
        run = await self._session.scalar(statement)
        if run is None:
            return None

        supervision = await self._lock_supervision(run)
        lease = await self._lock_lease_row(run)
        database_now = await self._database_now()
        _validate_lease_shape(lease)
        if run.next_attempt_at is None or run.next_attempt_at > database_now:
            return None
        if not _control_state_allows_claim(run, supervision):
            return None
        if lease.locked_until is not None and lease.locked_until > database_now:
            return None

        reclaimed = lease.locked_by is not None
        recovering = lease.attempt_count > 0
        if recovering and run.recovery_count >= max_recoveries:
            return None
        lease.attempt_count = int(lease.attempt_count or 0) + 1
        lease.locked_by = worker_id
        lease.claimed_at = database_now
        lease.heartbeat_at = database_now
        lease.locked_until = database_now + lease_duration

        status_changed = run.status == AgentRunStatus.QUEUED.value
        if status_changed:
            run.status = AgentRunStatus.RUNNING.value
            run.started_at = run.started_at or database_now
        if recovering:
            run.recovery_count = int(run.recovery_count or 0) + 1
        if status_changed or recovering:
            run.state_version = int(run.state_version or 0) + 1
        run.next_attempt_at = database_now
        run.updated_at = database_now

        return _build_lease_claim(
            _LockedRunLease(
                run=run,
                supervision=supervision,
                lease=lease,
                database_now=database_now,
            ),
            reclaimed=reclaimed,
        )

    async def _lock_exact_active_claim(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        attempt_count: int,
    ) -> _LockedRunLease | None:
        run = await self._session.scalar(
            select(AgentRun)
            .where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.run_id == run_id,
            )
            .with_for_update()
        )
        if run is None:
            return None
        supervision = await self._lock_supervision(run)
        lease = await self._session.scalar(
            select(AgentRunLease)
            .where(
                AgentRunLease.workspace_id == workspace_id,
                AgentRunLease.run_id == run_id,
                AgentRunLease.locked_by == worker_id,
                AgentRunLease.attempt_count == attempt_count,
            )
            .with_for_update()
        )
        if lease is None:
            return None
        database_now = await self._database_now()
        _validate_lease_shape(lease)
        if lease.locked_until is None or lease.locked_until <= database_now:
            return None
        return _LockedRunLease(
            run=run,
            supervision=supervision,
            lease=lease,
            database_now=database_now,
        )

    async def _lock_supervision(
        self,
        run: AgentRun,
    ) -> AgentSupervisionSession:
        supervision = await self._session.scalar(
            select(AgentSupervisionSession)
            .where(
                AgentSupervisionSession.workspace_id == run.workspace_id,
                AgentSupervisionSession.run_id == run.run_id,
            )
            .with_for_update()
        )
        if supervision is None:
            raise AgentRunLeaseIntegrityError(
                f"Run {run.run_id} has no supervision session"
            )
        return supervision

    async def _lock_lease_row(self, run: AgentRun) -> AgentRunLease:
        lease = await self._session.scalar(
            select(AgentRunLease)
            .where(
                AgentRunLease.workspace_id == run.workspace_id,
                AgentRunLease.run_id == run.run_id,
            )
            .with_for_update()
        )
        if lease is None:
            raise AgentRunLeaseIntegrityError(
                f"Run {run.run_id} has no durable lease row"
            )
        return lease

    async def _database_now(self) -> datetime:
        database_now = await self._session.scalar(select(func.clock_timestamp()))
        if not isinstance(database_now, datetime):
            raise AgentRunLeaseIntegrityError("PostgreSQL did not return its clock")
        return database_now


def _missing_wakeup_classification(
    *,
    workspace_id: str,
    run_id: str,
) -> RunWakeupClassification:
    return RunWakeupClassification(
        workspace_id=workspace_id,
        run_id=run_id,
        disposition=RunWakeupDisposition.MISSING,
        status=None,
        supervision_status=None,
        next_attempt_at=None,
        active_worker_id=None,
        attempt_count=None,
        locked_until=None,
        recovery_count=None,
        recovery_limit_reached=False,
    )


def _classify_wakeup_snapshot(
    *,
    run: AgentRun,
    supervision: AgentSupervisionSession,
    lease: AgentRunLease,
    database_now: datetime,
    max_recoveries: int,
) -> RunWakeupClassification:
    status = AgentRunStatus(run.status)
    supervision_status = AgentSupervisionStatus(supervision.status)
    active = lease.locked_until is not None and lease.locked_until > database_now
    recovery_limit_reached = (
        lease.attempt_count > 0 and run.recovery_count >= max_recoveries
    )
    if status.value not in _RUNNABLE_RUN_STATUSES or not _control_state_allows_claim(
        run,
        supervision,
    ):
        disposition = RunWakeupDisposition.TERMINAL_OR_WAITING
    elif recovery_limit_reached and not active:
        disposition = RunWakeupDisposition.RECOVERY_EXHAUSTED
    elif active or run.next_attempt_at is None or run.next_attempt_at > database_now:
        disposition = RunWakeupDisposition.ACTIVE_OR_NOT_DUE
    else:
        disposition = RunWakeupDisposition.CLAIMABLE
    return RunWakeupClassification(
        workspace_id=run.workspace_id,
        run_id=run.run_id,
        disposition=disposition,
        status=status,
        supervision_status=supervision_status,
        next_attempt_at=run.next_attempt_at,
        active_worker_id=lease.locked_by if active else None,
        attempt_count=lease.attempt_count,
        locked_until=lease.locked_until,
        recovery_count=run.recovery_count,
        recovery_limit_reached=recovery_limit_reached,
    )


def _control_state_allows_claim(
    run: AgentRun,
    supervision: AgentSupervisionSession,
) -> bool:
    status = AgentRunStatus(run.status)
    supervision_status = AgentSupervisionStatus(supervision.status)
    if status is AgentRunStatus.QUEUED:
        return supervision_status is AgentSupervisionStatus.ACTIVE
    if status in {AgentRunStatus.RUNNING, AgentRunStatus.CANCELLING}:
        return supervision_status in {
            AgentSupervisionStatus.ACTIVE,
            AgentSupervisionStatus.PAUSE_REQUESTED,
        }
    return False


def _validate_max_recoveries(max_recoveries: int) -> None:
    if isinstance(max_recoveries, bool) or max_recoveries < 1:
        raise ValueError("Agent Run max_recoveries must be a positive integer")


def _validate_settlement_arguments(
    *,
    outcome: AgentAttemptOutcome,
    retry_at: datetime | None,
    error_code: str | None,
    terminal_reason: str | None,
) -> None:
    if outcome is AgentAttemptOutcome.RETRY:
        if retry_at is None:
            raise ValueError("Agent retry settlement requires retry_at")
        if retry_at.tzinfo is None or retry_at.utcoffset() is None:
            raise ValueError("Agent retry_at must be timezone-aware")
        if terminal_reason is not None:
            raise ValueError("Agent retry settlement cannot set terminal_reason")
    elif retry_at is not None:
        raise ValueError("Only Agent retry settlement accepts retry_at")

    if (
        outcome
        in {
            AgentAttemptOutcome.FAILED,
            AgentAttemptOutcome.MANUAL_REPAIR,
        }
        and not error_code
    ):
        raise ValueError(f"Agent {outcome.value} settlement requires error_code")
    if (
        outcome
        in {
            AgentAttemptOutcome.COMPLETED,
            AgentAttemptOutcome.PAUSED,
            AgentAttemptOutcome.CANCELLED,
        }
        and error_code is not None
    ):
        raise ValueError(f"Agent {outcome.value} settlement cannot set error_code")
    if error_code is not None and (not error_code.strip() or len(error_code) > 100):
        raise ValueError("Agent settlement error_code must contain 1..100 characters")
    if terminal_reason is not None and (
        not terminal_reason.strip() or len(terminal_reason) > 100
    ):
        raise ValueError(
            "Agent settlement terminal_reason must contain 1..100 characters"
        )
    if outcome in {AgentAttemptOutcome.PAUSED, AgentAttemptOutcome.RETRY} and (
        terminal_reason is not None
    ):
        raise ValueError(f"Agent {outcome.value} settlement cannot set terminal_reason")


def _validate_terminal_metadata(
    *,
    error_code: str,
    terminal_reason: str,
) -> None:
    if not error_code.strip() or len(error_code) > 100:
        raise ValueError("Agent settlement error_code must contain 1..100 characters")
    if not terminal_reason.strip() or len(terminal_reason) > 100:
        raise ValueError(
            "Agent settlement terminal_reason must contain 1..100 characters"
        )


def _validate_settlement_barrier(
    locked: _LockedRunLease,
    *,
    outcome: AgentAttemptOutcome,
) -> None:
    run_status = AgentRunStatus(locked.run.status)
    supervision_status = AgentSupervisionStatus(locked.supervision.status)
    if outcome is AgentAttemptOutcome.CANCELLED:
        valid = run_status is AgentRunStatus.CANCELLING
    elif outcome is AgentAttemptOutcome.PAUSED:
        valid = (
            run_status is AgentRunStatus.RUNNING
            and supervision_status is AgentSupervisionStatus.PAUSE_REQUESTED
        )
    else:
        valid = (
            run_status is AgentRunStatus.RUNNING
            and supervision_status is AgentSupervisionStatus.ACTIVE
        )
    if not valid:
        raise AgentRunSettlementConflictError(
            "Agent attempt settlement lost the Run/Supervision state barrier: "
            f"run={run_status.value}, supervision={supervision_status.value}, "
            f"outcome={outcome.value}"
        )


def _apply_attempt_settlement(
    locked: _LockedRunLease,
    *,
    outcome: AgentAttemptOutcome,
    budget_state: Mapping[str, Any],
    retry_at: datetime | None,
    error_code: str | None,
    terminal_reason: str | None,
) -> None:
    run = locked.run
    supervision = locked.supervision
    run.budget_state = dict(budget_state)
    run.state_version = int(run.state_version or 0) + 1
    run.updated_at = locked.database_now
    supervision.updated_at = locked.database_now
    supervision.pending_input_id = None
    supervision.pending_input_version = None

    if outcome is AgentAttemptOutcome.RETRY:
        if retry_at is None:
            raise AgentRunLeaseIntegrityError("Retry settlement lost retry_at")
        run.status = AgentRunStatus.QUEUED.value
        run.next_attempt_at = max(retry_at, locked.database_now)
        run.error_code = error_code
        run.terminal_reason = None
        run.finished_at = None
        supervision.status = AgentSupervisionStatus.ACTIVE.value
        supervision.closed_at = None
        return

    run.next_attempt_at = None
    if outcome is AgentAttemptOutcome.PAUSED:
        run.status = AgentRunStatus.PAUSED.value
        run.error_code = None
        run.terminal_reason = None
        run.finished_at = None
        supervision.status = AgentSupervisionStatus.PAUSED.value
        supervision.closed_at = None
        return

    status_by_outcome = {
        AgentAttemptOutcome.COMPLETED: AgentRunStatus.COMPLETED,
        AgentAttemptOutcome.FAILED: AgentRunStatus.FAILED,
        AgentAttemptOutcome.CANCELLED: AgentRunStatus.CANCELLED,
        AgentAttemptOutcome.MANUAL_REPAIR: AgentRunStatus.MANUAL_REPAIR,
    }
    supervision_by_outcome = {
        AgentAttemptOutcome.COMPLETED: AgentSupervisionStatus.COMPLETED,
        AgentAttemptOutcome.FAILED: AgentSupervisionStatus.FAILED,
        AgentAttemptOutcome.CANCELLED: AgentSupervisionStatus.CANCELLED,
        AgentAttemptOutcome.MANUAL_REPAIR: AgentSupervisionStatus.MANUAL_REPAIR,
    }
    run.status = status_by_outcome[outcome].value
    run.error_code = error_code
    run.terminal_reason = terminal_reason or outcome.value
    run.finished_at = locked.database_now
    supervision.status = supervision_by_outcome[outcome].value
    supervision.closed_at = locked.database_now


def _validate_claim_arguments(
    *,
    worker_id: str,
    attempt_count: int | None = None,
    lease_duration: timedelta | None = None,
) -> None:
    if not worker_id:
        raise ValueError("Agent Run lease worker_id cannot be empty")
    if attempt_count is not None and attempt_count < 1:
        raise ValueError("Agent Run lease attempt_count must be positive")
    if lease_duration is not None and lease_duration <= timedelta(0):
        raise ValueError("Agent Run lease duration must be positive")


def _validate_lease_shape(lease: AgentRunLease) -> None:
    active_fields = (
        lease.locked_by,
        lease.locked_until,
        lease.claimed_at,
        lease.heartbeat_at,
    )
    if any(value is None for value in active_fields) and not all(
        value is None for value in active_fields
    ):
        raise AgentRunLeaseIntegrityError(
            f"Run {lease.run_id} has a partial lease identity"
        )


def _clear_run_lease(lease: AgentRunLease) -> None:
    lease.locked_by = None
    lease.locked_until = None
    lease.claimed_at = None
    lease.heartbeat_at = None


def _build_lease_claim(
    locked: _LockedRunLease,
    *,
    reclaimed: bool,
) -> RunLeaseClaim:
    claimed_at = locked.lease.claimed_at
    locked_until = locked.lease.locked_until
    worker_id = locked.lease.locked_by
    if claimed_at is None or locked_until is None or worker_id is None:
        raise AgentRunLeaseIntegrityError(
            f"Run {locked.run.run_id} has no active lease identity"
        )
    checkpoint_head: CheckpointHead | None = None
    head_values = (
        locked.run.checkpoint_head_namespace,
        locked.run.checkpoint_head_id,
        locked.run.checkpoint_head_attempt,
        locked.run.checkpoint_head_version,
    )
    if all(value is not None for value in head_values):
        checkpoint_head = CheckpointHead(
            namespace=str(locked.run.checkpoint_head_namespace),
            checkpoint_id=str(locked.run.checkpoint_head_id),
            attempt_count=int(locked.run.checkpoint_head_attempt),
            version=int(locked.run.checkpoint_head_version),
        )
    elif any(value is not None for value in head_values):
        raise AgentRunLeaseIntegrityError(
            f"Run {locked.run.run_id} has a partial checkpoint head"
        )
    return RunLeaseClaim(
        run_id=locked.run.run_id,
        workspace_id=locked.run.workspace_id,
        session_id=locked.run.session_id,
        supervision_session_id=locked.supervision.supervision_session_id,
        worker_id=worker_id,
        attempt_count=locked.lease.attempt_count,
        claimed_at=claimed_at,
        locked_until=locked_until,
        reclaimed=reclaimed,
        recovery_count=locked.run.recovery_count,
        status=AgentRunStatus(locked.run.status),
        checkpoint_head=checkpoint_head,
        supervision_status=AgentSupervisionStatus(locked.supervision.status),
    )


__all__ = [
    "AgentControlRepository",
    "AgentAttemptOutcome",
    "AgentAttemptSettlementResult",
    "AgentRunLeaseIntegrityError",
    "AgentRunLeaseRepository",
    "AgentRunSettlementConflictError",
    "CheckpointHead",
    "RunLeaseClaim",
    "RunWakeupClassification",
    "RunWakeupDisposition",
]
