"""PostgreSQL persistence for the Agent control and fenced Run lease planes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import uuid4

from sqlalchemy import case, exists, func, literal_column, or_, select, text, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.agent import (
    AgentMessage,
    AgentMessageRole,
    AgentMessageType,
    AgentNotification,
    AgentNotificationKind,
    AgentPushSubscription,
    AgentRun,
    AgentRunControlReceipt,
    AgentRunEvent,
    AgentRunEventType,
    AgentRunLease,
    AgentRunStatus,
    AgentSession,
    AgentSupervisionSession,
    AgentSupervisionStatus,
    AgentWorkspaceEventStream,
    AgentWorkbenchPreference,
)
from artifex.models.agent_action import AgentActionRequest, AgentActionStatus
from artifex.storage.postgres.sql_dialect import is_mysql


# DATETIME(6) columns need microsecond database time; MySQL NOW() without
# fractional precision truncates to seconds and would delay next_attempt_at.
_DB_NOW = literal_column("CURRENT_TIMESTAMP(6)")

_RUNNABLE_RUN_STATUSES = (
    AgentRunStatus.QUEUED.value,
    AgentRunStatus.RUNNING.value,
    AgentRunStatus.CANCELLING.value,
)


@dataclass(frozen=True, slots=True)
class AgentSessionRunRollup:
    """Per-Session Run counters plus the newest Run, without hydrating the rest."""

    session_id: str
    run_count: int
    active_run_count: int
    latest_run: AgentRun | None


_MESSAGE_SCHEMA_VERSION = "artifex-agent-message/1.0"
_EVENT_SCHEMA_VERSION = "artifex-agent-event/1.0"


async def _invalidate_waiting_actions_for_run(
    session: AsyncSession,
    *,
    workspace_id: str,
    run_id: str,
    now: datetime,
) -> tuple[str, ...]:
    """Invalidate every still-pending Action while the Run lock is held.

    Cancellation and attempt settlement both lock the Run before entering this
    helper.  Locking the matching Action rows here makes the pending Action
    boundary part of the same transaction, so an HTTP cancellation cannot
    leave a durable ``waiting_decision`` row behind a terminal Run.
    """

    result = await session.scalars(
        select(AgentActionRequest)
        .where(
            AgentActionRequest.workspace_id == workspace_id,
            AgentActionRequest.run_id == run_id,
            AgentActionRequest.status == AgentActionStatus.WAITING_DECISION.value,
        )
        .order_by(AgentActionRequest.created_at, AgentActionRequest.action_id)
        .with_for_update()
    )
    actions = tuple(result.all())
    invalidated: list[str] = []
    for action in actions:
        action.status = AgentActionStatus.INVALIDATED.value
        action.row_version += 1
        action.updated_at = now
        invalidated.append(action.action_id)
    return tuple(invalidated)


class AgentRunLeaseIntegrityError(RuntimeError):
    """A Run cannot be fenced because its required control rows are incomplete."""


class AgentRunSettlementConflictError(RuntimeError):
    """An attempt outcome conflicts with a newer supervision or Run state."""


class AgentAttemptOutcome(StrEnum):
    COMPLETED = "completed"
    WAITING_INPUT = "waiting_input"
    WAITING_DECISION = "waiting_decision"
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
    budget_state: Mapping[str, Any]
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
    error_code: str | None = None
    terminal_reason: str | None = None


@dataclass(frozen=True, slots=True)
class AgentWorkspaceEventStreamBounds:
    head_sequence: int
    available_from_sequence: int


@dataclass(frozen=True, slots=True)
class AgentWorkspaceEventRecord:
    event: AgentRunEvent
    owner_actor_type: str
    owner_actor_id: str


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

    def add_control_receipt(self, receipt: AgentRunControlReceipt) -> None:
        self._session.add(receipt)

    def add_message(self, message: AgentMessage) -> None:
        self._session.add(message)

    async def flush(self) -> None:
        await self._session.flush()

    def add_workbench_preference(self, preference: AgentWorkbenchPreference) -> None:
        self._session.add(preference)

    async def get_workbench_preference(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        for_update: bool = False,
    ) -> AgentWorkbenchPreference | None:
        statement = select(AgentWorkbenchPreference).where(
            AgentWorkbenchPreference.workspace_id == workspace_id,
            AgentWorkbenchPreference.actor_type == actor_type,
            AgentWorkbenchPreference.actor_id == actor_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def list_notifications(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        unread_only: bool,
        limit: int,
    ) -> tuple[AgentNotification, ...]:
        statement = select(AgentNotification).where(
            AgentNotification.workspace_id == workspace_id,
            AgentNotification.actor_type == actor_type,
            AgentNotification.actor_id == actor_id,
        )
        if unread_only:
            statement = statement.where(AgentNotification.read_at.is_(None))
        rows = await self._session.scalars(
            statement.order_by(
                AgentNotification.created_at.desc(),
                AgentNotification.notification_id.desc(),
            ).limit(limit)
        )
        return tuple(rows.all())

    async def count_unread_notifications(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
    ) -> int:
        value = await self._session.scalar(
            select(func.count(AgentNotification.notification_id)).where(
                AgentNotification.workspace_id == workspace_id,
                AgentNotification.actor_type == actor_type,
                AgentNotification.actor_id == actor_id,
                AgentNotification.read_at.is_(None),
            )
        )
        return int(value or 0)

    async def mark_notification_read(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        notification_id: str,
        read_at: datetime,
    ) -> AgentNotification | None:
        row = await self._session.scalar(
            select(AgentNotification)
            .where(
                AgentNotification.workspace_id == workspace_id,
                AgentNotification.actor_type == actor_type,
                AgentNotification.actor_id == actor_id,
                AgentNotification.notification_id == notification_id,
            )
            .with_for_update()
        )
        if row is not None and row.read_at is None:
            row.read_at = read_at
        return row

    async def get_push_subscription(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        endpoint_hash: str,
        for_update: bool = False,
    ) -> AgentPushSubscription | None:
        statement = select(AgentPushSubscription).where(
            AgentPushSubscription.workspace_id == workspace_id,
            AgentPushSubscription.actor_type == actor_type,
            AgentPushSubscription.actor_id == actor_id,
            AgentPushSubscription.endpoint_hash == endpoint_hash,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    def add_push_subscription(self, subscription: AgentPushSubscription) -> None:
        self._session.add(subscription)

    async def disable_push_subscription(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        endpoint_hash: str,
        disabled_at: datetime,
    ) -> bool:
        row = await self.get_push_subscription(
            workspace_id=workspace_id,
            actor_type=actor_type,
            actor_id=actor_id,
            endpoint_hash=endpoint_hash,
            for_update=True,
        )
        if row is None:
            return False
        row.disabled_at = disabled_at
        row.updated_at = disabled_at
        return True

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

    async def get_session(
        self,
        *,
        workspace_id: str,
        session_id: str,
        for_update: bool = False,
    ) -> AgentSession | None:
        """Load one tenant-bound Session for internal runtime projection."""

        statement = select(AgentSession).where(
            AgentSession.workspace_id == workspace_id,
            AgentSession.session_id == session_id,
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

    async def get_run(
        self,
        *,
        workspace_id: str,
        run_id: str,
        for_update: bool = False,
    ) -> AgentRun | None:
        """Load one tenant-bound Run for a server-owned runtime operation."""

        statement = select(AgentRun).where(
            AgentRun.workspace_id == workspace_id,
            AgentRun.run_id == run_id,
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

    async def get_nonterminal_run_for_session(
        self,
        *,
        workspace_id: str,
        session_id: str,
        terminal_statuses: tuple[str, ...],
    ) -> AgentRun | None:
        """Return the one Run that blocks an interleaved Session continuation.

        Callers hold the parent Session row lock while using this query, so a
        concurrent create cannot pass the same guard before either insert is
        visible in the transaction ordering.
        """

        return await self._session.scalar(
            select(AgentRun)
            .where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.session_id == session_id,
                AgentRun.status.not_in(terminal_statuses),
            )
            .order_by(AgentRun.created_at.desc(), AgentRun.run_id.desc())
            .limit(1)
        )

    async def get_latest_session_configuration(
        self,
        *,
        workspace_id: str,
        session_id: str,
        schema_version: str,
    ) -> AgentMessage | None:
        return await self._session.scalar(
            select(AgentMessage)
            .where(
                AgentMessage.workspace_id == workspace_id,
                AgentMessage.session_id == session_id,
                AgentMessage.run_id.is_(None),
                AgentMessage.content_schema_version == schema_version,
                AgentMessage.message_type == AgentMessageType.SYSTEM_MESSAGE.value,
            )
            .order_by(AgentMessage.sequence.desc())
            .limit(1)
        )

    async def get_initial_run_message(
        self,
        *,
        workspace_id: str,
        run_id: str,
    ) -> AgentMessage | None:
        return await self._session.scalar(
            select(AgentMessage)
            .where(
                AgentMessage.workspace_id == workspace_id,
                AgentMessage.run_id == run_id,
                AgentMessage.role == AgentMessageRole.USER.value,
                AgentMessage.message_type == AgentMessageType.USER_MESSAGE.value,
            )
            .order_by(AgentMessage.sequence.asc())
            .limit(1)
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

    async def get_message_by_idempotency_key(
        self,
        *,
        workspace_id: str,
        session_id: str,
        idempotency_key: str,
    ) -> AgentMessage | None:
        return await self._session.scalar(
            select(AgentMessage).where(
                AgentMessage.workspace_id == workspace_id,
                AgentMessage.session_id == session_id,
                AgentMessage.idempotency_key == idempotency_key,
            )
        )

    async def get_pending_input_request(
        self,
        *,
        workspace_id: str,
        run_id: str,
        pending_input_id: str,
    ) -> AgentMessage | None:
        return await self._session.scalar(
            select(AgentMessage).where(
                AgentMessage.workspace_id == workspace_id,
                AgentMessage.run_id == run_id,
                AgentMessage.pending_input_id == pending_input_id,
                AgentMessage.message_type == AgentMessageType.INPUT_REQUEST.value,
            )
        )

    async def get_pending_input_response(
        self,
        *,
        workspace_id: str,
        run_id: str,
        pending_input_id: str,
    ) -> AgentMessage | None:
        return await self._session.scalar(
            select(AgentMessage).where(
                AgentMessage.workspace_id == workspace_id,
                AgentMessage.run_id == run_id,
                AgentMessage.pending_input_id == pending_input_id,
                AgentMessage.message_type == AgentMessageType.INPUT_RESPONSE.value,
            )
        )

    async def get_control_receipt(
        self,
        *,
        workspace_id: str,
        run_id: str,
        idempotency_key: str,
    ) -> AgentRunControlReceipt | None:
        return await self._session.scalar(
            select(AgentRunControlReceipt).where(
                AgentRunControlReceipt.workspace_id == workspace_id,
                AgentRunControlReceipt.run_id == run_id,
                AgentRunControlReceipt.idempotency_key == idempotency_key,
            )
        )

    async def list_sessions_for_owner(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        include_archived: bool,
        before_pinned: bool | None,
        before_updated_at: datetime | None,
        before_session_id: str | None,
        limit: int,
    ) -> tuple[AgentSession, ...]:
        """Page one owner's Sessions, pinned first then newest, with a keyset.

        ``updated_at`` moves whenever a Run appends to the Session, so an
        offset cursor would skip or repeat rows between page loads. The
        ``(updated_at, session_id)`` keyset is stable under that churn.
        """

        statement = select(AgentSession).where(
            AgentSession.workspace_id == workspace_id,
            AgentSession.owner_actor_type == actor_type,
            AgentSession.owner_actor_id == actor_id,
            (
                AgentSession.archived_at.is_not(None)
                if include_archived
                else AgentSession.archived_at.is_(None)
            ),
        )
        if before_updated_at is not None and before_session_id is not None:
            activity_before = (
                (AgentSession.updated_at < before_updated_at)
                | (
                    (AgentSession.updated_at == before_updated_at)
                    & (AgentSession.session_id < before_session_id)
                )
            )
            if before_pinned:
                statement = statement.where(
                    (
                        AgentSession.pinned_at.is_not(None)
                        & activity_before
                    )
                    | AgentSession.pinned_at.is_(None)
                )
            else:
                statement = statement.where(
                    AgentSession.pinned_at.is_(None) & activity_before
                )
        result = await self._session.scalars(
            statement.order_by(
                AgentSession.pinned_at.is_not(None).desc(),
                AgentSession.updated_at.desc(),
                AgentSession.session_id.desc(),
            ).limit(limit)
        )
        return tuple(result.all())

    async def summarize_runs_for_sessions(
        self,
        *,
        workspace_id: str,
        session_ids: tuple[str, ...],
        terminal_statuses: tuple[str, ...],
    ) -> tuple[AgentSessionRunRollup, ...]:
        """Fold each Session's Runs into the three values the task track needs.

        The HTTP surface puts no ceiling on how many Runs one Session may
        carry, so hydrating them all just to produce two counters and one row
        made the cost of a Session page unbounded. Both queries below stay on
        ``ix_agent_runs_session_created`` and return at most one row per
        Session on the page.
        """

        if not session_ids:
            return ()

        if is_mysql(self._session):
            active_count = func.sum(
                case(
                    (
                        AgentRun.status.not_in(terminal_statuses),
                        1,
                    ),
                    else_=0,
                )
            ).label("active_run_count")
        else:
            active_count = (
                func.count()
                .filter(AgentRun.status.not_in(terminal_statuses))
                .label("active_run_count")
            )
        counts = await self._session.execute(
            select(
                AgentRun.session_id,
                func.count().label("run_count"),
                active_count,
            )
            .where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.session_id.in_(session_ids),
            )
            .group_by(AgentRun.session_id)
        )
        tallies = {
            row.session_id: (row.run_count, row.active_run_count) for row in counts
        }
        if not tallies:
            return ()

        if is_mysql(self._session):
            ranked = (
                select(
                    AgentRun.run_id.label("run_id"),
                    func.row_number()
                    .over(
                        partition_by=AgentRun.session_id,
                        order_by=(
                            AgentRun.created_at.desc(),
                            AgentRun.run_id.desc(),
                        ),
                    )
                    .label("run_rank"),
                )
                .where(
                    AgentRun.workspace_id == workspace_id,
                    AgentRun.session_id.in_(session_ids),
                )
                .subquery()
            )
            latest = await self._session.scalars(
                select(AgentRun)
                .join(ranked, ranked.c.run_id == AgentRun.run_id)
                .where(
                    AgentRun.workspace_id == workspace_id,
                    ranked.c.run_rank == 1,
                )
            )
        else:
            # DISTINCT ON keeps the first row of each Session group, so the ORDER BY
            # has to lead with session_id and then repeat the newest-first tiebreak
            # the previous full hydration relied on.
            latest = await self._session.scalars(
                select(AgentRun)
                .where(
                    AgentRun.workspace_id == workspace_id,
                    AgentRun.session_id.in_(session_ids),
                )
                .ext(distinct_on(AgentRun.session_id))
                .order_by(
                    AgentRun.session_id,
                    AgentRun.created_at.desc(),
                    AgentRun.run_id.desc(),
                )
            )
        newest = {run.session_id: run for run in latest}

        rollups: list[AgentSessionRunRollup] = []
        for session_id in session_ids:
            tally = tallies.get(session_id)
            if tally is None:
                continue
            run_count, active_run_count = tally
            rollups.append(
                AgentSessionRunRollup(
                    session_id=session_id,
                    run_count=run_count,
                    active_run_count=active_run_count,
                    latest_run=newest.get(session_id),
                )
            )
        return tuple(rollups)

    async def list_runs_for_session(
        self,
        *,
        workspace_id: str,
        session_id: str,
        offset: int,
        limit: int,
    ) -> tuple[AgentRun, ...]:
        initial_messages = (
            select(
                AgentMessage.run_id.label("run_id"),
                func.min(AgentMessage.sequence).label("sequence"),
            )
            .where(
                AgentMessage.workspace_id == workspace_id,
                AgentMessage.session_id == session_id,
                AgentMessage.run_id.is_not(None),
            )
            .group_by(AgentMessage.run_id)
            .subquery()
        )
        result = await self._session.scalars(
            select(AgentRun)
            .join(initial_messages, initial_messages.c.run_id == AgentRun.run_id)
            .where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.session_id == session_id,
            )
            .order_by(initial_messages.c.sequence.asc())
            .offset(offset)
            .limit(limit)
        )
        return tuple(result.all())

    async def list_messages(
        self,
        *,
        workspace_id: str,
        session_id: str,
        after_sequence: int,
        limit: int,
    ) -> tuple[AgentMessage, ...]:
        result = await self._session.scalars(
            select(AgentMessage)
            .where(
                AgentMessage.workspace_id == workspace_id,
                AgentMessage.session_id == session_id,
                AgentMessage.sequence > after_sequence,
                AgentMessage.content_schema_version == _MESSAGE_SCHEMA_VERSION,
            )
            .order_by(AgentMessage.sequence)
            .limit(limit)
        )
        return tuple(result.all())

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

    async def list_workspace_events(
        self,
        *,
        workspace_id: str,
        after_sequence: int,
        limit: int,
    ) -> tuple[AgentWorkspaceEventRecord, ...]:
        result = await self._session.execute(
            select(
                AgentRunEvent,
                AgentRun.created_by_actor_type,
                AgentRun.created_by_actor_id,
            )
            .join(
                AgentRun,
                (AgentRun.workspace_id == AgentRunEvent.workspace_id)
                & (AgentRun.run_id == AgentRunEvent.run_id),
            )
            .where(
                AgentRunEvent.workspace_id == workspace_id,
                AgentRunEvent.stream_sequence > after_sequence,
            )
            .order_by(AgentRunEvent.stream_sequence)
            .limit(limit)
        )
        return tuple(
            AgentWorkspaceEventRecord(
                event=event,
                owner_actor_type=owner_actor_type,
                owner_actor_id=owner_actor_id,
            )
            for event, owner_actor_type, owner_actor_id in result.all()
        )

    async def list_messages_by_ids(
        self,
        *,
        workspace_id: str,
        message_ids: tuple[str, ...],
    ) -> tuple[AgentMessage, ...]:
        if not message_ids:
            return ()
        result = await self._session.scalars(
            select(AgentMessage).where(
                AgentMessage.workspace_id == workspace_id,
                AgentMessage.message_id.in_(message_ids),
            )
        )
        return tuple(result.all())

    async def get_workspace_event_stream_bounds(
        self,
        *,
        workspace_id: str,
    ) -> AgentWorkspaceEventStreamBounds:
        head = await self._session.scalar(
            select(AgentWorkspaceEventStream.head_sequence).where(
                AgentWorkspaceEventStream.workspace_id == workspace_id
            )
        )
        head_sequence = int(head or 0)
        available = await self._session.scalar(
            select(func.min(AgentRunEvent.stream_sequence)).where(
                AgentRunEvent.workspace_id == workspace_id
            )
        )
        available_from_sequence = (
            int(available) if available is not None else head_sequence + 1
        )
        return AgentWorkspaceEventStreamBounds(
            head_sequence=head_sequence,
            available_from_sequence=available_from_sequence,
        )

    async def invalidate_waiting_actions_for_run(
        self,
        *,
        workspace_id: str,
        run_id: str,
        now: datetime,
    ) -> tuple[str, ...]:
        """Invalidate pending ActionRequests in this control transaction."""

        return await _invalidate_waiting_actions_for_run(
            self._session,
            workspace_id=workspace_id,
            run_id=run_id,
            now=now,
        )


class AgentRunLeaseRepository:
    """Coordinate durable Run ownership without committing worker transactions."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def invalidate_waiting_actions_for_run(
        self,
        *,
        workspace_id: str,
        run_id: str,
        now: datetime,
    ) -> tuple[str, ...]:
        """Invalidate pending Actions under the current Run settlement lock."""

        return await _invalidate_waiting_actions_for_run(
            self._session,
            workspace_id=workspace_id,
            run_id=run_id,
            now=now,
        )

    async def probe_schema_readiness(self) -> bool:
        """Read-only proof that the current Agent runtime schema is installed."""

        try:
            await self._session.execute(
                text(
                    "SELECT r.next_attempt_at, r.recovery_count, "
                    "l.attempt_count, l.locked_until, e.stream_sequence, "
                    "s.head_sequence "
                    "FROM agent_runs AS r "
                    "JOIN agent_run_leases AS l ON l.run_id = r.run_id "
                    "AND l.workspace_id = r.workspace_id "
                    "LEFT JOIN agent_run_events AS e ON e.run_id = r.run_id "
                    "AND e.workspace_id = r.workspace_id "
                    "LEFT JOIN agent_workspace_event_streams AS s "
                    "ON s.workspace_id = r.workspace_id LIMIT 0"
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
        """Claim one exact due Run, under a fenced lease."""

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

    async def claim_next_manual_repair_without_summary(
        self,
    ) -> AgentAttemptSettlementResult | None:
        """Find one terminal Run whose automatic explanation is still missing."""

        summary_exists = exists(
            select(1).where(
                AgentMessage.workspace_id == AgentRun.workspace_id,
                AgentMessage.session_id == AgentRun.session_id,
                AgentMessage.run_id == AgentRun.run_id,
                AgentMessage.idempotency_key
                == ("run:" + AgentRun.run_id + ":manual-repair-summary"),
            )
        )
        run = await self._session.scalar(
            select(AgentRun)
            .where(
                AgentRun.status == AgentRunStatus.MANUAL_REPAIR.value,
                ~summary_exists,
            )
            .order_by(AgentRun.updated_at, AgentRun.run_id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if run is None:
            return None
        supervision = await self._lock_supervision(run)
        lease = await self._lock_lease_row(run)
        if supervision.status != AgentSupervisionStatus.MANUAL_REPAIR.value:
            return None
        return AgentAttemptSettlementResult(
            workspace_id=run.workspace_id,
            run_id=run.run_id,
            attempt_count=lease.attempt_count,
            requested_outcome=AgentAttemptOutcome.MANUAL_REPAIR,
            outcome=AgentAttemptOutcome.MANUAL_REPAIR,
            status=AgentRunStatus.MANUAL_REPAIR,
            supervision_status=AgentSupervisionStatus.MANUAL_REPAIR,
            settled_at=run.finished_at or run.updated_at,
            next_attempt_at=None,
            recovery_count=run.recovery_count,
            error_code=run.error_code,
            terminal_reason=run.terminal_reason,
        )

    async def settle_next_exhausted_recovery(
        self,
        *,
        max_recoveries: int = 10,
    ) -> AgentAttemptSettlementResult | None:
        """Reconcile the oldest due expired Run that can no longer be recovered."""

        _validate_max_recoveries(max_recoveries)
        database_clock = _DB_NOW
        run = await self._session.scalar(
            select(AgentRun)
            .join(
                AgentRunLease,
                (AgentRunLease.workspace_id == AgentRun.workspace_id)
                & (AgentRunLease.run_id == AgentRun.run_id),
            )
            .where(
                AgentRun.status.in_(_RUNNABLE_RUN_STATUSES),
                AgentRun.next_attempt_at.is_not(None),
                AgentRun.next_attempt_at <= database_clock,
                AgentRun.recovery_count >= max_recoveries,
                or_(
                    AgentRunLease.locked_until.is_(None),
                    AgentRunLease.locked_until <= database_clock,
                ),
            )
            .order_by(
                AgentRun.next_attempt_at,
                AgentRun.created_at,
                AgentRun.run_id,
            )
            .with_for_update(of=AgentRun, skip_locked=True)
            .limit(1)
        )
        if run is None:
            return None
        return await self.settle_exhausted_recovery(
            workspace_id=run.workspace_id,
            run_id=run.run_id,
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
                _DB_NOW,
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
            raise AgentRunLeaseIntegrityError("Database did not return its clock")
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

    async def append_runtime_event(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        attempt_count: int,
        event_type: AgentRunEventType,
        node: str | None,
        payload: Mapping[str, Any],
    ) -> bool:
        """Append a live progress/tool event under the exact Run fence.

        Planner and Tool execution happen outside a database transaction.  A
        progress update therefore re-enters a short transaction, locks
        ``Run -> Supervision -> Lease`` in the same order as settlement, and
        refuses to publish after ownership has changed.
        """

        allowed = {
            AgentRunEventType.RUN_PROGRESS,
            AgentRunEventType.RUN_TOOL_CALLED,
            AgentRunEventType.RUN_TOOL_RESULT,
            AgentRunEventType.RUN_MESSAGE_DELTA,
        }
        if event_type not in allowed:
            raise ValueError("runtime event is not a progress/tool event")
        locked = await self._lock_exact_active_claim(
            workspace_id=workspace_id,
            run_id=run_id,
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        if locked is None:
            return False
        locked.run.state_version += 1
        locked.run.updated_at = locked.database_now
        await self._append_boundary_event(
            locked,
            event_type=event_type.value,
            node=node,
            payload=dict(payload),
        )
        await self._session.flush()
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
        pending_input_id: str | None = None,
        pending_input_version: int | None = None,
        pending_input: Mapping[str, Any] | None = None,
        pending_action: Mapping[str, Any] | None = None,
        checkpoint_head_version: int | None = None,
        final_response: str | None = None,
        max_recoveries: int = 10,
    ) -> AgentAttemptSettlementResult | None:
        """Settle one exact active attempt and release its lease atomically."""

        _validate_claim_arguments(
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        requested_outcome = AgentAttemptOutcome(outcome)
        _validate_max_recoveries(max_recoveries)
        normalized_pending_id, normalized_pending_version = _pending_input_identity(
            pending_input,
            pending_input_id=pending_input_id,
            pending_input_version=pending_input_version,
        )
        normalized_action_id, normalized_action_version = _pending_action_identity(
            pending_action
        )
        _validate_settlement_arguments(
            outcome=requested_outcome,
            retry_at=retry_at,
            error_code=error_code,
            terminal_reason=terminal_reason,
            pending_input_id=normalized_pending_id,
            pending_input_version=normalized_pending_version,
            pending_input=pending_input,
            pending_action_id=normalized_action_id,
            pending_action_version=normalized_action_version,
            pending_action=pending_action,
            checkpoint_head_version=checkpoint_head_version,
            final_response=final_response,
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
        invalidated_action_ids: tuple[str, ...] = ()
        if actual_outcome is AgentAttemptOutcome.CANCELLED:
            invalidated_action_ids = await self.invalidate_waiting_actions_for_run(
                workspace_id=workspace_id,
                run_id=run_id,
                now=locked.database_now,
            )
        _apply_attempt_settlement(
            locked,
            outcome=actual_outcome,
            budget_state=budget_state,
            retry_at=retry_at,
            error_code=error_code,
            terminal_reason=terminal_reason,
            pending_input_id=normalized_pending_id,
            pending_input_version=normalized_pending_version,
            pending_action_id=normalized_action_id,
            pending_action_version=normalized_action_version,
        )
        await self._project_attempt_boundary(
            locked,
            outcome=actual_outcome,
            attempt_count=attempt_count,
            pending_input=pending_input,
            pending_action=pending_action,
            checkpoint_head_version=checkpoint_head_version,
            final_response=final_response,
            invalidated_action_ids=invalidated_action_ids,
        )
        await self._append_notification_for_boundary(
            locked,
            outcome=actual_outcome,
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
            error_code=locked.run.error_code,
            terminal_reason=locked.run.terminal_reason,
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
            pending_input_id=None,
            pending_input_version=None,
            pending_action_id=None,
            pending_action_version=None,
        )
        await self._append_boundary_event(
            locked,
            event_type=AgentRunEventType.RUN_MANUAL_REPAIR.value,
            node="runtime",
            payload={
                "status": AgentRunStatus.MANUAL_REPAIR.value,
                "revision": run.state_version,
                "attempt_count": lease.attempt_count,
                "recovery_count": run.recovery_count,
                "error_code": error_code,
                "terminal_reason": terminal_reason,
            },
        )
        await self._append_notification_for_boundary(
            locked,
            outcome=AgentAttemptOutcome.MANUAL_REPAIR,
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
            error_code=run.error_code,
            terminal_reason=run.terminal_reason,
        )

    async def append_manual_repair_summary(
        self,
        *,
        workspace_id: str,
        run_id: str,
        summary: str,
    ) -> bool:
        """Persist the automatic terminal explanation exactly once.

        The LLM call is deliberately made after the manual-repair settlement
        transaction has closed. This method then re-enters through the normal
        Run -> Supervision -> Lease -> Session lock order and publishes the
        assistant message together with a replayable stream event.
        """

        response = summary.strip()
        if not response:
            raise AgentRunLeaseIntegrityError(
                "manual-repair summary requires a non-empty response"
            )
        run = await self._session.scalar(
            select(AgentRun)
            .where(
                AgentRun.workspace_id == workspace_id,
                AgentRun.run_id == run_id,
            )
            .with_for_update()
        )
        if run is None or run.status != AgentRunStatus.MANUAL_REPAIR.value:
            return False
        supervision = await self._lock_supervision(run)
        if supervision.status != AgentSupervisionStatus.MANUAL_REPAIR.value:
            return False
        lease = await self._lock_lease_row(run)
        database_now = await self._database_now()
        locked = _LockedRunLease(
            run=run,
            supervision=supervision,
            lease=lease,
            database_now=database_now,
        )
        projection_session = await self._lock_projection_session(run)
        idempotency_key = f"run:{run.run_id}:manual-repair-summary"
        existing = await self._session.scalar(
            select(AgentMessage)
            .where(
                AgentMessage.workspace_id == run.workspace_id,
                AgentMessage.session_id == run.session_id,
                AgentMessage.idempotency_key == idempotency_key,
            )
            .with_for_update()
        )
        if existing is not None:
            return True

        from artifex.agent.events import agent_message_content_hash

        projection_session.message_sequence += 1
        projection_session.updated_at = database_now
        content = {"text": response}
        message = AgentMessage(
            message_id=_new_agent_id("agmsg"),
            workspace_id=run.workspace_id,
            session_id=run.session_id,
            run_id=run.run_id,
            sequence=projection_session.message_sequence,
            role=AgentMessageRole.ASSISTANT.value,
            message_type=AgentMessageType.ASSISTANT_MESSAGE.value,
            content_schema_version=_MESSAGE_SCHEMA_VERSION,
            content=content,
            content_hash=agent_message_content_hash(
                schema_version=_MESSAGE_SCHEMA_VERSION,
                content=content,
            ),
            actor_type=None,
            actor_id=None,
            pending_input_id=None,
            idempotency_key=idempotency_key,
            request_id=None,
            created_at=database_now,
        )
        self._session.add(message)
        run.state_version += 1
        run.updated_at = database_now
        await self._append_boundary_event(
            locked,
            event_type=AgentRunEventType.RUN_MANUAL_REPAIR_SUMMARY.value,
            node="manual_repair_summary",
            payload={
                "status": AgentRunStatus.MANUAL_REPAIR.value,
                "revision": run.state_version,
                "attempt_count": lease.attempt_count,
                "recovery_count": run.recovery_count,
                "error_code": run.error_code,
                "terminal_reason": run.terminal_reason,
                "message_id": message.message_id,
                "content_hash": message.content_hash,
            },
        )
        return True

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
        database_clock = _DB_NOW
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
        locked = _LockedRunLease(
            run=run,
            supervision=supervision,
            lease=lease,
            database_now=database_now,
        )
        if run.status != AgentRunStatus.CANCELLING.value:
            await self._append_boundary_event(
                locked,
                event_type=AgentRunEventType.RUN_STARTED.value,
                node="runtime",
                payload={
                    "status": AgentRunStatus.RUNNING.value,
                    "revision": run.state_version,
                    "attempt_count": lease.attempt_count,
                    "recovered": recovering,
                    "reclaimed": reclaimed,
                    "recovery_count": run.recovery_count,
                },
            )

        return _build_lease_claim(locked, reclaimed=reclaimed)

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
        database_now = await self._session.scalar(select(_DB_NOW))
        if not isinstance(database_now, datetime):
            raise AgentRunLeaseIntegrityError("Database did not return its clock")
        return database_now

    async def _project_attempt_boundary(
        self,
        locked: _LockedRunLease,
        *,
        outcome: AgentAttemptOutcome,
        attempt_count: int,
        pending_input: Mapping[str, Any] | None,
        pending_action: Mapping[str, Any] | None,
        checkpoint_head_version: int | None,
        final_response: str | None,
        invalidated_action_ids: tuple[str, ...] = (),
    ) -> None:
        """Persist the user-visible boundary under the settlement row locks.

        Message and Event projection is deliberately inside the same worker
        transaction as Run/Supervision settlement. A crash can therefore
        expose either the complete durable boundary or none of it.
        """

        if outcome is AgentAttemptOutcome.WAITING_INPUT:
            if pending_input is None or checkpoint_head_version is None:
                raise AgentRunLeaseIntegrityError(
                    "waiting_input boundary is missing its durable projection"
                )
            await self._append_input_request_boundary(
                locked,
                pending_input=pending_input,
                checkpoint_head_version=checkpoint_head_version,
            )
            return
        if outcome is AgentAttemptOutcome.WAITING_DECISION:
            if pending_action is None or checkpoint_head_version is None:
                raise AgentRunLeaseIntegrityError(
                    "waiting_decision boundary is missing its durable projection"
                )
            await self._append_action_request_boundary(
                locked,
                pending_action=pending_action,
                checkpoint_head_version=checkpoint_head_version,
            )
            return
        if outcome is AgentAttemptOutcome.COMPLETED:
            if final_response is None:
                raise AgentRunLeaseIntegrityError(
                    "completed boundary is missing its assistant response"
                )
            await self._append_completed_boundary(
                locked,
                attempt_count=attempt_count,
                final_response=final_response,
                checkpoint_head_version=checkpoint_head_version,
            )
            return

        event_type_by_outcome = {
            AgentAttemptOutcome.RETRY: AgentRunEventType.RUN_RETRY_SCHEDULED,
            AgentAttemptOutcome.FAILED: AgentRunEventType.RUN_FAILED,
            AgentAttemptOutcome.PAUSED: AgentRunEventType.RUN_PAUSED,
            AgentAttemptOutcome.CANCELLED: AgentRunEventType.RUN_CANCELLED,
            AgentAttemptOutcome.MANUAL_REPAIR: AgentRunEventType.RUN_MANUAL_REPAIR,
        }
        payload: dict[str, Any] = {
            "status": locked.run.status,
            "revision": locked.run.state_version,
            "attempt_count": attempt_count,
            "recovery_count": locked.run.recovery_count,
        }
        if locked.run.next_attempt_at is not None:
            payload["retry_at"] = locked.run.next_attempt_at.isoformat()
        if locked.run.error_code is not None:
            payload["error_code"] = locked.run.error_code
        if locked.run.terminal_reason is not None:
            payload["terminal_reason"] = locked.run.terminal_reason
        if invalidated_action_ids:
            payload["invalidated_action_ids"] = list(invalidated_action_ids)
        await self._append_boundary_event(
            locked,
            event_type=event_type_by_outcome[outcome].value,
            node="runtime",
            payload=payload,
        )

    async def _append_notification_for_boundary(
        self,
        locked: _LockedRunLease,
        *,
        outcome: AgentAttemptOutcome,
    ) -> None:
        mapping = {
            AgentAttemptOutcome.WAITING_INPUT: (
                AgentNotificationKind.WAITING_INPUT,
                "waiting_input",
                "Agent 需要你的回答",
                "运行已暂停，等待你补充信息。",
            ),
            AgentAttemptOutcome.WAITING_DECISION: (
                AgentNotificationKind.WAITING_APPROVAL,
                "waiting_approval",
                "Agent 等待审批",
                "运行已暂停，等待你确认下一步操作。",
            ),
            AgentAttemptOutcome.COMPLETED: (
                AgentNotificationKind.COMPLETED,
                "completed",
                "Agent 运行完成",
                "运行已完成，可以查看结果。",
            ),
            AgentAttemptOutcome.FAILED: (
                AgentNotificationKind.FAILED,
                "failed",
                "Agent 运行失败",
                "运行未能完成，请查看故障详情。",
            ),
            AgentAttemptOutcome.MANUAL_REPAIR: (
                AgentNotificationKind.FAILED,
                "failed",
                "Agent 需要人工处理",
                "运行无法自动恢复，请查看诊断信息。",
            ),
        }
        entry = mapping.get(outcome)
        if entry is None:
            return
        kind, preference_key, title, body = entry
        preference = await self._session.scalar(
            select(AgentWorkbenchPreference).where(
                AgentWorkbenchPreference.workspace_id == locked.run.workspace_id,
                AgentWorkbenchPreference.actor_type
                == locked.run.created_by_actor_type,
                AgentWorkbenchPreference.actor_id == locked.run.created_by_actor_id,
            )
        )
        if preference is not None:
            enabled = preference.notifications.get(preference_key, True)
            if not isinstance(enabled, bool) or not enabled:
                return
        self._session.add(
            AgentNotification(
                notification_id=f"agnot_{uuid4().hex}",
                workspace_id=locked.run.workspace_id,
                run_id=locked.run.run_id,
                session_id=locked.run.session_id,
                actor_type=locked.run.created_by_actor_type,
                actor_id=locked.run.created_by_actor_id,
                kind=kind.value,
                source_event_sequence=locked.run.event_sequence,
                title=title,
                body=body,
                created_at=locked.database_now,
            )
        )

    async def _append_action_request_boundary(
        self,
        locked: _LockedRunLease,
        *,
        pending_action: Mapping[str, Any],
        checkpoint_head_version: int,
    ) -> None:
        from artifex.agent.contracts import AgentPendingAction
        from artifex.agent.digest import action_digest
        from artifex.agent.contracts import ActionDigestPayload

        run = locked.run
        supervision = locked.supervision
        if (
            run.checkpoint_head_version != checkpoint_head_version
            or supervision.pending_action_id is None
            or supervision.pending_action_version is None
        ):
            raise AgentRunLeaseIntegrityError(
                "waiting_decision boundary does not match the checkpoint"
            )
        try:
            pending = AgentPendingAction.model_validate(pending_action)
        except ValueError as error:
            raise AgentRunLeaseIntegrityError(
                "waiting_decision projection violates the Action contract"
            ) from error
        action = await self._session.scalar(
            select(AgentActionRequest)
            .where(
                AgentActionRequest.workspace_id == run.workspace_id,
                AgentActionRequest.run_id == run.run_id,
                AgentActionRequest.action_id == pending.action_id,
            )
            .with_for_update()
        )
        if action is None:
            raise AgentRunLeaseIntegrityError(
                "waiting_decision projection has no persisted ActionRequest"
            )
        try:
            payload = ActionDigestPayload.model_validate(action.action_payload)
        except ValueError as error:
            raise AgentRunLeaseIntegrityError(
                "persisted ActionRequest payload is invalid"
            ) from error
        if (
            action_digest(payload) != action.action_digest
            or action.action_id != pending.action_id
            or action.action_version != pending.action_version
            or action.action_digest != pending.action_digest
            or action.input_digest != pending.input_digest
            or action.status != AgentActionStatus.WAITING_DECISION.value
            or supervision.pending_action_id != pending.action_id
            or supervision.pending_action_version != pending.action_version
        ):
            raise AgentRunLeaseIntegrityError(
                "waiting_decision projection differs from its ActionRequest"
            )
        await self._append_boundary_event(
            locked,
            event_type=AgentRunEventType.RUN_ACTION_REQUESTED.value,
            node="wait_decision",
            payload={
                "status": AgentRunStatus.WAITING_DECISION.value,
                "revision": run.state_version,
                "action_id": pending.action_id,
                "action_version": pending.action_version,
                "action_digest": pending.action_digest,
                "tool_name": pending.tool_name,
                "tool_version": pending.tool_version,
                "risk_level": int(pending.risk_level),
                "summary": pending.summary,
                "checkpoint_version": checkpoint_head_version,
            },
        )

    async def _append_input_request_boundary(
        self,
        locked: _LockedRunLease,
        *,
        pending_input: Mapping[str, Any],
        checkpoint_head_version: int,
    ) -> None:
        from artifex.agent.contracts import AgentInputRequest
        from artifex.agent.events import agent_message_content_hash

        run = locked.run
        supervision = locked.supervision
        if (
            run.checkpoint_head_version != checkpoint_head_version
            or supervision.pending_input_id is None
            or supervision.pending_input_version is None
        ):
            raise AgentRunLeaseIntegrityError(
                "waiting_input boundary does not match the authoritative checkpoint"
            )
        try:
            request = AgentInputRequest.model_validate(pending_input)
        except ValueError as error:
            raise AgentRunLeaseIntegrityError(
                "waiting_input projection violates the Agent input contract"
            ) from error
        content = request.model_dump(mode="json")
        content["checkpoint_version"] = checkpoint_head_version
        if (
            content.get("pending_input_id") != supervision.pending_input_id
            or content.get("pending_input_version") != supervision.pending_input_version
        ):
            raise AgentRunLeaseIntegrityError(
                "waiting_input projection identity does not match supervision"
            )
        questions = content.get("questions")
        if not isinstance(questions, list) or not questions:
            raise AgentRunLeaseIntegrityError(
                "waiting_input projection requires at least one question"
            )

        session = await self._lock_projection_session(run)
        session.message_sequence += 1
        session.updated_at = locked.database_now
        message = AgentMessage(
            message_id=_new_agent_id("agmsg"),
            workspace_id=run.workspace_id,
            session_id=run.session_id,
            run_id=run.run_id,
            sequence=session.message_sequence,
            role=AgentMessageRole.ASSISTANT.value,
            message_type=AgentMessageType.INPUT_REQUEST.value,
            content_schema_version=_MESSAGE_SCHEMA_VERSION,
            content=content,
            content_hash=agent_message_content_hash(
                schema_version=_MESSAGE_SCHEMA_VERSION,
                content=content,
            ),
            actor_type=None,
            actor_id=None,
            pending_input_id=supervision.pending_input_id,
            idempotency_key=(
                f"run:{run.run_id}:input:{supervision.pending_input_id}:request"
            ),
            request_id=None,
            created_at=locked.database_now,
        )
        self._session.add(message)
        await self._append_boundary_event(
            locked,
            event_type=AgentRunEventType.RUN_INPUT_REQUESTED.value,
            node="wait_input",
            payload={
                "status": AgentRunStatus.WAITING_INPUT.value,
                "revision": run.state_version,
                "pending_input_id": supervision.pending_input_id,
                "pending_input_version": supervision.pending_input_version,
                "checkpoint_version": checkpoint_head_version,
                "question_count": len(questions),
                "message_id": message.message_id,
                "content_hash": message.content_hash,
            },
        )

    async def _append_completed_boundary(
        self,
        locked: _LockedRunLease,
        *,
        attempt_count: int,
        final_response: str,
        checkpoint_head_version: int | None,
    ) -> None:
        from artifex.agent.events import agent_message_content_hash

        response = final_response.strip()
        if not response:
            raise AgentRunLeaseIntegrityError(
                "completed Agent boundary requires a non-empty response"
            )
        run = locked.run
        if run.checkpoint_head_version != checkpoint_head_version:
            raise AgentRunLeaseIntegrityError(
                "completed boundary does not match the authoritative checkpoint"
            )
        session = await self._lock_projection_session(run)
        session.message_sequence += 1
        session.updated_at = locked.database_now
        content = {"text": response}
        message = AgentMessage(
            message_id=_new_agent_id("agmsg"),
            workspace_id=run.workspace_id,
            session_id=run.session_id,
            run_id=run.run_id,
            sequence=session.message_sequence,
            role=AgentMessageRole.ASSISTANT.value,
            message_type=AgentMessageType.ASSISTANT_MESSAGE.value,
            content_schema_version=_MESSAGE_SCHEMA_VERSION,
            content=content,
            content_hash=agent_message_content_hash(
                schema_version=_MESSAGE_SCHEMA_VERSION,
                content=content,
            ),
            actor_type=None,
            actor_id=None,
            pending_input_id=None,
            idempotency_key=f"run:{run.run_id}:attempt:{attempt_count}:assistant",
            request_id=None,
            created_at=locked.database_now,
        )
        self._session.add(message)
        await self._append_boundary_event(
            locked,
            event_type=AgentRunEventType.RUN_COMPLETED.value,
            node="plan",
            payload={
                "status": AgentRunStatus.COMPLETED.value,
                "revision": run.state_version,
                "message_id": message.message_id,
                "content_hash": message.content_hash,
                "checkpoint_version": checkpoint_head_version,
            },
        )

    async def _lock_projection_session(self, run: AgentRun) -> AgentSession:
        session = await self._session.scalar(
            select(AgentSession)
            .where(
                AgentSession.workspace_id == run.workspace_id,
                AgentSession.session_id == run.session_id,
            )
            .with_for_update()
        )
        if session is None:
            raise AgentRunLeaseIntegrityError(f"Run {run.run_id} has no Agent Session")
        return session

    async def _append_boundary_event(
        self,
        locked: _LockedRunLease,
        *,
        event_type: str,
        node: str | None,
        payload: dict[str, Any],
    ) -> None:
        from artifex.agent.events import agent_run_event_hash

        run = locked.run
        supervision = locked.supervision
        run.event_sequence += 1
        event_id = _new_agent_id("agevt")
        event_hash = agent_run_event_hash(
            event_id=event_id,
            workspace_id=run.workspace_id,
            run_id=run.run_id,
            session_id=run.session_id,
            supervision_session_id=supervision.supervision_session_id,
            sequence=run.event_sequence,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type=event_type,
            actor_type="system",
            actor_id="agent-runtime",
            node=node,
            request_id=None,
            payload=payload,
            previous_event_hash=run.last_event_hash,
            occurred_at=locked.database_now,
        )
        self._session.add(
            AgentRunEvent(
                event_id=event_id,
                workspace_id=run.workspace_id,
                run_id=run.run_id,
                session_id=run.session_id,
                supervision_session_id=supervision.supervision_session_id,
                sequence=run.event_sequence,
                schema_version=_EVENT_SCHEMA_VERSION,
                event_type=event_type,
                actor_type="system",
                actor_id="agent-runtime",
                node=node,
                request_id=None,
                payload=payload,
                previous_event_hash=run.last_event_hash,
                event_hash=event_hash,
                occurred_at=locked.database_now,
            )
        )
        run.last_event_hash = event_hash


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
    pending_input_id: str | None,
    pending_input_version: int | None,
    pending_input: Mapping[str, Any] | None,
    pending_action_id: str | None,
    pending_action_version: int | None,
    pending_action: Mapping[str, Any] | None,
    checkpoint_head_version: int | None,
    final_response: str | None,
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
    pending_pair_is_complete = (
        pending_input_id is not None and pending_input_version is not None
    )
    if (pending_input_id is None) != (pending_input_version is None):
        raise ValueError("Agent pending input ID and version must be set together")
    if outcome is AgentAttemptOutcome.WAITING_INPUT:
        if not pending_pair_is_complete:
            raise ValueError("Agent waiting_input settlement requires pending input")
        if not pending_input_id or len(pending_input_id) > 64:
            raise ValueError("Agent pending_input_id must contain 1..64 characters")
        if pending_input_version is None or pending_input_version < 1:
            raise ValueError("Agent pending_input_version must be positive")
        if error_code is not None or terminal_reason is not None:
            raise ValueError(
                "Agent waiting_input settlement cannot set terminal metadata"
            )
        if pending_input is None:
            raise ValueError(
                "Agent waiting_input settlement requires its input request"
            )
        if checkpoint_head_version is None or checkpoint_head_version < 1:
            raise ValueError(
                "Agent waiting_input settlement requires checkpoint_head_version"
            )
        if final_response is not None:
            raise ValueError("Agent waiting_input settlement cannot set final_response")
    elif pending_pair_is_complete:
        raise ValueError("Only waiting_input settlement accepts pending input")
    elif pending_input is not None:
        raise ValueError("Only waiting_input settlement accepts pending input")

    pending_action_pair = (
        pending_action_id is not None and pending_action_version is not None
    )
    if (pending_action_id is None) != (pending_action_version is None):
        raise ValueError("Agent pending Action ID and version must be set together")
    if outcome is AgentAttemptOutcome.WAITING_DECISION:
        if not pending_action_pair or pending_action is None:
            raise ValueError(
                "Agent waiting_decision settlement requires pending Action"
            )
        if not pending_action_id or len(pending_action_id) > 64:
            raise ValueError("Agent pending_action_id must contain 1..64 characters")
        if pending_action_version is None or pending_action_version < 1:
            raise ValueError("Agent pending_action_version must be positive")
        if error_code is not None or terminal_reason is not None:
            raise ValueError(
                "Agent waiting_decision settlement cannot set terminal metadata"
            )
        if checkpoint_head_version is None or checkpoint_head_version < 1:
            raise ValueError(
                "Agent waiting_decision settlement requires checkpoint_head_version"
            )
        if final_response is not None:
            raise ValueError(
                "Agent waiting_decision settlement cannot set final_response"
            )
    elif pending_action_pair or pending_action is not None:
        raise ValueError("Only waiting_decision settlement accepts pending Action")

    if pending_input is not None and pending_action is not None:
        raise ValueError("Agent settlement accepts one pending boundary")

    if outcome is AgentAttemptOutcome.COMPLETED:
        if final_response is None or not final_response.strip():
            raise ValueError("Agent completed settlement requires final_response")
        if checkpoint_head_version is None or checkpoint_head_version < 1:
            raise ValueError(
                "Agent completed settlement requires checkpoint_head_version"
            )
    elif final_response is not None:
        raise ValueError("Only completed settlement accepts final_response")
    if checkpoint_head_version is not None and checkpoint_head_version < 1:
        raise ValueError("Agent checkpoint_head_version must be positive")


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


def _pending_input_identity(
    pending_input: Mapping[str, Any] | None,
    *,
    pending_input_id: str | None,
    pending_input_version: int | None,
) -> tuple[str | None, int | None]:
    if pending_input is None:
        return pending_input_id, pending_input_version
    mapped_id = pending_input.get("pending_input_id")
    mapped_version = pending_input.get("pending_input_version")
    if not isinstance(mapped_id, str) or not isinstance(mapped_version, int):
        raise ValueError("Agent pending_input requires string ID and integer version")
    if pending_input_id is not None and pending_input_id != mapped_id:
        raise ValueError("Agent pending input ID bindings do not match")
    if pending_input_version is not None and pending_input_version != mapped_version:
        raise ValueError("Agent pending input version bindings do not match")
    return mapped_id, mapped_version


def _pending_action_identity(
    pending_action: Mapping[str, Any] | None,
) -> tuple[str | None, int | None]:
    if pending_action is None:
        return None, None
    action_id = pending_action.get("action_id")
    action_version = pending_action.get("action_version")
    if (
        not isinstance(action_id, str)
        or not action_id
        or isinstance(action_version, bool)
        or not isinstance(action_version, int)
    ):
        raise ValueError("Agent pending Action requires string ID and integer version")
    return action_id, action_version


def _new_agent_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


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
    pending_input_id: str | None,
    pending_input_version: int | None,
    pending_action_id: str | None,
    pending_action_version: int | None,
) -> None:
    run = locked.run
    supervision = locked.supervision
    run.budget_state = dict(budget_state)
    run.state_version = int(run.state_version or 0) + 1
    run.updated_at = locked.database_now
    supervision.updated_at = locked.database_now
    supervision.pending_input_id = None
    supervision.pending_input_version = None
    supervision.pending_action_id = None
    supervision.pending_action_version = None

    if outcome is AgentAttemptOutcome.WAITING_INPUT:
        if (
            pending_input_id is None
            or pending_input_version is None
            or run.checkpoint_head_version is None
        ):
            raise AgentRunLeaseIntegrityError(
                "waiting_input settlement requires a published checkpoint head"
            )
        run.status = AgentRunStatus.WAITING_INPUT.value
        run.next_attempt_at = None
        run.error_code = None
        run.terminal_reason = None
        run.finished_at = None
        supervision.status = AgentSupervisionStatus.WAITING_INPUT.value
        supervision.pending_input_id = pending_input_id
        supervision.pending_input_version = pending_input_version
        supervision.closed_at = None
        return

    if outcome is AgentAttemptOutcome.WAITING_DECISION:
        if (
            pending_action_id is None
            or pending_action_version is None
            or run.checkpoint_head_version is None
        ):
            raise AgentRunLeaseIntegrityError(
                "waiting_decision settlement requires a published checkpoint head"
            )
        run.status = AgentRunStatus.WAITING_DECISION.value
        run.next_attempt_at = None
        run.error_code = None
        run.terminal_reason = None
        run.finished_at = None
        supervision.status = AgentSupervisionStatus.WAITING_DECISION.value
        supervision.pending_action_id = pending_action_id
        supervision.pending_action_version = pending_action_version
        supervision.closed_at = None
        return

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
        budget_state=dict(locked.run.budget_state),
        status=AgentRunStatus(locked.run.status),
        checkpoint_head=checkpoint_head,
        supervision_status=AgentSupervisionStatus(locked.supervision.status),
    )


__all__ = [
    "AgentControlRepository",
    "AgentAttemptOutcome",
    "AgentSessionRunRollup",
    "AgentAttemptSettlementResult",
    "AgentRunLeaseIntegrityError",
    "AgentRunLeaseRepository",
    "AgentRunSettlementConflictError",
    "AgentWorkspaceEventStreamBounds",
    "AgentWorkspaceEventRecord",
    "CheckpointHead",
    "RunLeaseClaim",
    "RunWakeupClassification",
    "RunWakeupDisposition",
]
