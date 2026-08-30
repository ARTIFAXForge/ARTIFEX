"""Fenced Agent Run worker and recovery-sweep skeleton.

This module owns coordination only.  ``GraphAttemptRunner`` must persist graph
state through fencing-aware ports and return only after the attempt has reached
a durable boundary.  No SQLAlchemy session is retained while it is running.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
import os
import socket
from typing import Any, Protocol
from uuid import uuid4

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.agent.failure_summary import (
    AgentFailureSummaryContext,
    AgentFailureSummaryGenerator,
    DeterministicAgentFailureSummaryGenerator,
    deterministic_failure_summary,
)
from artifex.agent.terminal import (
    TerminalTransitionError,
    resolve_terminal_state,
    validate_terminal_transition,
)
from artifex.core.async_wait import wait_for_event
from artifex.core.retry import capped_exponential_backoff
from artifex.models.agent import AgentRunStatus, AgentSupervisionStatus
from artifex.models.outbox import OutboxEvent, OutboxEventType
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.agent import (
    AgentAttemptOutcome,
    AgentAttemptSettlementResult,
    AgentRunLeaseRepository,
    RunLeaseClaim,
    RunWakeupClassification,
    RunWakeupDisposition,
)
from artifex.storage.postgres.outbox import OutboxEventClaim, OutboxRepository
from artifex.storage.postgres.workspace_scope import (
    set_workspace_scope,
    set_workspace_scope_bypass,
)


class AgentRunRuntimeRepository(Protocol):
    """Worker-facing Run lease port implemented by PostgreSQL persistence."""

    async def claim_runnable_run(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        lease_duration: timedelta,
        max_recoveries: int,
    ) -> RunLeaseClaim | None: ...

    async def claim_recoverable_run(
        self,
        *,
        worker_id: str,
        lease_duration: timedelta,
        max_recoveries: int,
    ) -> RunLeaseClaim | None: ...

    async def claim_next_manual_repair_without_summary(
        self,
    ) -> AgentAttemptSettlementResult | None: ...

    async def settle_next_exhausted_recovery(
        self,
        *,
        max_recoveries: int,
    ) -> AgentAttemptSettlementResult | None: ...

    async def classify_wakeup_run(
        self,
        *,
        workspace_id: str,
        run_id: str,
        max_recoveries: int,
    ) -> RunWakeupClassification: ...

    async def validate_run_lease(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        attempt_count: int,
    ) -> RunLeaseClaim | None: ...

    async def renew_run_lease(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        attempt_count: int,
        lease_duration: timedelta,
    ) -> bool: ...

    async def release_run_lease(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        attempt_count: int,
    ) -> bool: ...

    async def settle_run_attempt(
        self,
        *,
        workspace_id: str,
        run_id: str,
        worker_id: str,
        attempt_count: int,
        outcome: AgentAttemptOutcome,
        budget_state: Mapping[str, Any],
        retry_at: datetime | None,
        error_code: str | None,
        terminal_reason: str | None,
        pending_input: Mapping[str, Any] | None,
        pending_action: Mapping[str, Any] | None,
        checkpoint_head_version: int | None,
        final_response: str | None,
        max_recoveries: int,
    ) -> AgentAttemptSettlementResult | None: ...

    async def settle_exhausted_recovery(
        self,
        *,
        workspace_id: str,
        run_id: str,
        max_recoveries: int,
    ) -> AgentAttemptSettlementResult | None: ...

    async def append_manual_repair_summary(
        self,
        *,
        workspace_id: str,
        run_id: str,
        summary: str,
    ) -> bool: ...


class AttemptOutcomeStatus(StrEnum):
    """Durable boundary reached by one fenced graph attempt."""

    COMPLETED = "completed"
    WAITING = "waiting"
    FAILED = "failed"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    RETRY = "retry"


@dataclass(frozen=True, slots=True)
class AttemptOutcome:
    """Detached graph result for the future fenced settlement transaction."""

    status: AttemptOutcomeStatus
    state: Mapping[str, object] = field(default_factory=dict)
    budget: Mapping[str, object] = field(default_factory=dict)
    error: str | None = None
    pending_input: Mapping[str, object] | None = None
    pending_action: Mapping[str, object] | None = None
    checkpoint_head_version: int | None = None
    final_response: str | None = None


class GraphAttemptRunner(Protocol):
    """Run one already-fenced graph attempt without retaining a DB session."""

    async def run_attempt(self, claim: RunLeaseClaim) -> AttemptOutcome: ...


AgentRunRuntimeRepositoryFactory = Callable[[AsyncSession], AgentRunRuntimeRepository]
OutboxRepositoryFactory = Callable[[AsyncSession], OutboxRepository]
Sleep = Callable[[float], Awaitable[None]]

_AGENT_WAKEUP_EVENT_TYPES = (OutboxEventType.AGENT_RUN_WAKEUP,)
_AGENT_RUN_AGGREGATE_TYPE = "agent_run"


class InvalidAgentRunWakeupError(ValueError):
    """A claimed wakeup cannot safely identify one Agent Run."""


class AgentRunCancellationRequestedError(RuntimeError):
    """The control plane cancelled a Run after this attempt was claimed."""


class AgentRunLeaseLostError(RuntimeError):
    """The current attempt lost fencing authority and was cancelled."""


class AgentWakeupHandoffError(RuntimeError):
    """The Outbox-to-RunLease handoff violated its exact-owner contract."""


class AgentWorker:
    """Consume Agent wakeups and recover due Runs under fenced leases.

    Outbox ownership is committed before handoff.  A second short transaction
    verifies that exact Outbox attempt, claims the Run lease, and acknowledges
    the wakeup atomically.  The graph is started only after that transaction is
    closed.  Recovery claims and heartbeat renewals also use independent short
    sessions.
    """

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        graph_runner: GraphAttemptRunner,
        *,
        runtime_repository_factory: AgentRunRuntimeRepositoryFactory = (
            AgentRunLeaseRepository
        ),
        outbox_repository_factory: OutboxRepositoryFactory = OutboxRepository,
        worker_id: str | None = None,
        poll_interval: float = 1.0,
        recovery_interval: float = 30.0,
        outbox_lease_duration: timedelta = timedelta(seconds=30),
        run_lease_duration: timedelta = timedelta(seconds=90),
        heartbeat_interval: float = 30.0,
        heartbeat_renewal_timeout: float | None = None,
        max_recoveries: int = 10,
        retry_base_seconds: float = 2.0,
        retry_max_seconds: float = 60.0,
        failure_summary_generator: AgentFailureSummaryGenerator | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if poll_interval <= 0:
            raise ValueError("Agent worker poll interval must be positive")
        if recovery_interval <= 0:
            raise ValueError("Agent recovery interval must be positive")
        if outbox_lease_duration <= timedelta(0):
            raise ValueError("Agent Outbox lease duration must be positive")
        if run_lease_duration <= timedelta(0):
            raise ValueError("Agent Run lease duration must be positive")
        if heartbeat_interval <= 0:
            raise ValueError("Agent heartbeat interval must be positive")
        if heartbeat_interval >= run_lease_duration.total_seconds():
            raise ValueError("Agent heartbeat interval must be shorter than its lease")
        lease_seconds = run_lease_duration.total_seconds()
        if heartbeat_renewal_timeout is None:
            heartbeat_renewal_timeout = min(
                heartbeat_interval,
                (lease_seconds - heartbeat_interval) / 2,
            )
        if heartbeat_renewal_timeout <= 0:
            raise ValueError("Agent heartbeat renewal timeout must be positive")
        if heartbeat_interval + heartbeat_renewal_timeout >= lease_seconds:
            raise ValueError(
                "Agent heartbeat interval plus renewal timeout must be shorter "
                "than its lease"
            )
        if max_recoveries < 1:
            raise ValueError("Agent max recoveries must be positive")
        if retry_base_seconds <= 0 or retry_max_seconds < retry_base_seconds:
            raise ValueError("Agent retry delays require 0 < base <= maximum")

        self._session_factory = session_factory
        self._graph_runner = graph_runner
        self._runtime_repository_factory = runtime_repository_factory
        self._outbox_repository_factory = outbox_repository_factory
        self._worker_id = worker_id or (
            f"{socket.gethostname()}:{os.getpid()}:agent:{uuid4().hex[:8]}"
        )
        self._poll_interval = poll_interval
        self._recovery_interval = recovery_interval
        self._outbox_lease_duration = outbox_lease_duration
        self._run_lease_duration = run_lease_duration
        self._heartbeat_interval = heartbeat_interval
        self._heartbeat_renewal_timeout = heartbeat_renewal_timeout
        self._max_recoveries = max_recoveries
        self._retry_base_seconds = retry_base_seconds
        self._retry_max_seconds = retry_max_seconds
        self._failure_summary_generator = (
            failure_summary_generator
            or DeterministicAgentFailureSummaryGenerator()
        )
        self._sleep = sleep
        self._stop_event = asyncio.Event()

    def stop(self) -> None:
        self._stop_event.set()

    async def probe_run_lease_readiness(self) -> bool:
        """Prove migration 0031 is queryable before readiness is published."""

        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            repository = self._runtime_repository_factory(session)
            probe = getattr(repository, "probe_schema_readiness", None)
            if not callable(probe):
                await session.rollback()
                return False
            try:
                ready = await probe()
                await session.rollback()
                return ready is True
            except BaseException:
                await session.rollback()
                raise

    async def run(self) -> None:
        """Run wakeup consumption and the periodic recovery sweep together."""

        logger.info("Agent worker started: worker_id={}", self._worker_id)
        try:
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(
                    self._wakeup_loop(),
                    name=f"artifex-agent-wakeup:{self._worker_id}",
                )
                tasks.create_task(
                    self._recovery_loop(),
                    name=f"artifex-agent-recovery:{self._worker_id}",
                )
        finally:
            logger.info("Agent worker stopped: worker_id={}", self._worker_id)

    async def run_once(self) -> bool:
        """Consume at most one wakeup and, after handoff, run its graph attempt."""

        outbox_claim = await self._claim_wakeup()
        if outbox_claim is None:
            return False

        try:
            run_id = _validate_wakeup(outbox_claim)
        except InvalidAgentRunWakeupError as error:
            await self._fail_outbox_claim(outbox_claim, error)
            return True

        try:
            run_claim, wakeup_consumed, manual_repair = await self._handoff_wakeup(
                outbox_claim,
                run_id=run_id,
            )
        except BaseException:
            await self._best_effort_outbox_release(outbox_claim)
            raise
        if manual_repair is not None:
            await self._publish_manual_repair_summary(
                manual_repair,
                error_code=(
                    manual_repair.error_code or "AGENT_RUN_RECOVERY_EXHAUSTED"
                ),
                terminal_reason=(
                    manual_repair.terminal_reason or "recovery_limit_exceeded"
                ),
            )
        if run_claim is None:
            return wakeup_consumed

        await self._execute_claim(run_claim)
        return True

    async def recover_once(self) -> bool:
        """Reconcile or run at most one due Run with no active lease owner."""

        terminal_summary: AgentAttemptSettlementResult | None = None
        claim: RunLeaseClaim | None = None
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            repository = self._runtime_repository_factory(session)
            try:
                terminal_summary = await repository.settle_next_exhausted_recovery(
                    max_recoveries=self._max_recoveries,
                )
                if terminal_summary is None:
                    terminal_summary = (
                        await repository.claim_next_manual_repair_without_summary()
                    )
                if terminal_summary is not None:
                    await session.commit()
                else:
                    claim = await repository.claim_recoverable_run(
                        worker_id=self._worker_id,
                        lease_duration=self._run_lease_duration,
                        max_recoveries=self._max_recoveries,
                    )
                    if claim is None:
                        await session.rollback()
                    else:
                        self._validate_owned_run_claim(claim)
                        await session.commit()
            except BaseException:
                await session.rollback()
                raise

        if terminal_summary is not None:
            await self._publish_manual_repair_summary(
                terminal_summary,
                error_code=(
                    terminal_summary.error_code or "AGENT_RUN_RECOVERY_EXHAUSTED"
                ),
                terminal_reason=(
                    terminal_summary.terminal_reason or "recovery_limit_exceeded"
                ),
            )
            return True
        if claim is None:
            return False
        await self._execute_claim(claim)
        return True

    async def _wakeup_loop(self) -> None:
        while not self._stop_event.is_set():
            processed = False
            try:
                processed = await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Agent wakeup iteration failed")
            if not processed:
                await wait_for_event(
                    self._stop_event,
                    timeout=self._poll_interval,
                )

    async def _recovery_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.recover_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Agent recovery sweep failed")
            await wait_for_event(
                self._stop_event,
                timeout=self._recovery_interval,
            )

    async def _claim_wakeup(self) -> OutboxEventClaim | None:
        async with self._session_factory() as session:
            set_workspace_scope_bypass(session)
            repository = self._outbox_repository_factory(session)
            try:
                claim = await repository.claim_next_event_with_lease(
                    event_types=_AGENT_WAKEUP_EVENT_TYPES,
                    worker_id=self._worker_id,
                    lease_duration=self._outbox_lease_duration,
                    now=datetime.now(UTC),
                    # Agent wakeups are state hints, not a per-aggregate event
                    # log. A stale oldest event must not poison the shared
                    # Outbox queue; exact Run fencing supplies ordering.
                    enforce_aggregate_order=False,
                )
                if claim is None:
                    await session.rollback()
                    return None
                await session.commit()
                return claim
            except BaseException:
                await session.rollback()
                raise

    async def _handoff_wakeup(
        self,
        outbox_claim: OutboxEventClaim,
        *,
        run_id: str,
    ) -> tuple[
        RunLeaseClaim | None,
        bool,
        AgentAttemptSettlementResult | None,
    ]:
        """Atomically claim the Run lease and exact-ack its claimed wakeup."""

        async with self._session_factory() as session:
            set_workspace_scope(session, outbox_claim.workspace_id)
            outbox_repository = self._outbox_repository_factory(session)
            runtime_repository = self._runtime_repository_factory(session)
            try:
                event = await outbox_repository.lock_active_claim(
                    event_id=outbox_claim.event_id,
                    worker_id=self._worker_id,
                    attempt_count=outbox_claim.attempt_count,
                    now=datetime.now(UTC),
                )
                if event is None:
                    await session.rollback()
                    return None, False, None
                if not _locked_wakeup_matches(
                    event,
                    outbox_claim,
                    run_id=run_id,
                ):
                    outbox_repository.mark_failed(
                        event,
                        error=AgentWakeupHandoffError(
                            "Agent wakeup changed before Run lease handoff"
                        ),
                    )
                    await session.commit()
                    return None, True, None

                run_claim = await runtime_repository.claim_runnable_run(
                    workspace_id=outbox_claim.workspace_id,
                    run_id=run_id,
                    worker_id=self._worker_id,
                    lease_duration=self._run_lease_duration,
                    max_recoveries=self._max_recoveries,
                )
                if run_claim is None:
                    classification = await runtime_repository.classify_wakeup_run(
                        workspace_id=outbox_claim.workspace_id,
                        run_id=run_id,
                        max_recoveries=self._max_recoveries,
                    )
                    consumed, settled = await self._settle_unclaimable_wakeup(
                        classification,
                        event=event,
                        outbox_claim=outbox_claim,
                        outbox_repository=outbox_repository,
                        runtime_repository=runtime_repository,
                    )
                    await session.commit()
                    return None, consumed, settled

                self._validate_owned_run_claim(
                    run_claim,
                    workspace_id=outbox_claim.workspace_id,
                    run_id=run_id,
                )
                outbox_repository.mark_processed(event)
                await session.commit()
                return run_claim, True, None
            except BaseException:
                await session.rollback()
                raise

    async def _execute_claim(self, claim: RunLeaseClaim) -> AttemptOutcome:
        """Run the graph while an independent guard renews its fenced lease."""

        if claim.supervision_status is AgentSupervisionStatus.PAUSE_REQUESTED:
            outcome = AttemptOutcome(
                status=AttemptOutcomeStatus.PAUSED,
                budget=dict(claim.budget_state),
            )
            settled = await self._settle_attempt(claim, outcome)
            if settled is None:
                raise AgentRunLeaseLostError(
                    f"Run {claim.run_id} lost lease before pause settlement"
                )
            return outcome

        graph_task = asyncio.create_task(
            self._graph_runner.run_attempt(claim),
            name=f"artifex-agent-graph:{claim.run_id}:{claim.attempt_count}",
        )
        lease_guard = asyncio.create_task(
            self._guard_run_lease(claim),
            name=f"artifex-agent-heartbeat:{claim.run_id}:{claim.attempt_count}",
        )
        settled = False
        try:
            done, _ = await asyncio.wait(
                {graph_task, lease_guard},
                return_when=asyncio.FIRST_COMPLETED,
            )
            # Fencing loss wins a simultaneous race with graph completion.  A
            # runner must never treat a result as authoritative after this.
            if lease_guard in done:
                await lease_guard
                raise AgentRunLeaseLostError(
                    f"Run {claim.run_id} lease guard stopped unexpectedly"
                )
            try:
                outcome = await graph_task
            except asyncio.CancelledError:
                raise
            except AgentRunCancellationRequestedError:
                logger.info(
                    "Agent graph attempt stopped by a concurrent cancel request: "
                    "run_id={}, attempt_count={}",
                    claim.run_id,
                    claim.attempt_count,
                )
                outcome = AttemptOutcome(status=AttemptOutcomeStatus.CANCELLED)
            except Exception:
                logger.exception(
                    "Agent graph attempt failed before a durable boundary: "
                    "run_id={}, attempt_count={}",
                    claim.run_id,
                    claim.attempt_count,
                )
                outcome = AttemptOutcome(
                    status=AttemptOutcomeStatus.RETRY,
                    error="AGENT_ATTEMPT_EXCEPTION",
                )
            settlement = await self._settle_attempt(claim, outcome)
            if settlement is None:
                raise AgentRunLeaseLostError(
                    f"Run {claim.run_id} lost lease before settlement"
                )
            settled = True
            if settlement.outcome is AgentAttemptOutcome.MANUAL_REPAIR:
                await self._publish_manual_repair_summary(
                    settlement,
                    error_code=(
                        settlement.error_code
                        or outcome.error
                        or "AGENT_RUN_RECOVERY_EXHAUSTED"
                    ),
                    terminal_reason=(
                        settlement.terminal_reason or "recovery_limit_exceeded"
                    ),
                )
            return outcome
        finally:
            await _cancel_task(lease_guard)
            await _cancel_task(graph_task)
            if not settled:
                await self._shield_cleanup(self._release_run_lease(claim))

    async def _settle_unclaimable_wakeup(
        self,
        classification: RunWakeupClassification,
        *,
        event: OutboxEvent,
        outbox_claim: OutboxEventClaim,
        outbox_repository: OutboxRepository,
        runtime_repository: AgentRunRuntimeRepository,
    ) -> tuple[bool, AgentAttemptSettlementResult | None]:
        disposition = classification.disposition
        if disposition in {
            RunWakeupDisposition.ACTIVE_OR_NOT_DUE,
            RunWakeupDisposition.TERMINAL_OR_WAITING,
        }:
            outbox_repository.mark_processed(event)
            return True, None
        if disposition is RunWakeupDisposition.MISSING:
            outbox_repository.mark_failed(
                event,
                error=AgentWakeupHandoffError("Agent wakeup references a missing Run"),
            )
            return True, None
        if disposition is RunWakeupDisposition.RECOVERY_EXHAUSTED:
            settled = await runtime_repository.settle_exhausted_recovery(
                workspace_id=classification.workspace_id,
                run_id=classification.run_id,
                max_recoveries=self._max_recoveries,
            )
            if settled is not None:
                outbox_repository.mark_processed(event)
                return True, settled
        # CLAIMABLE means a concurrent lock prevented handoff; a failed
        # exhausted reconciliation means the state changed after the snapshot.
        # In both cases release the exact event for a later fresh classification.
        released = await outbox_repository.release_claim(
            event_id=outbox_claim.event_id,
            worker_id=self._worker_id,
            attempt_count=outbox_claim.attempt_count,
        )
        if not released:
            raise AgentWakeupHandoffError(
                "Exact Agent wakeup claim disappeared during handoff"
            )
        return False, None

    async def _settle_attempt(
        self,
        claim: RunLeaseClaim,
        result: AttemptOutcome,
    ) -> AgentAttemptSettlementResult | None:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            repository = self._runtime_repository_factory(session)
            try:
                current = await repository.validate_run_lease(
                    workspace_id=claim.workspace_id,
                    run_id=claim.run_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                )
                if current is None:
                    await session.rollback()
                    return None
                outcome, retry_at, error_code, terminal_reason = (
                    self._map_attempt_outcome(current, result)
                )
                settled = await repository.settle_run_attempt(
                    workspace_id=claim.workspace_id,
                    run_id=claim.run_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                    outcome=outcome,
                    budget_state=result.budget,
                    retry_at=retry_at,
                    error_code=error_code,
                    terminal_reason=terminal_reason,
                    pending_input=(
                        result.pending_input
                        if outcome is AgentAttemptOutcome.WAITING_INPUT
                        else None
                    ),
                    pending_action=(
                        result.pending_action
                        if outcome is AgentAttemptOutcome.WAITING_DECISION
                        else None
                    ),
                    checkpoint_head_version=(
                        result.checkpoint_head_version
                        if outcome
                        in {
                            AgentAttemptOutcome.WAITING_INPUT,
                            AgentAttemptOutcome.WAITING_DECISION,
                            AgentAttemptOutcome.COMPLETED,
                        }
                        else None
                    ),
                    final_response=(
                        result.final_response
                        if outcome is AgentAttemptOutcome.COMPLETED
                        else None
                    ),
                    max_recoveries=self._max_recoveries,
                )
                if settled is None:
                    await session.rollback()
                    return None
                await session.commit()
                return settled
            except BaseException:
                await session.rollback()
                raise

    async def _publish_manual_repair_summary(
        self,
        settlement: AgentAttemptSettlementResult,
        *,
        error_code: str,
        terminal_reason: str,
    ) -> None:
        """Generate and persist the terminal explanation after settlement."""

        if settlement.outcome is not AgentAttemptOutcome.MANUAL_REPAIR:
            return
        context = AgentFailureSummaryContext(
            workspace_id=settlement.workspace_id,
            run_id=settlement.run_id,
            attempt_count=settlement.attempt_count,
            recovery_count=settlement.recovery_count,
            error_code=error_code.strip() or "AGENT_RUN_RECOVERY_EXHAUSTED",
            terminal_reason=terminal_reason.strip() or "recovery_limit_exceeded",
        )
        try:
            summary = await self._failure_summary_generator.generate(context)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "Manual-repair summary generator escaped its fallback: run_id={}",
                settlement.run_id,
            )
            summary = deterministic_failure_summary(context)
        if not isinstance(summary, str) or not summary.strip():
            summary = deterministic_failure_summary(context)

        for attempt in range(2):
            try:
                async with self._session_factory() as session:
                    set_workspace_scope(session, settlement.workspace_id)
                    repository = self._runtime_repository_factory(session)
                    try:
                        published = await repository.append_manual_repair_summary(
                            workspace_id=settlement.workspace_id,
                            run_id=settlement.run_id,
                            summary=summary,
                        )
                        if not published:
                            await session.rollback()
                            return
                        await session.commit()
                    except BaseException:
                        await session.rollback()
                        raise
                return
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if attempt == 0:
                    logger.warning(
                        "Manual-repair summary persistence failed; retrying once: "
                        "run_id={}, error={}",
                        settlement.run_id,
                        type(error).__name__,
                    )
                else:
                    logger.exception(
                        "Manual-repair summary could not be persisted: run_id={}",
                        settlement.run_id,
                    )

    def _map_attempt_outcome(
        self,
        current: RunLeaseClaim,
        result: AttemptOutcome,
    ) -> tuple[AgentAttemptOutcome, datetime | None, str | None, str | None]:
        # Control-plane commands win over a graph result that completed at the
        # same time. They are observed under the settlement row locks.
        if current.status is AgentRunStatus.CANCELLING:
            return AgentAttemptOutcome.CANCELLED, None, None, "cancelled"
        if current.supervision_status is AgentSupervisionStatus.PAUSE_REQUESTED:
            return AgentAttemptOutcome.PAUSED, None, None, None

        if result.status is AttemptOutcomeStatus.COMPLETED:
            # A final-looking sentence cannot mask a failed tool observation.
            # Re-evaluate the detached state at the durable settlement
            # boundary as an independent completion guard.
            terminal = resolve_terminal_state(
                result.state,
                proposed_final_response=result.final_response,
            )
            try:
                validate_terminal_transition(
                    getattr(current.status, "value", current.status),
                    "completed",
                    result.state,
                )
            except TerminalTransitionError:
                return (
                    AgentAttemptOutcome.FAILED,
                    None,
                    str(terminal["error_code"] or "AGENT_ATTEMPT_FAILED"),
                    "failed",
                )
            if (
                not isinstance(result.final_response, str)
                or not result.final_response.strip()
                or result.checkpoint_head_version is None
                or result.checkpoint_head_version < 1
            ):
                return (
                    AgentAttemptOutcome.FAILED,
                    None,
                    "AGENT_COMPLETION_BOUNDARY_INVALID",
                    "failed",
                )
            return AgentAttemptOutcome.COMPLETED, None, None, "completed"
        if result.status is AttemptOutcomeStatus.FAILED:
            return (
                AgentAttemptOutcome.FAILED,
                None,
                result.error or "AGENT_ATTEMPT_FAILED",
                "failed",
            )
        if result.status is AttemptOutcomeStatus.WAITING:
            # Waiting is releasable only when the graph published a concrete,
            # checkpoint-bound input request.  A bare WAITING result would
            # strand the Run without a resumable product object, so it still
            # fails closed.
            if (
                result.pending_input is not None
                and result.pending_action is None
                and result.checkpoint_head_version is not None
                and result.checkpoint_head_version > 0
            ):
                return AgentAttemptOutcome.WAITING_INPUT, None, None, None
            if (
                result.pending_action is not None
                and result.pending_input is None
                and result.checkpoint_head_version is not None
                and result.checkpoint_head_version > 0
            ):
                return AgentAttemptOutcome.WAITING_DECISION, None, None, None
            return (
                AgentAttemptOutcome.FAILED,
                None,
                "AGENT_WAIT_BOUNDARY_INVALID",
                "failed",
            )
        if result.status is AttemptOutcomeStatus.CANCELLED:
            return (
                AgentAttemptOutcome.FAILED,
                None,
                "AGENT_UNEXPECTED_CANCELLATION",
                "failed",
            )
        if result.status is AttemptOutcomeStatus.PAUSED:
            return (
                AgentAttemptOutcome.FAILED,
                None,
                "AGENT_UNEXPECTED_PAUSE",
                "failed",
            )
        retry_delay = capped_exponential_backoff(
            base_seconds=self._retry_base_seconds,
            maximum_seconds=self._retry_max_seconds,
            retry_count=max(current.recovery_count, 0),
        )
        return (
            AgentAttemptOutcome.RETRY,
            datetime.now(UTC) + retry_delay,
            result.error or "AGENT_ATTEMPT_RETRY",
            None,
        )

    async def _guard_run_lease(self, claim: RunLeaseClaim) -> None:
        while True:
            await self._sleep(self._heartbeat_interval)
            try:
                async with asyncio.timeout(self._heartbeat_renewal_timeout):
                    renewed = await self._renew_run_lease(claim)
            except asyncio.CancelledError:
                raise
            except TimeoutError as error:
                raise AgentRunLeaseLostError(
                    f"Run {claim.run_id} lease renewal timed out"
                ) from error
            except Exception as error:
                raise AgentRunLeaseLostError(
                    f"Run {claim.run_id} lease renewal could not prove ownership"
                ) from error
            if not renewed:
                raise AgentRunLeaseLostError(
                    f"Run {claim.run_id} lost lease attempt {claim.attempt_count}"
                )

    async def _renew_run_lease(self, claim: RunLeaseClaim) -> bool:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            repository = self._runtime_repository_factory(session)
            try:
                renewed = await repository.renew_run_lease(
                    workspace_id=claim.workspace_id,
                    run_id=claim.run_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                    lease_duration=self._run_lease_duration,
                )
                await session.commit()
                return renewed
            except BaseException:
                await session.rollback()
                raise

    async def _release_run_lease(self, claim: RunLeaseClaim) -> bool:
        async with self._session_factory() as session:
            set_workspace_scope(session, claim.workspace_id)
            repository = self._runtime_repository_factory(session)
            try:
                released = await repository.release_run_lease(
                    workspace_id=claim.workspace_id,
                    run_id=claim.run_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                )
                await session.commit()
                return released
            except BaseException:
                await session.rollback()
                raise

    async def _fail_outbox_claim(
        self,
        claim: OutboxEventClaim,
        error: BaseException,
    ) -> bool:
        async with self._session_factory() as session:
            _set_claim_scope(session, claim.workspace_id)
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
                repository.mark_failed(event, error=error)
                await session.commit()
                return True
            except BaseException:
                await session.rollback()
                raise

    async def _release_outbox_claim(self, claim: OutboxEventClaim) -> bool:
        async with self._session_factory() as session:
            _set_claim_scope(session, claim.workspace_id)
            repository = self._outbox_repository_factory(session)
            try:
                released = await repository.release_claim(
                    event_id=claim.event_id,
                    worker_id=self._worker_id,
                    attempt_count=claim.attempt_count,
                )
                await session.commit()
                return released
            except BaseException:
                await session.rollback()
                raise

    async def _best_effort_outbox_release(self, claim: OutboxEventClaim) -> None:
        try:
            await self._shield_cleanup(self._release_outbox_claim(claim))
        except Exception as error:
            logger.warning(
                "Agent wakeup release failed: event_id={}, error_type={}",
                claim.event_id,
                type(error).__name__,
            )

    def _validate_owned_run_claim(
        self,
        claim: RunLeaseClaim,
        *,
        workspace_id: str | None = None,
        run_id: str | None = None,
    ) -> None:
        if claim.worker_id != self._worker_id or claim.attempt_count < 1:
            raise AgentWakeupHandoffError(
                "Run repository returned a foreign or invalid fencing identity"
            )
        if workspace_id is not None and claim.workspace_id != workspace_id:
            raise AgentWakeupHandoffError(
                "Run repository returned a cross-workspace lease claim"
            )
        if run_id is not None and claim.run_id != run_id:
            raise AgentWakeupHandoffError(
                "Run repository returned a lease for a different Run"
            )

    @staticmethod
    async def _shield_cleanup(cleanup: Awaitable[object]) -> None:
        with suppress(TimeoutError):
            await asyncio.shield(asyncio.wait_for(cleanup, timeout=5))


def _validate_wakeup(claim: OutboxEventClaim) -> str:
    run_id = claim.payload.get("run_id")
    if (
        claim.event_type != OutboxEventType.AGENT_RUN_WAKEUP.value
        or claim.aggregate_type != _AGENT_RUN_AGGREGATE_TYPE
        or not claim.workspace_id
        or not isinstance(run_id, str)
        or not run_id
        or claim.aggregate_id != run_id
    ):
        raise InvalidAgentRunWakeupError(
            "Agent wakeup requires matching workspace, aggregate, and payload Run IDs"
        )
    return run_id


def _locked_wakeup_matches(
    event: OutboxEvent,
    claim: OutboxEventClaim,
    *,
    run_id: str,
) -> bool:
    return (
        event.workspace_id == claim.workspace_id
        and event.event_type == OutboxEventType.AGENT_RUN_WAKEUP.value
        and event.aggregate_type == _AGENT_RUN_AGGREGATE_TYPE
        and event.aggregate_id == run_id
        and event.payload.get("run_id") == run_id
    )


def _set_claim_scope(session: AsyncSession, workspace_id: str) -> None:
    if workspace_id:
        set_workspace_scope(session, workspace_id)
    else:
        set_workspace_scope_bypass(session)


async def _cancel_task(task: asyncio.Task[Any]) -> None:
    if not task.done():
        task.cancel()
    # The task outcome is consumed on the primary path.  Cleanup must not mask
    # that outcome or prevent the exact Run lease release in ``finally``.
    with suppress(asyncio.CancelledError, Exception):
        await task


__all__ = [
    "AttemptOutcome",
    "AttemptOutcomeStatus",
    "AgentRunCancellationRequestedError",
    "AgentRunLeaseLostError",
    "AgentRunRuntimeRepository",
    "AgentWakeupHandoffError",
    "AgentWorker",
    "GraphAttemptRunner",
    "InvalidAgentRunWakeupError",
]
