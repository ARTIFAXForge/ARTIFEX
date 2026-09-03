"""Durable F1a Agent Session and Run control-plane service."""

from __future__ import annotations

from base64 import urlsafe_b64decode, urlsafe_b64encode
from binascii import Error as BinasciiError
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from collections.abc import Mapping
from importlib.metadata import PackageNotFoundError, version as package_version
import socket
from typing import Any
from uuid import uuid4

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm.attributes import flag_modified

from artifex.agent.contracts import (
    AGENT_CONTRACT_VERSION,
    AgentBudget,
    ApprovalPolicy,
    BudgetState,
    SupervisionMode,
)
from artifex.agent.digest import canonical_digest
from artifex.agent.events import (
    agent_message_content_hash,
    agent_run_event_hash,
    agent_run_request_digest,
)
from artifex.core.reasoning import ReasoningEffort
from artifex.models.agent import (
    AgentMessage,
    AgentMessageRole,
    AgentMessageType,
    AgentRun,
    AgentRunControlReceipt,
    AgentRunEvent,
    AgentRunEventType,
    AgentRunStatus,
    AgentSession,
    AgentSupervisionSession,
    AgentSupervisionStatus,
)
from artifex.storage.postgres.agent import AgentControlRepository
from artifex.storage.postgres.outbox import OutboxRepository


_MESSAGE_SCHEMA_VERSION = "artifex-agent-message/1.0"
_SESSION_CONFIGURATION_SCHEMA_VERSION = "artifex-agent-session-configuration/1.0"
_EVENT_SCHEMA_VERSION = "artifex-agent-event/1.0"
_BUDGET_SCHEMA_VERSION = "artifex-agent-budget/1.0"
_TERMINAL_RUN_STATUSES = frozenset(
    {
        AgentRunStatus.COMPLETED,
        AgentRunStatus.FAILED,
        AgentRunStatus.MANUAL_REPAIR,
        AgentRunStatus.CANCELLED,
    }
)
# The repository filters on the wire values, not the enum members.
_TERMINAL_RUN_STATUS_VALUES = tuple(
    sorted(status.value for status in _TERMINAL_RUN_STATUSES)
)
_CONTROL_REASON_DOMAIN = "artifex.agent-control-reason.v1"
_CONTROL_REQUEST_DOMAIN = "artifex.agent-control-command.v1"


class AgentSessionNotFoundError(LookupError):
    pass


class AgentSessionCursorError(ValueError):
    """The opaque Session page cursor was not produced by this service."""


class AgentSessionStateConflictError(RuntimeError):
    """The requested pin/archive transition is unsafe for this Session."""


class AgentRunNotFoundError(LookupError):
    pass


class AgentRunConflictError(RuntimeError):
    pass


class AgentSessionConfigurationRevisionConflictError(AgentRunConflictError):
    def __init__(self, *, expected_revision: int, current_revision: int) -> None:
        self.expected_revision = expected_revision
        self.current_revision = current_revision
        super().__init__(
            "Agent Session 配置版本冲突: "
            f"expected_revision={expected_revision}, current_revision={current_revision}"
        )


class AgentRunIdempotencyConflictError(AgentRunConflictError):
    pass


class AgentRunsUnavailableError(RuntimeError):
    pass


class AgentControlIntegrityError(RuntimeError):
    pass


class AgentControlCommand(StrEnum):
    PAUSE = "pause"
    RESUME = "resume"
    CANCEL = "cancel"


@dataclass(frozen=True, slots=True)
class AgentRuntimeComponentStatus:
    component: str
    ready: bool
    checked_at: datetime
    version: str | None
    reason_code: str | None
    detail: str | None


def _runtime_versions() -> dict[str, str]:
    versions = {"agent_worker": "0.1.0", "run_lease": "schema-1.0"}
    for component, package in (
        ("agent_worker", "artifex-backend"),
        ("postgres_checkpointer", "langgraph-checkpoint-postgres"),
    ):
        try:
            versions[component] = package_version(package)
        except PackageNotFoundError:
            versions.setdefault(component, "unknown")
    return versions


@dataclass(slots=True)
class AgentRuntimeReadiness:
    """Server-owned readiness proof for durable Run processing.

    This process-local source starts all-false. Only runtime lifecycle code may
    mark components ready after live probes; request data and environment flags
    are never accepted as proof of readiness.
    """

    worker_ready: bool = False
    checkpointer_ready: bool = False
    run_lease_ready: bool = False
    backend_version: str = field(
        default_factory=lambda: _runtime_versions()["agent_worker"]
    )
    node: str = field(default_factory=socket.gethostname)
    _checked_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    _versions: dict[str, str] = field(default_factory=_runtime_versions)
    _reasons: dict[str, tuple[str | None, str | None]] = field(
        default_factory=lambda: {
            "agent_worker": ("not_started", "Agent worker 尚未通过活体检测"),
            "postgres_checkpointer": (
                "not_started",
                "Postgres Checkpointer 尚未通过活体检测",
            ),
            "run_lease": ("not_started", "Run 租约尚未通过活体检测"),
        }
    )

    def mark_checkpointer_ready(self) -> None:
        self.checkpointer_ready = True
        self._mark_component_ready("postgres_checkpointer")

    def mark_run_lease_ready(self) -> None:
        self.run_lease_ready = True
        self._mark_component_ready("run_lease")

    def mark_worker_ready(self) -> None:
        self.worker_ready = True
        self._mark_component_ready("agent_worker")

    def mark_runtime_ready(self) -> None:
        """Compatibility helper for tests after all live probes succeed."""

        self.mark_checkpointer_ready()
        self.mark_run_lease_ready()
        self.mark_worker_ready()

    def mark_not_ready(
        self,
        *,
        reason_code: str = "runtime_unavailable",
        detail: str = "Agent 运行时当前不可用",
    ) -> None:
        """Fail closed before shutdown or after a runtime component fails."""

        self.worker_ready = False
        self.checkpointer_ready = False
        self.run_lease_ready = False
        self._checked_at = datetime.now(UTC)
        self._reasons = {
            component: (reason_code, detail)
            for component in (
                "agent_worker",
                "postgres_checkpointer",
                "run_lease",
            )
        }

    def _mark_component_ready(self, component: str) -> None:
        self._checked_at = datetime.now(UTC)
        self._reasons[component] = (None, None)

    @property
    def accepts_runs(self) -> bool:
        return self.worker_ready and self.checkpointer_ready and self.run_lease_ready

    @property
    def missing_components(self) -> tuple[str, ...]:
        components = (
            ("agent_worker", self.worker_ready),
            ("postgres_checkpointer", self.checkpointer_ready),
            ("run_lease", self.run_lease_ready),
        )
        return tuple(name for name, ready in components if not ready)

    @property
    def checked_at(self) -> datetime:
        return self._checked_at

    @property
    def components(self) -> tuple[AgentRuntimeComponentStatus, ...]:
        ready_by_component = {
            "agent_worker": self.worker_ready,
            "postgres_checkpointer": self.checkpointer_ready,
            "run_lease": self.run_lease_ready,
        }
        return tuple(
            AgentRuntimeComponentStatus(
                component=component,
                ready=ready,
                checked_at=self._checked_at,
                version=self._versions.get(component),
                reason_code=self._reasons[component][0],
                detail=self._reasons[component][1],
            )
            for component, ready in ready_by_component.items()
        )


# Kept for focused service tests and non-container callers. The application IoC
# owns a separate instance so one app lifecycle can never unlock another.
F1A_RUNTIME_NOT_READY = AgentRuntimeReadiness()


@dataclass(frozen=True, slots=True)
class CreateAgentSessionCommand:
    workspace_id: str
    actor_type: str
    actor_id: str
    title: str | None = None
    configuration: Mapping[str, object] | None = None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class CreateAgentRunCommand:
    workspace_id: str
    actor_type: str
    actor_id: str
    session_id: str
    idempotency_key: str
    workflow_name: str
    workflow_version: str
    purpose: str
    mode: SupervisionMode
    user_message: str
    model: str | None = None
    reasoning_effort: ReasoningEffort | None = None
    approval_policy: ApprovalPolicy | None = None
    request_id: str | None = None
    # A system-owned safety limit. Public API callers cannot override it.
    budget: AgentBudget = AgentBudget()


@dataclass(frozen=True, slots=True)
class RunControlCommand:
    workspace_id: str
    actor_type: str
    actor_id: str
    run_id: str
    idempotency_key: str | None = None
    reason: str | None = None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class SubmitAgentMessageCommand:
    workspace_id: str
    actor_type: str
    actor_id: str
    run_id: str
    idempotency_key: str
    pending_input_id: str
    pending_input_version: int
    expected_checkpoint_version: int
    answers: Mapping[str, str]
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class UpdateAgentSessionConfigurationCommand:
    workspace_id: str
    actor_type: str
    actor_id: str
    session_id: str
    expected_revision: int
    updates: Mapping[str, object]
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class AgentModelOption:
    id: str
    label: str
    supported_reasoning_efforts: tuple[ReasoningEffort, ...]


@dataclass(frozen=True, slots=True)
class AgentConfiguration:
    model: str
    reasoning_effort: ReasoningEffort | None
    permission_mode: SupervisionMode = SupervisionMode.ASK_ME
    approval_policy: ApprovalPolicy = ApprovalPolicy.ALWAYS_ASK


@dataclass(frozen=True, slots=True)
class AgentConfigurationCapabilitiesResult:
    default_configuration: AgentConfiguration
    available_models: tuple[AgentModelOption, ...]
    permission_modes: tuple[SupervisionMode, ...]
    approval_policies: tuple[ApprovalPolicy, ...]


@dataclass(frozen=True, slots=True)
class AgentSessionConfigurationResult:
    session_id: str
    revision: int
    configuration: AgentConfiguration
    available_models: tuple[AgentModelOption, ...]
    permission_modes: tuple[SupervisionMode, ...]
    approval_policies: tuple[ApprovalPolicy, ...]
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class AgentSessionResult:
    session_id: str
    workspace_id: str
    created_by_actor_id: str
    title: str | None
    created_at: datetime
    updated_at: datetime
    pinned_at: datetime | None = None
    archived_at: datetime | None = None
    configuration: AgentConfiguration | None = None


@dataclass(frozen=True, slots=True)
class AgentRunSnapshot:
    run_id: str
    session_id: str
    supervision_session_id: str
    workspace_id: str
    created_by_actor_id: str
    workflow_name: str
    workflow_version: str
    purpose: str
    requested_mode: SupervisionMode
    effective_mode: SupervisionMode
    requested_reasoning_effort: ReasoningEffort | None
    effective_reasoning_effort: ReasoningEffort | None
    status: AgentRunStatus
    revision: int
    command_sequence: int
    last_event_sequence: int
    pending_input_id: str | None
    pending_input_version: int | None
    pending_action_id: str | None
    pending_action_version: int | None
    checkpoint_version: int | None
    budget_limits: AgentBudget
    budget_usage: BudgetState
    terminal_reason: str | None
    error_code: str | None
    created_at: datetime
    updated_at: datetime
    requested_model: str | None = None
    effective_model: str | None = None
    approval_policy: ApprovalPolicy | None = None


@dataclass(frozen=True, slots=True)
class AgentRunSummaryResult:
    """Enough of a Run to draw one task-track row without loading the Run."""

    run_id: str
    session_id: str
    workflow_name: str
    workflow_version: str
    purpose: str
    status: AgentRunStatus
    last_event_sequence: int
    budget_usage: BudgetState
    terminal_reason: str | None
    error_code: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class AgentSessionSummaryResult:
    session_id: str
    workspace_id: str
    created_by_actor_id: str
    title: str | None
    run_count: int
    active_run_count: int
    latest_run: AgentRunSummaryResult | None
    created_at: datetime
    updated_at: datetime
    pinned_at: datetime | None
    archived_at: datetime | None


@dataclass(frozen=True, slots=True)
class AgentSessionPageResult:
    items: tuple[AgentSessionSummaryResult, ...]
    next_cursor: str | None
    has_more: bool


@dataclass(frozen=True, slots=True)
class AgentRunPageResult:
    """Run history page; sequence-named fields are zero-based row offsets."""

    items: tuple[AgentRunSummaryResult, ...]
    after_sequence: int
    next_after_sequence: int
    has_more: bool


@dataclass(frozen=True, slots=True)
class AgentRunEventResult:
    event_id: str
    run_id: str
    sequence: int
    stream_sequence: int
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class AgentRunEventPageResult:
    items: tuple[AgentRunEventResult, ...]
    next_after_sequence: int
    has_more: bool


@dataclass(frozen=True, slots=True)
class AgentMessageResult:
    message_id: str
    session_id: str
    run_id: str | None
    sequence: int
    role: AgentMessageRole
    message_type: AgentMessageType
    content_schema_version: str
    content: dict[str, Any]
    pending_input_id: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class AgentMessagePageResult:
    items: tuple[AgentMessageResult, ...]
    next_after_sequence: int
    has_more: bool


class RunControlService:
    """Application service for the durable, non-executing F1a control plane.

    The request-scoped SQLAlchemy transaction owns atomicity. This service and
    ``OutboxRepository`` must therefore receive repositories backed by the same
    session; neither repository commits independently.
    """

    def __init__(
        self,
        repository: AgentControlRepository,
        outbox_repository: OutboxRepository,
        readiness: AgentRuntimeReadiness,
        *,
        default_model: str = "agent-planner",
        default_model_label: str | None = None,
        available_models: tuple[AgentModelOption, ...] | None = None,
        default_reasoning_effort: ReasoningEffort | None = None,
        supported_reasoning_efforts: tuple[ReasoningEffort, ...] | None = None,
    ) -> None:
        self._repository = repository
        self._outbox_repository = outbox_repository
        self._readiness = readiness
        self._available_models = available_models or (
            AgentModelOption(
                id=default_model,
                label=default_model_label or default_model,
                supported_reasoning_efforts=supported_reasoning_efforts or (),
            ),
        )
        default_option = self._model_option(default_model)
        if default_option is None:
            raise ValueError("Agent 默认模型必须存在于 available_models")
        if (
            default_reasoning_effort is not None
            and default_reasoning_effort
            not in default_option.supported_reasoning_efforts
        ):
            raise ValueError("Agent 默认 reasoning effort 必须受默认模型支持")
        self._default_configuration = AgentConfiguration(
            model=default_model,
            reasoning_effort=default_reasoning_effort,
        )

    async def create_session(
        self,
        command: CreateAgentSessionCommand,
    ) -> AgentSessionResult:
        now = datetime.now(UTC)
        configuration = (
            self._merge_configuration(
                self._default_configuration,
                command.configuration,
            )
            if command.configuration is not None
            else None
        )
        session = AgentSession(
            session_id=_new_id("agsess"),
            workspace_id=command.workspace_id,
            owner_actor_type=command.actor_type,
            owner_actor_id=command.actor_id,
            title=command.title,
            pinned_at=None,
            archived_at=None,
            message_sequence=0,
            created_at=now,
            updated_at=now,
        )
        self._repository.add_session(session)
        await self._repository.flush()
        if configuration is not None:
            self._append_configuration_message(
                session=session,
                configuration=configuration,
                revision=1,
                actor_type=command.actor_type,
                actor_id=command.actor_id,
                request_id=command.request_id,
                now=now,
            )
            await self._repository.flush()
        # ``updated_at`` is explicitly assigned above, but SQLAlchemy may mark
        # an ``onupdate`` column as expired during a flush.  Reading the ORM
        # attribute here would then trigger an implicit async SELECT while the
        # response is being assembled, which raises ``MissingGreenlet``.  Keep
        # the request-owned timestamp and pass it through instead of relying on
        # an implicit lazy refresh.
        return _session_result(
            session,
            configuration=configuration,
            updated_at=now,
        )

    def configuration_capabilities(self) -> AgentConfigurationCapabilitiesResult:
        return AgentConfigurationCapabilitiesResult(
            default_configuration=self._default_configuration,
            available_models=self._available_models,
            permission_modes=(SupervisionMode.ASK_ME,),
            approval_policies=(ApprovalPolicy.ALWAYS_ASK,),
        )

    async def get_session_configuration(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        session_id: str,
    ) -> AgentSessionConfigurationResult:
        session = await self._repository.get_session_for_owner(
            workspace_id=workspace_id,
            session_id=session_id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
        if session is None:
            raise AgentSessionNotFoundError(session_id)
        configuration, revision, updated_at = await self._session_configuration(session)
        return self._configuration_result(
            session=session,
            configuration=configuration,
            revision=revision,
            updated_at=updated_at,
        )

    async def update_session_configuration(
        self,
        command: UpdateAgentSessionConfigurationCommand,
    ) -> AgentSessionConfigurationResult:
        session = await self._repository.get_session_for_owner(
            workspace_id=command.workspace_id,
            session_id=command.session_id,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            for_update=True,
        )
        if session is None:
            raise AgentSessionNotFoundError(command.session_id)
        current, revision, updated_at = await self._session_configuration(session)
        configuration = self._merge_configuration(current, command.updates)
        if not command.updates or (revision > 0 and configuration == current):
            return self._configuration_result(
                session=session,
                configuration=current,
                revision=revision,
                updated_at=updated_at,
            )
        if command.expected_revision != revision:
            raise AgentSessionConfigurationRevisionConflictError(
                expected_revision=command.expected_revision,
                current_revision=revision,
            )
        now = datetime.now(UTC)
        self._append_configuration_message(
            session=session,
            configuration=configuration,
            revision=revision + 1,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            request_id=command.request_id,
            now=now,
        )
        await self._repository.flush()
        return self._configuration_result(
            session=session,
            configuration=configuration,
            revision=revision + 1,
            updated_at=now,
        )

    async def list_sessions(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        cursor: str | None,
        limit: int,
        archived: bool = False,
    ) -> AgentSessionPageResult:
        """Page the caller's own Sessions newest-first, with Run counters.

        The task track needs a Session's live Run state to draw its status dot
        and elapsed time, so each row carries the newest Run plus the counts a
        client would otherwise have to derive by fetching every Run.
        """

        keyset = _decode_session_cursor(cursor)
        sessions = await self._repository.list_sessions_for_owner(
            workspace_id=workspace_id,
            actor_type=actor_type,
            actor_id=actor_id,
            include_archived=archived,
            before_pinned=keyset[0] if keyset else None,
            before_updated_at=keyset[1] if keyset else None,
            before_session_id=keyset[2] if keyset else None,
            limit=limit + 1,
        )
        has_more = len(sessions) > limit
        selected = sessions[:limit]

        # The counters and the newest Run are computed in the database. Loading
        # every Run of every Session on the page just to fold three integers out
        # of them made the cost of this page unbounded in Runs-per-Session.
        rollups = await self._repository.summarize_runs_for_sessions(
            workspace_id=workspace_id,
            session_ids=tuple(session.session_id for session in selected),
            terminal_statuses=_TERMINAL_RUN_STATUS_VALUES,
        )
        by_session = {rollup.session_id: rollup for rollup in rollups}

        items: list[AgentSessionSummaryResult] = []
        for session in selected:
            rollup = by_session.get(session.session_id)
            items.append(
                AgentSessionSummaryResult(
                    session_id=session.session_id,
                    workspace_id=session.workspace_id,
                    created_by_actor_id=session.owner_actor_id,
                    title=session.title,
                    run_count=rollup.run_count if rollup else 0,
                    active_run_count=rollup.active_run_count if rollup else 0,
                    latest_run=(
                        _build_run_summary(rollup.latest_run)
                        if rollup is not None and rollup.latest_run is not None
                        else None
                    ),
                    created_at=session.created_at,
                    updated_at=session.updated_at,
                    pinned_at=session.pinned_at,
                    archived_at=session.archived_at,
                )
            )

        last = selected[-1] if selected else None
        return AgentSessionPageResult(
            items=tuple(items),
            next_cursor=(
                _encode_session_cursor(
                    last.updated_at,
                    last.session_id,
                    pinned=last.pinned_at is not None,
                )
                if last is not None and has_more
                else None
            ),
            has_more=has_more,
        )

    async def set_session_pinned(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        session_id: str,
        pinned: bool,
    ) -> AgentSessionResult:
        session = await self._repository.get_session_for_owner(
            workspace_id=workspace_id,
            session_id=session_id,
            actor_type=actor_type,
            actor_id=actor_id,
            for_update=True,
        )
        if session is None:
            raise AgentSessionNotFoundError(session_id)
        if pinned and session.archived_at is not None:
            raise AgentSessionStateConflictError("已归档的 Agent 会话不能置顶")

        already_pinned = session.pinned_at is not None
        activity_at = session.updated_at
        if already_pinned != pinned:
            session.pinned_at = datetime.now(UTC) if pinned else None
            # Pinning is sidebar metadata, not conversation activity.
            _keep_activity_timestamp(session, activity_at)
            await self._repository.flush()
        return _session_result(session, updated_at=activity_at)

    async def set_session_archived(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        session_id: str,
        archived: bool,
    ) -> AgentSessionResult:
        session = await self._repository.get_session_for_owner(
            workspace_id=workspace_id,
            session_id=session_id,
            actor_type=actor_type,
            actor_id=actor_id,
            for_update=True,
        )
        if session is None:
            raise AgentSessionNotFoundError(session_id)

        already_archived = session.archived_at is not None
        activity_at = session.updated_at
        if already_archived == archived:
            return _session_result(session, updated_at=activity_at)
        if archived:
            active_run = await self._repository.get_nonterminal_run_for_session(
                workspace_id=workspace_id,
                session_id=session_id,
                terminal_statuses=_TERMINAL_RUN_STATUS_VALUES,
            )
            if active_run is not None:
                raise AgentSessionStateConflictError("运行中的 Agent 会话不能归档")

        session.archived_at = datetime.now(UTC) if archived else None
        if archived:
            session.pinned_at = None
        # Archiving changes discoverability only; retain the activity timestamp.
        _keep_activity_timestamp(session, activity_at)
        await self._repository.flush()
        return _session_result(session, updated_at=activity_at)

    async def list_runs(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        session_id: str,
        after_sequence: int,
        limit: int,
    ) -> AgentRunPageResult:
        session = await self._repository.get_session_for_owner(
            workspace_id=workspace_id,
            session_id=session_id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
        if session is None:
            raise AgentSessionNotFoundError(session_id)
        records = await self._repository.list_runs_for_session(
            workspace_id=workspace_id,
            session_id=session_id,
            offset=after_sequence,
            limit=limit + 1,
        )
        has_more = len(records) > limit
        selected = records[:limit]
        items = tuple(_build_run_summary(run) for run in selected)
        return AgentRunPageResult(
            items=items,
            after_sequence=after_sequence,
            next_after_sequence=after_sequence + len(items),
            has_more=has_more,
        )

    async def create_run(
        self,
        command: CreateAgentRunCommand,
    ) -> AgentRunSnapshot:
        if command.mode is not SupervisionMode.ASK_ME:
            raise AgentRunConflictError("F1a 只允许 ask_me 监督模式")
        if (
            command.approval_policy is not None
            and command.approval_policy is not ApprovalPolicy.ALWAYS_ASK
        ):
            raise AgentRunConflictError("当前 Agent 只允许 always_ask 审批策略")
        request_digest = _create_run_request_digest(command)
        existing = await self._repository.get_idempotent_run(
            workspace_id=command.workspace_id,
            session_id=command.session_id,
            idempotency_key=command.idempotency_key,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
        )
        if existing is not None:
            if existing.request_digest != request_digest:
                raise AgentRunIdempotencyConflictError(command.idempotency_key)
            return await self._run_result(existing)

        self._require_run_processing_available()
        agent_session = await self._repository.get_session_for_owner(
            workspace_id=command.workspace_id,
            session_id=command.session_id,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            for_update=True,
        )
        if agent_session is None:
            raise AgentSessionNotFoundError(command.session_id)
        if agent_session.archived_at is not None:
            raise AgentRunConflictError(
                "已归档的 Agent 会话不能创建新 Run；请先恢复会话"
            )

        # The owner-row lock serializes creates within one Session. Recheck the
        # key after acquiring it so two concurrent first attempts cannot both
        # materialize the same command.
        existing = await self._repository.get_idempotent_run(
            workspace_id=command.workspace_id,
            session_id=command.session_id,
            idempotency_key=command.idempotency_key,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
        )
        if existing is not None:
            if existing.request_digest != request_digest:
                raise AgentRunIdempotencyConflictError(command.idempotency_key)
            return await self._run_result(existing)

        active_run = await self._repository.get_nonterminal_run_for_session(
            workspace_id=command.workspace_id,
            session_id=command.session_id,
            terminal_statuses=_TERMINAL_RUN_STATUS_VALUES,
        )
        if active_run is not None:
            raise AgentRunConflictError(
                "同一 Agent 会话已有进行中的 Run；请等待其结束或先取消"
            )

        session_configuration, _, _ = await self._session_configuration(agent_session)
        effective_model = command.model or session_configuration.model
        approval_policy = (
            command.approval_policy or session_configuration.approval_policy
        )
        effective_reasoning_effort = (
            command.reasoning_effort
            if command.reasoning_effort is not None
            else session_configuration.reasoning_effort
        )
        model = self._model_option(effective_model)
        if model is None:
            raise AgentRunConflictError(
                f"当前 Agent 不允许模型 {effective_model}; 请使用服务端模型目录"
            )
        supported_reasoning_efforts = model.supported_reasoning_efforts

        if (
            effective_reasoning_effort is not None
            and effective_reasoning_effort not in supported_reasoning_efforts
        ):
            supported = (
                ", ".join(item.value for item in supported_reasoning_efforts) or "none"
            )
            raise AgentRunConflictError(
                "当前 Agent 模型不支持思考强度 "
                f"{effective_reasoning_effort.value}; 支持: {supported}"
            )

        now = datetime.now(UTC)
        run_id = _new_id("agrun")
        supervision_id = _new_id("agsup")
        message_id = _new_id("agmsg")
        event_id = _new_id("agevt")
        agent_session.message_sequence += 1

        budget_limits = command.budget.model_dump(mode="json")
        budget_state = BudgetState().model_dump(mode="json")
        run = AgentRun(
            run_id=run_id,
            workspace_id=command.workspace_id,
            session_id=command.session_id,
            created_by_actor_type=command.actor_type,
            created_by_actor_id=command.actor_id,
            contract_version=AGENT_CONTRACT_VERSION,
            workflow_name=command.workflow_name,
            workflow_version=command.workflow_version,
            purpose=command.purpose,
            requested_mode=SupervisionMode.ASK_ME.value,
            effective_mode=SupervisionMode.ASK_ME.value,
            requested_reasoning_effort=(
                command.reasoning_effort.value
                if command.reasoning_effort is not None
                else None
            ),
            effective_reasoning_effort=(
                effective_reasoning_effort.value
                if effective_reasoning_effort is not None
                else None
            ),
            status=AgentRunStatus.QUEUED.value,
            state_version=1,
            request_idempotency_key=command.idempotency_key,
            request_digest=request_digest,
            budget_schema_version=_BUDGET_SCHEMA_VERSION,
            budget_limits=budget_limits,
            budget_state=budget_state,
            event_sequence=1,
            next_attempt_at=now,
            recovery_count=0,
            created_at=now,
            updated_at=now,
        )
        supervision = AgentSupervisionSession(
            supervision_session_id=supervision_id,
            workspace_id=command.workspace_id,
            run_id=run_id,
            requested_mode=SupervisionMode.ASK_ME.value,
            effective_mode=SupervisionMode.ASK_ME.value,
            status=AgentSupervisionStatus.ACTIVE.value,
            command_sequence=0,
            decision_sequence=0,
            created_at=now,
            updated_at=now,
        )
        message_content: dict[str, Any] = {
            "text": command.user_message,
            "effective_model": effective_model,
            "approval_policy": approval_policy.value,
        }
        if command.model is not None:
            message_content["requested_model"] = command.model
        if command.approval_policy is not None:
            message_content["requested_approval_policy"] = command.approval_policy.value
        message = AgentMessage(
            message_id=message_id,
            workspace_id=command.workspace_id,
            session_id=command.session_id,
            run_id=run_id,
            sequence=agent_session.message_sequence,
            role=AgentMessageRole.USER.value,
            message_type=AgentMessageType.USER_MESSAGE.value,
            content_schema_version=_MESSAGE_SCHEMA_VERSION,
            content=message_content,
            content_hash=agent_message_content_hash(
                schema_version=_MESSAGE_SCHEMA_VERSION,
                content=message_content,
            ),
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            idempotency_key=f"run:{run_id}:initial",
            request_id=command.request_id,
            created_at=now,
        )
        event_payload: dict[str, Any] = {
            "workflow_name": command.workflow_name,
            "workflow_version": command.workflow_version,
            "requested_mode": SupervisionMode.ASK_ME.value,
            "effective_mode": SupervisionMode.ASK_ME.value,
            "requested_reasoning_effort": (
                command.reasoning_effort.value
                if command.reasoning_effort is not None
                else None
            ),
            "effective_reasoning_effort": (
                effective_reasoning_effort.value
                if effective_reasoning_effort is not None
                else None
            ),
            "requested_model": command.model,
            "effective_model": effective_model,
            "approval_policy": approval_policy.value,
            "status": AgentRunStatus.QUEUED.value,
            "revision": run.state_version,
            "message_id": message.message_id,
            "content_hash": message.content_hash,
        }
        event_hash = agent_run_event_hash(
            event_id=event_id,
            workspace_id=command.workspace_id,
            run_id=run_id,
            session_id=command.session_id,
            supervision_session_id=supervision_id,
            sequence=1,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type=AgentRunEventType.RUN_CREATED.value,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            node=None,
            request_id=command.request_id,
            payload=event_payload,
            previous_event_hash=None,
            occurred_at=now,
        )
        first_event = AgentRunEvent(
            event_id=event_id,
            workspace_id=command.workspace_id,
            run_id=run_id,
            session_id=command.session_id,
            supervision_session_id=supervision_id,
            sequence=1,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type=AgentRunEventType.RUN_CREATED.value,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            request_id=command.request_id,
            payload=event_payload,
            previous_event_hash=None,
            event_hash=event_hash,
            occurred_at=now,
        )
        run.last_event_hash = event_hash

        await self._repository.add_run_bundle(
            run=run,
            supervision=supervision,
            message=message,
            first_event=first_event,
        )
        self._outbox_repository.enqueue_agent_run_wakeup(run_id)
        await self._repository.flush()
        return _build_run_result(
            run,
            supervision,
            requested_model=command.model,
            effective_model=effective_model,
            approval_policy=approval_policy,
        )

    async def get_run(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        run_id: str,
    ) -> AgentRunSnapshot:
        run = await self._repository.get_run_for_owner(
            workspace_id=workspace_id,
            run_id=run_id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
        if run is None:
            raise AgentRunNotFoundError(run_id)
        return await self._run_result(run)

    async def list_events(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        run_id: str,
        after_sequence: int,
        limit: int,
    ) -> AgentRunEventPageResult:
        run = await self._repository.get_run_for_owner(
            workspace_id=workspace_id,
            run_id=run_id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
        if run is None:
            raise AgentRunNotFoundError(run_id)
        records = await self._repository.list_events(
            workspace_id=workspace_id,
            run_id=run_id,
            after_sequence=after_sequence,
            limit=limit + 1,
        )
        has_more = len(records) > limit
        selected = records[:limit]
        items = tuple(
            AgentRunEventResult(
                event_id=event.event_id,
                run_id=event.run_id,
                sequence=event.sequence,
                stream_sequence=event.stream_sequence,
                event_type=event.event_type,
                payload=dict(event.payload),
                created_at=event.occurred_at,
            )
            for event in selected
        )
        next_after_sequence = items[-1].sequence if items else after_sequence
        return AgentRunEventPageResult(
            items=items,
            next_after_sequence=next_after_sequence,
            has_more=has_more,
        )

    async def list_messages(
        self,
        *,
        workspace_id: str,
        actor_type: str,
        actor_id: str,
        session_id: str,
        after_sequence: int,
        limit: int,
    ) -> AgentMessagePageResult:
        session = await self._repository.get_session_for_owner(
            workspace_id=workspace_id,
            session_id=session_id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
        if session is None:
            raise AgentSessionNotFoundError(session_id)
        records = await self._repository.list_messages(
            workspace_id=workspace_id,
            session_id=session_id,
            after_sequence=after_sequence,
            limit=limit + 1,
        )
        has_more = len(records) > limit
        selected = records[:limit]
        items = tuple(_message_result(message) for message in selected)
        next_after_sequence = items[-1].sequence if items else after_sequence
        return AgentMessagePageResult(
            items=items,
            next_after_sequence=next_after_sequence,
            has_more=has_more,
        )

    async def submit_message(
        self,
        command: SubmitAgentMessageCommand,
    ) -> AgentRunSnapshot:
        """Answer one exact pending input and durably wake its Run.

        The user response is not an approval decision. It is bound to the
        current pending-input identity and the authoritative checkpoint head,
        then persisted with the Run/Event/Outbox transition in one request
        transaction.
        """

        run, supervision = await self._lock_owned_run(
            RunControlCommand(
                workspace_id=command.workspace_id,
                actor_type=command.actor_type,
                actor_id=command.actor_id,
                run_id=command.run_id,
                request_id=command.request_id,
            )
        )
        content = _input_response_content(command)
        content_hash = agent_message_content_hash(
            schema_version=_MESSAGE_SCHEMA_VERSION,
            content=content,
        )
        # Idempotency keys and message sequences are both Session-scoped.
        # Serialize their lookup/allocation on the same row so two Runs in one
        # Session cannot race past the unique constraints with the same key.
        session = await self._repository.get_session(
            workspace_id=command.workspace_id,
            session_id=run.session_id,
            for_update=True,
        )
        if session is None:
            raise AgentControlIntegrityError(f"Run {run.run_id} 缺少 Agent Session")
        existing = await self._repository.get_message_by_idempotency_key(
            workspace_id=command.workspace_id,
            session_id=run.session_id,
            idempotency_key=command.idempotency_key,
        )
        if existing is not None:
            if not _same_input_response(
                existing,
                run=run,
                command=command,
                content_hash=content_hash,
            ):
                raise AgentRunIdempotencyConflictError(command.idempotency_key)
            return await self._run_result_with_supervision(run, supervision)

        self._require_run_processing_available()

        if (
            AgentRunStatus(run.status) is not AgentRunStatus.WAITING_INPUT
            or AgentSupervisionStatus(supervision.status)
            is not AgentSupervisionStatus.WAITING_INPUT
        ):
            raise AgentRunConflictError(f"Run 当前不是 waiting_input：{run.status}")
        if (
            supervision.pending_input_id != command.pending_input_id
            or supervision.pending_input_version != command.pending_input_version
        ):
            raise AgentRunConflictError("待回答问题已变化，请刷新 Run 后重试")
        if run.checkpoint_head_version != command.expected_checkpoint_version:
            raise AgentRunConflictError("Agent checkpoint 已变化，请刷新 Run 后重试")

        request_message = await self._repository.get_pending_input_request(
            workspace_id=command.workspace_id,
            run_id=run.run_id,
            pending_input_id=command.pending_input_id,
        )
        if request_message is None:
            raise AgentControlIntegrityError(
                f"Run {run.run_id} 缺少 pending input request"
            )
        _validate_answers(request_message, command)

        now = datetime.now(UTC)
        session.message_sequence += 1
        session.updated_at = now
        message = AgentMessage(
            message_id=_new_id("agmsg"),
            workspace_id=run.workspace_id,
            session_id=run.session_id,
            run_id=run.run_id,
            sequence=session.message_sequence,
            role=AgentMessageRole.USER.value,
            message_type=AgentMessageType.INPUT_RESPONSE.value,
            content_schema_version=_MESSAGE_SCHEMA_VERSION,
            content=content,
            content_hash=content_hash,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            pending_input_id=command.pending_input_id,
            idempotency_key=command.idempotency_key,
            request_id=command.request_id,
            created_at=now,
        )
        self._repository.add_message(message)

        run.status = AgentRunStatus.QUEUED.value
        run.state_version += 1
        run.next_attempt_at = now
        run.updated_at = now
        supervision.status = AgentSupervisionStatus.ACTIVE.value
        supervision.command_sequence += 1
        supervision.pending_input_id = None
        supervision.pending_input_version = None
        supervision.pending_action_id = None
        supervision.pending_action_version = None
        supervision.updated_at = now

        event_payload = {
            "status": AgentRunStatus.QUEUED.value,
            "revision": run.state_version,
            "pending_input_id": command.pending_input_id,
            "pending_input_version": command.pending_input_version,
            "checkpoint_version": command.expected_checkpoint_version,
            "answer_count": len(command.answers),
            "message_id": message.message_id,
            "content_hash": content_hash,
        }
        event_id = _new_id("agevt")
        run.event_sequence += 1
        event_hash = agent_run_event_hash(
            event_id=event_id,
            workspace_id=run.workspace_id,
            run_id=run.run_id,
            session_id=run.session_id,
            supervision_session_id=supervision.supervision_session_id,
            sequence=run.event_sequence,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type=AgentRunEventType.RUN_INPUT_RECEIVED.value,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            node="wait_input",
            request_id=command.request_id,
            payload=event_payload,
            previous_event_hash=run.last_event_hash,
            occurred_at=now,
        )
        self._repository.add_event(
            AgentRunEvent(
                event_id=event_id,
                workspace_id=run.workspace_id,
                run_id=run.run_id,
                session_id=run.session_id,
                supervision_session_id=supervision.supervision_session_id,
                sequence=run.event_sequence,
                schema_version=_EVENT_SCHEMA_VERSION,
                event_type=AgentRunEventType.RUN_INPUT_RECEIVED.value,
                actor_type=command.actor_type,
                actor_id=command.actor_id,
                node="wait_input",
                request_id=command.request_id,
                payload=event_payload,
                previous_event_hash=run.last_event_hash,
                event_hash=event_hash,
                occurred_at=now,
            )
        )
        run.last_event_hash = event_hash
        self._outbox_repository.enqueue_agent_run_wakeup(run.run_id)
        await self._repository.flush()
        return await self._run_result_with_supervision(run, supervision)

    async def pause(self, command: RunControlCommand) -> AgentRunSnapshot:
        run, supervision = await self._lock_owned_run(command)
        replay = await self._replay_control_receipt(
            run=run,
            supervision=supervision,
            command=command,
            command_type=AgentControlCommand.PAUSE,
        )
        if replay is not None:
            return replay
        status = AgentRunStatus(run.status)
        if status is AgentRunStatus.PAUSED or (
            status is AgentRunStatus.RUNNING
            and supervision.status == AgentSupervisionStatus.PAUSE_REQUESTED.value
        ):
            return await self._record_control_noop(
                run=run,
                supervision=supervision,
                command=command,
                command_type=AgentControlCommand.PAUSE,
            )
        if status in _TERMINAL_RUN_STATUSES or status is AgentRunStatus.CANCELLING:
            raise AgentRunConflictError(f"不能暂停 {status.value} Run")
        if status in {
            AgentRunStatus.WAITING_INPUT,
            AgentRunStatus.WAITING_DECISION,
        }:
            raise AgentRunConflictError(f"F1a 不会改写 {status.value} 的挂起上下文")

        if status is AgentRunStatus.RUNNING:
            supervision.status = AgentSupervisionStatus.PAUSE_REQUESTED.value
            event_type = AgentRunEventType.RUN_PAUSE_REQUESTED
        else:
            run.status = AgentRunStatus.PAUSED.value
            run.next_attempt_at = None
            supervision.status = AgentSupervisionStatus.PAUSED.value
            event_type = AgentRunEventType.RUN_PAUSED
        return await self._record_control_event(
            run=run,
            supervision=supervision,
            command=command,
            event_type=event_type,
            command_type=AgentControlCommand.PAUSE,
        )

    async def resume(self, command: RunControlCommand) -> AgentRunSnapshot:
        run, supervision = await self._lock_owned_run(command)
        replay = await self._replay_control_receipt(
            run=run,
            supervision=supervision,
            command=command,
            command_type=AgentControlCommand.RESUME,
        )
        if replay is not None:
            return replay
        self._require_run_processing_available()
        status = AgentRunStatus(run.status)
        if status in {AgentRunStatus.QUEUED, AgentRunStatus.RUNNING} and (
            supervision.status != AgentSupervisionStatus.PAUSE_REQUESTED.value
        ):
            return await self._record_control_noop(
                run=run,
                supervision=supervision,
                command=command,
                command_type=AgentControlCommand.RESUME,
            )
        if status in _TERMINAL_RUN_STATUSES or status is AgentRunStatus.CANCELLING:
            raise AgentRunConflictError(f"不能恢复 {status.value} Run")

        if (
            status is AgentRunStatus.RUNNING
            and supervision.status == AgentSupervisionStatus.PAUSE_REQUESTED.value
        ):
            supervision.status = AgentSupervisionStatus.ACTIVE.value
            return await self._record_control_event(
                run=run,
                supervision=supervision,
                command=command,
                event_type=AgentRunEventType.RUN_PAUSE_CANCELLED,
                command_type=AgentControlCommand.RESUME,
            )
        if status is not AgentRunStatus.PAUSED:
            raise AgentRunConflictError(
                f"只有 paused Run 可以恢复，当前为 {status.value}"
            )

        run.status = AgentRunStatus.QUEUED.value
        run.next_attempt_at = datetime.now(UTC)
        supervision.status = AgentSupervisionStatus.ACTIVE.value
        result = await self._record_control_event(
            run=run,
            supervision=supervision,
            command=command,
            event_type=AgentRunEventType.RUN_RESUMED,
            command_type=AgentControlCommand.RESUME,
        )
        self._outbox_repository.enqueue_agent_run_wakeup(run.run_id)
        await self._repository.flush()
        return result

    async def cancel(self, command: RunControlCommand) -> AgentRunSnapshot:
        run, supervision = await self._lock_owned_run(command)
        replay = await self._replay_control_receipt(
            run=run,
            supervision=supervision,
            command=command,
            command_type=AgentControlCommand.CANCEL,
        )
        if replay is not None:
            return replay
        status = AgentRunStatus(run.status)
        if status in {AgentRunStatus.CANCELLING, AgentRunStatus.CANCELLED}:
            # A fresh cancellation command may be the first request that sees
            # a row left by an older runtime. Repair the durable Action state
            # while the same Run/Supervision locks are still held.
            invalidated_action_ids = (
                await self._repository.invalidate_waiting_actions_for_run(
                    workspace_id=command.workspace_id,
                    run_id=run.run_id,
                    now=datetime.now(UTC),
                )
            )
            if invalidated_action_ids:
                await self._repository.flush()
            return await self._record_control_noop(
                run=run,
                supervision=supervision,
                command=command,
                command_type=AgentControlCommand.CANCEL,
            )
        if status in {
            AgentRunStatus.COMPLETED,
            AgentRunStatus.FAILED,
            AgentRunStatus.MANUAL_REPAIR,
        }:
            raise AgentRunConflictError(f"不能取消 {status.value} Run")

        if status is AgentRunStatus.RUNNING:
            now = datetime.now(UTC)
            invalidated_action_ids = (
                await self._repository.invalidate_waiting_actions_for_run(
                    workspace_id=command.workspace_id,
                    run_id=run.run_id,
                    now=now,
                )
            )
            run.status = AgentRunStatus.CANCELLING.value
            run.next_attempt_at = now
            result = await self._record_control_event(
                run=run,
                supervision=supervision,
                command=command,
                event_type=AgentRunEventType.RUN_CANCEL_REQUESTED,
                command_type=AgentControlCommand.CANCEL,
                now=now,
                invalidated_action_ids=invalidated_action_ids,
            )
            self._outbox_repository.enqueue_agent_run_wakeup(run.run_id)
            await self._repository.flush()
            return result

        now = datetime.now(UTC)
        invalidated_action_ids = (
            await self._repository.invalidate_waiting_actions_for_run(
                workspace_id=command.workspace_id,
                run_id=run.run_id,
                now=now,
            )
        )
        run.status = AgentRunStatus.CANCELLED.value
        run.next_attempt_at = None
        run.terminal_reason = AgentRunStatus.CANCELLED.value
        run.finished_at = now
        supervision.status = AgentSupervisionStatus.CANCELLED.value
        supervision.pending_input_id = None
        supervision.pending_input_version = None
        supervision.pending_action_id = None
        supervision.pending_action_version = None
        supervision.closed_at = now
        return await self._record_control_event(
            run=run,
            supervision=supervision,
            command=command,
            event_type=AgentRunEventType.RUN_CANCELLED,
            command_type=AgentControlCommand.CANCEL,
            now=now,
            invalidated_action_ids=invalidated_action_ids,
        )

    async def _replay_control_receipt(
        self,
        *,
        run: AgentRun,
        supervision: AgentSupervisionSession,
        command: RunControlCommand,
        command_type: AgentControlCommand,
    ) -> AgentRunSnapshot | None:
        request_digest = _control_request_digest(command, command_type)
        receipt = await self._repository.get_control_receipt(
            workspace_id=command.workspace_id,
            run_id=command.run_id,
            idempotency_key=command.idempotency_key or "",
        )
        if receipt is None:
            return None
        if (
            receipt.command_type != command_type.value
            or receipt.request_digest != request_digest
        ):
            raise AgentRunIdempotencyConflictError(command.idempotency_key or "")
        return await self._run_result_with_supervision(run, supervision)

    async def _record_control_noop(
        self,
        *,
        run: AgentRun,
        supervision: AgentSupervisionSession,
        command: RunControlCommand,
        command_type: AgentControlCommand,
    ) -> AgentRunSnapshot:
        self._add_control_receipt(
            run=run,
            command=command,
            command_type=command_type,
        )
        await self._repository.flush()
        return await self._run_result_with_supervision(run, supervision)

    async def _lock_owned_run(
        self,
        command: RunControlCommand,
    ) -> tuple[AgentRun, AgentSupervisionSession]:
        run = await self._repository.get_run_for_owner(
            workspace_id=command.workspace_id,
            run_id=command.run_id,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            for_update=True,
        )
        if run is None:
            raise AgentRunNotFoundError(command.run_id)
        supervision = await self._repository.get_supervision_for_run(
            workspace_id=command.workspace_id,
            run_id=run.run_id,
            for_update=True,
        )
        if supervision is None:
            raise AgentControlIntegrityError(f"Run {run.run_id} 缺少唯一监督会话")
        return run, supervision

    async def _record_control_event(
        self,
        *,
        run: AgentRun,
        supervision: AgentSupervisionSession,
        command: RunControlCommand,
        event_type: AgentRunEventType,
        command_type: AgentControlCommand,
        now: datetime | None = None,
        invalidated_action_ids: tuple[str, ...] = (),
    ) -> AgentRunSnapshot:
        occurred_at = now or datetime.now(UTC)
        run.state_version += 1
        run.event_sequence += 1
        run.updated_at = occurred_at
        supervision.command_sequence += 1
        if command_type is AgentControlCommand.CANCEL:
            # 取消关闭了监督会话的决策边界：已批准但尚未执行的 Action 不得再执行。
            # pause / resume 只前移 command_sequence，不碰决策序号，已批准的 Action
            # 在恢复后照常执行。
            supervision.decision_sequence += 1
        supervision.updated_at = occurred_at
        payload = _control_event_payload(
            run,
            command.reason,
            invalidated_action_ids=invalidated_action_ids,
        )
        event_id = _new_id("agevt")
        event_hash = agent_run_event_hash(
            event_id=event_id,
            workspace_id=run.workspace_id,
            run_id=run.run_id,
            session_id=run.session_id,
            supervision_session_id=supervision.supervision_session_id,
            sequence=run.event_sequence,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type=event_type.value,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            node=None,
            request_id=command.request_id,
            payload=payload,
            previous_event_hash=run.last_event_hash,
            occurred_at=occurred_at,
        )
        event = AgentRunEvent(
            event_id=event_id,
            workspace_id=run.workspace_id,
            run_id=run.run_id,
            session_id=run.session_id,
            supervision_session_id=supervision.supervision_session_id,
            sequence=run.event_sequence,
            schema_version=_EVENT_SCHEMA_VERSION,
            event_type=event_type.value,
            actor_type=command.actor_type,
            actor_id=command.actor_id,
            request_id=command.request_id,
            payload=payload,
            previous_event_hash=run.last_event_hash,
            event_hash=event_hash,
            occurred_at=occurred_at,
        )
        run.last_event_hash = event_hash
        self._repository.add_event(event)
        self._add_control_receipt(
            run=run,
            command=command,
            command_type=command_type,
        )
        await self._repository.flush()
        return await self._run_result_with_supervision(run, supervision)

    def _add_control_receipt(
        self,
        *,
        run: AgentRun,
        command: RunControlCommand,
        command_type: AgentControlCommand,
    ) -> None:
        self._repository.add_control_receipt(
            AgentRunControlReceipt(
                command_id=_new_id("agcmd"),
                workspace_id=run.workspace_id,
                run_id=run.run_id,
                command_type=command_type.value,
                idempotency_key=command.idempotency_key or "",
                request_digest=_control_request_digest(command, command_type),
                result_event_sequence=run.event_sequence,
                actor_type=command.actor_type,
                actor_id=command.actor_id,
                request_id=command.request_id,
            )
        )

    def _model_option(self, model_id: str) -> AgentModelOption | None:
        return next(
            (item for item in self._available_models if item.id == model_id),
            None,
        )

    def _merge_configuration(
        self,
        base: AgentConfiguration,
        updates: Mapping[str, object],
    ) -> AgentConfiguration:
        supported_keys = {
            "model",
            "reasoning_effort",
            "permission_mode",
            "approval_policy",
        }
        unknown = set(updates) - supported_keys
        if unknown:
            raise AgentRunConflictError(
                "未知 Agent 配置字段: " + ", ".join(sorted(unknown))
            )
        try:
            model_value = updates.get("model", base.model)
            if not isinstance(model_value, str) or not model_value.strip():
                raise ValueError("model 必须是非空字符串")
            model_id = model_value.strip()
            model = self._model_option(model_id)
            if model is None:
                raise ValueError(f"当前 Agent 不允许模型 {model_id}")

            reasoning_value = updates.get("reasoning_effort", base.reasoning_effort)
            reasoning_effort = (
                None if reasoning_value is None else ReasoningEffort(reasoning_value)
            )
            supported_reasoning_efforts = model.supported_reasoning_efforts
            if (
                reasoning_effort is not None
                and reasoning_effort not in supported_reasoning_efforts
            ):
                supported = (
                    ", ".join(item.value for item in supported_reasoning_efforts)
                    or "none"
                )
                raise ValueError(
                    f"模型 {model_id} 不支持思考强度 "
                    f"{reasoning_effort.value}; 支持: {supported}"
                )

            permission_mode = SupervisionMode(
                updates.get("permission_mode", base.permission_mode)
            )
            if permission_mode is not SupervisionMode.ASK_ME:
                raise ValueError("当前 Agent 只允许 ask_me 权限模式")
            approval_policy = ApprovalPolicy(
                updates.get("approval_policy", base.approval_policy)
            )
            if approval_policy is not ApprovalPolicy.ALWAYS_ASK:
                raise ValueError("当前 Agent 只允许 always_ask 审批策略")
        except (TypeError, ValueError) as error:
            raise AgentRunConflictError(str(error)) from error
        return AgentConfiguration(
            model=model_id,
            reasoning_effort=reasoning_effort,
            permission_mode=permission_mode,
            approval_policy=approval_policy,
        )

    async def _session_configuration(
        self,
        session: AgentSession,
    ) -> tuple[AgentConfiguration, int, datetime]:
        message = await self._repository.get_latest_session_configuration(
            workspace_id=session.workspace_id,
            session_id=session.session_id,
            schema_version=_SESSION_CONFIGURATION_SCHEMA_VERSION,
        )
        if message is None:
            return self._default_configuration, 0, session.updated_at
        configuration, revision = _configuration_from_message(message)
        return configuration, revision, message.created_at

    def _append_configuration_message(
        self,
        *,
        session: AgentSession,
        configuration: AgentConfiguration,
        revision: int,
        actor_type: str,
        actor_id: str,
        request_id: str | None,
        now: datetime,
    ) -> None:
        session.message_sequence += 1
        session.updated_at = now
        content = {
            "revision": revision,
            "configuration": _configuration_mapping(configuration),
        }
        self._repository.add_message(
            AgentMessage(
                message_id=_new_id("agmsg"),
                workspace_id=session.workspace_id,
                session_id=session.session_id,
                run_id=None,
                sequence=session.message_sequence,
                role=AgentMessageRole.SYSTEM.value,
                message_type=AgentMessageType.SYSTEM_MESSAGE.value,
                content_schema_version=_SESSION_CONFIGURATION_SCHEMA_VERSION,
                content=content,
                content_hash=agent_message_content_hash(
                    schema_version=_SESSION_CONFIGURATION_SCHEMA_VERSION,
                    content=content,
                ),
                actor_type=actor_type,
                actor_id=actor_id,
                idempotency_key=(f"session-configuration:{revision}:{uuid4().hex}"),
                request_id=request_id,
                created_at=now,
            )
        )

    def _configuration_result(
        self,
        *,
        session: AgentSession,
        configuration: AgentConfiguration,
        revision: int,
        updated_at: datetime,
    ) -> AgentSessionConfigurationResult:
        return AgentSessionConfigurationResult(
            session_id=session.session_id,
            revision=revision,
            configuration=configuration,
            available_models=self._available_models,
            permission_modes=(SupervisionMode.ASK_ME,),
            approval_policies=(ApprovalPolicy.ALWAYS_ASK,),
            updated_at=updated_at,
        )

    async def _run_result(self, run: AgentRun) -> AgentRunSnapshot:
        supervision = await self._repository.get_supervision_for_run(
            workspace_id=run.workspace_id,
            run_id=run.run_id,
        )
        if supervision is None:
            raise AgentControlIntegrityError(f"Run {run.run_id} 缺少唯一监督会话")
        return await self._run_result_with_supervision(run, supervision)

    async def _run_result_with_supervision(
        self,
        run: AgentRun,
        supervision: AgentSupervisionSession,
    ) -> AgentRunSnapshot:
        message = await self._repository.get_initial_run_message(
            workspace_id=run.workspace_id,
            run_id=run.run_id,
        )
        requested_model, effective_model, approval_policy = (
            _run_configuration_from_message(message)
        )
        return _build_run_result(
            run,
            supervision,
            requested_model=requested_model,
            effective_model=effective_model,
            approval_policy=approval_policy,
        )

    def _require_run_processing_available(self) -> None:
        if not self._readiness.accepts_runs:
            missing = ",".join(self._readiness.missing_components)
            raise AgentRunsUnavailableError(
                "Agent 运行时尚未就绪，拒绝创建或恢复 Run: " + missing
            )


_TERMINAL_RUN_STATUSES = frozenset(
    {
        AgentRunStatus.COMPLETED,
        AgentRunStatus.FAILED,
        AgentRunStatus.MANUAL_REPAIR,
        AgentRunStatus.CANCELLED,
    }
)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def _keep_activity_timestamp(session: AgentSession, activity_at: datetime) -> None:
    """Write ``updated_at`` back unchanged and pin it into the UPDATE statement.

    Assigning the loaded value leaves the attribute clean, so the column stays out
    of the UPDATE and ``onupdate=func.now()`` overwrites it anyway. Flagging it as
    modified puts the original value into the SET clause, which suppresses the
    onupdate default. Unit tests hand in plain stand-ins; only mapped instances
    can be flagged.
    """

    session.updated_at = activity_at
    if sa_inspect(session, raiseerr=False) is not None:
        flag_modified(session, "updated_at")


def _session_result(
    session: AgentSession,
    *,
    configuration: AgentConfiguration | None = None,
    updated_at: datetime,
) -> AgentSessionResult:
    return AgentSessionResult(
        session_id=session.session_id,
        workspace_id=session.workspace_id,
        created_by_actor_id=session.owner_actor_id,
        title=session.title,
        created_at=session.created_at,
        updated_at=updated_at,
        pinned_at=session.pinned_at,
        archived_at=session.archived_at,
        configuration=configuration,
    )


def _encode_session_cursor(
    updated_at: datetime,
    session_id: str,
    *,
    pinned: bool = False,
) -> str:
    """Opaque keyset cursor. Clients must echo it, never parse or build it."""

    raw = f"v2|{int(pinned)}|{updated_at.isoformat()}|{session_id}".encode()
    return urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_session_cursor(
    cursor: str | None,
) -> tuple[bool, datetime, str] | None:
    if cursor is None:
        return None
    padded = cursor + "=" * (-len(cursor) % 4)
    try:
        raw = urlsafe_b64decode(padded.encode("ascii")).decode()
        version, pin_value, timestamp, session_id = raw.split("|", 3)
        if version != "v2" or pin_value not in {"0", "1"}:
            raise ValueError("unknown Agent Session cursor version")
        parsed = datetime.fromisoformat(timestamp)
    except (ValueError, UnicodeDecodeError, BinasciiError) as error:
        raise AgentSessionCursorError("Agent 会话游标无法解析") from error
    if not session_id or parsed.tzinfo is None:
        raise AgentSessionCursorError("Agent 会话游标缺少会话标识或时区")
    return pin_value == "1", parsed, session_id


def _build_run_summary(run: AgentRun) -> AgentRunSummaryResult:
    return AgentRunSummaryResult(
        run_id=run.run_id,
        session_id=run.session_id,
        workflow_name=run.workflow_name,
        workflow_version=run.workflow_version,
        purpose=run.purpose,
        status=AgentRunStatus(run.status),
        last_event_sequence=run.event_sequence,
        budget_usage=BudgetState.model_validate(run.budget_state),
        terminal_reason=run.terminal_reason,
        error_code=run.error_code,
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
        updated_at=run.updated_at,
    )


def _build_run_result(
    run: AgentRun,
    supervision: AgentSupervisionSession,
    *,
    requested_model: str | None = None,
    effective_model: str | None = None,
    approval_policy: ApprovalPolicy | None = None,
) -> AgentRunSnapshot:
    return AgentRunSnapshot(
        run_id=run.run_id,
        session_id=run.session_id,
        supervision_session_id=supervision.supervision_session_id,
        workspace_id=run.workspace_id,
        created_by_actor_id=run.created_by_actor_id,
        workflow_name=run.workflow_name,
        workflow_version=run.workflow_version,
        purpose=run.purpose,
        requested_mode=SupervisionMode(run.requested_mode),
        effective_mode=SupervisionMode(run.effective_mode),
        requested_reasoning_effort=(
            ReasoningEffort(run.requested_reasoning_effort)
            if run.requested_reasoning_effort is not None
            else None
        ),
        effective_reasoning_effort=(
            ReasoningEffort(run.effective_reasoning_effort)
            if run.effective_reasoning_effort is not None
            else None
        ),
        status=AgentRunStatus(run.status),
        revision=run.state_version,
        command_sequence=supervision.command_sequence,
        last_event_sequence=run.event_sequence,
        pending_input_id=supervision.pending_input_id,
        pending_input_version=supervision.pending_input_version,
        pending_action_id=supervision.pending_action_id,
        pending_action_version=supervision.pending_action_version,
        checkpoint_version=run.checkpoint_head_version,
        budget_limits=AgentBudget.model_validate(run.budget_limits),
        budget_usage=BudgetState.model_validate(run.budget_state),
        terminal_reason=run.terminal_reason,
        error_code=run.error_code,
        created_at=run.created_at,
        updated_at=run.updated_at,
        requested_model=requested_model,
        effective_model=effective_model,
        approval_policy=approval_policy,
    )


def _create_run_request_digest(command: CreateAgentRunCommand) -> str:
    payload: dict[str, object] = {
        "workspace_id": command.workspace_id,
        "actor_type": command.actor_type,
        "actor_id": command.actor_id,
        "session_id": command.session_id,
        "workflow_name": command.workflow_name,
        "workflow_version": command.workflow_version,
        "purpose": command.purpose,
        "mode": command.mode,
        "user_message": command.user_message,
        "budget": command.budget,
    }
    if command.reasoning_effort is not None:
        payload["reasoning_effort"] = command.reasoning_effort
    if command.model is not None:
        payload["model"] = command.model
    if command.approval_policy is not None:
        payload["approval_policy"] = command.approval_policy
    return agent_run_request_digest(payload)


def _configuration_mapping(
    configuration: AgentConfiguration,
) -> dict[str, object]:
    return {
        "model": configuration.model,
        "reasoning_effort": (
            configuration.reasoning_effort.value
            if configuration.reasoning_effort is not None
            else None
        ),
        "permission_mode": configuration.permission_mode.value,
        "approval_policy": configuration.approval_policy.value,
    }


def _configuration_from_message(
    message: AgentMessage,
) -> tuple[AgentConfiguration, int]:
    if (
        message.content_schema_version != _SESSION_CONFIGURATION_SCHEMA_VERSION
        or message.message_type != AgentMessageType.SYSTEM_MESSAGE.value
        or message.role != AgentMessageRole.SYSTEM.value
        or not isinstance(message.content, dict)
        or message.content_hash
        != agent_message_content_hash(
            schema_version=_SESSION_CONFIGURATION_SCHEMA_VERSION,
            content=message.content,
        )
    ):
        raise AgentControlIntegrityError("Agent Session 配置消息不符合持久化契约")
    raw_revision = message.content.get("revision")
    raw_configuration = message.content.get("configuration")
    if (
        not isinstance(raw_revision, int)
        or isinstance(raw_revision, bool)
        or raw_revision < 1
        or not isinstance(raw_configuration, dict)
    ):
        raise AgentControlIntegrityError("Agent Session 配置版本或载荷无效")
    try:
        raw_model = raw_configuration["model"]
        if not isinstance(raw_model, str) or not raw_model.strip():
            raise ValueError("invalid model")
        configuration = AgentConfiguration(
            model=raw_model.strip(),
            reasoning_effort=(
                ReasoningEffort(raw_configuration["reasoning_effort"])
                if raw_configuration.get("reasoning_effort") is not None
                else None
            ),
            permission_mode=SupervisionMode(raw_configuration["permission_mode"]),
            approval_policy=ApprovalPolicy(raw_configuration["approval_policy"]),
        )
        if configuration.permission_mode is not SupervisionMode.ASK_ME:
            raise ValueError("unsupported permission mode")
        if configuration.approval_policy is not ApprovalPolicy.ALWAYS_ASK:
            raise ValueError("unsupported approval policy")
    except (KeyError, TypeError, ValueError) as error:
        raise AgentControlIntegrityError("Agent Session 配置载荷无效") from error
    return configuration, raw_revision


def _run_configuration_from_message(
    message: AgentMessage | None,
) -> tuple[str | None, str | None, ApprovalPolicy | None]:
    if message is None:
        return None, None, None
    if (
        message.content_schema_version != _MESSAGE_SCHEMA_VERSION
        or message.message_type != AgentMessageType.USER_MESSAGE.value
        or message.role != AgentMessageRole.USER.value
        or not isinstance(message.content, dict)
        or message.content_hash
        != agent_message_content_hash(
            schema_version=_MESSAGE_SCHEMA_VERSION,
            content=message.content,
        )
    ):
        raise AgentControlIntegrityError("Agent Run 初始消息配置快照无效")
    content = message.content
    requested_model = _optional_snapshot_string(content, "requested_model")
    effective_model = _optional_snapshot_string(content, "effective_model")
    raw_approval_policy = content.get("approval_policy")
    raw_requested_approval_policy = content.get("requested_approval_policy")
    if "approval_policy" in content and not isinstance(raw_approval_policy, str):
        raise AgentControlIntegrityError("Agent Run 固化配置载荷无效")
    if "requested_approval_policy" in content and not isinstance(
        raw_requested_approval_policy, str
    ):
        raise AgentControlIntegrityError("Agent Run 固化配置载荷无效")
    try:
        if isinstance(raw_requested_approval_policy, str):
            ApprovalPolicy(raw_requested_approval_policy)
        return (
            requested_model,
            effective_model,
            (
                ApprovalPolicy(raw_approval_policy)
                if isinstance(raw_approval_policy, str)
                else None
            ),
        )
    except ValueError as error:
        raise AgentControlIntegrityError("Agent Run 固化配置载荷无效") from error


def _optional_snapshot_string(
    content: Mapping[str, object],
    key: str,
) -> str | None:
    if key not in content:
        return None
    value = content[key]
    if not isinstance(value, str) or not value.strip():
        raise AgentControlIntegrityError("Agent Run 固化配置载荷无效")
    return value.strip()


def _control_event_payload(
    run: AgentRun,
    reason: str | None,
    *,
    invalidated_action_ids: tuple[str, ...] = (),
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": run.status,
        "revision": run.state_version,
    }
    if reason is not None:
        payload["reason_digest"] = canonical_digest(_CONTROL_REASON_DOMAIN, reason)
    if invalidated_action_ids:
        payload["invalidated_action_ids"] = list(invalidated_action_ids)
    return payload


def _control_request_digest(
    command: RunControlCommand,
    command_type: AgentControlCommand,
) -> str:
    key = command.idempotency_key
    if key is None or not key or len(key) > 200:
        raise AgentRunConflictError("Idempotency-Key 长度必须为 1..200")
    return canonical_digest(
        _CONTROL_REQUEST_DOMAIN,
        {
            "workspace_id": command.workspace_id,
            "actor_type": command.actor_type,
            "actor_id": command.actor_id,
            "run_id": command.run_id,
            "command_type": command_type.value,
            "reason": command.reason,
        },
    )


def _message_result(message: AgentMessage) -> AgentMessageResult:
    return AgentMessageResult(
        message_id=message.message_id,
        session_id=message.session_id,
        run_id=message.run_id,
        sequence=message.sequence,
        role=AgentMessageRole(message.role),
        message_type=AgentMessageType(message.message_type),
        content_schema_version=message.content_schema_version,
        content=dict(message.content),
        pending_input_id=message.pending_input_id,
        created_at=message.created_at,
    )


def _input_response_content(
    command: SubmitAgentMessageCommand,
) -> dict[str, Any]:
    if not command.idempotency_key or len(command.idempotency_key) > 200:
        raise AgentRunConflictError("Idempotency-Key 长度必须为 1..200")
    if not command.pending_input_id or len(command.pending_input_id) > 64:
        raise AgentRunConflictError("pending_input_id 长度必须为 1..64")
    if command.pending_input_version < 1:
        raise AgentRunConflictError("pending_input_version 必须为正整数")
    if command.expected_checkpoint_version < 1:
        raise AgentRunConflictError("expected_checkpoint_version 必须为正整数")
    answers = dict(command.answers)
    if not answers or any(
        not isinstance(question_id, str)
        or not question_id
        or not isinstance(answer, str)
        or not answer.strip()
        for question_id, answer in answers.items()
    ):
        raise AgentRunConflictError("answers 必须包含非空 question_id 与回答")
    return {
        "pending_input_id": command.pending_input_id,
        "pending_input_version": command.pending_input_version,
        "checkpoint_version": command.expected_checkpoint_version,
        "answers": {key: value.strip() for key, value in answers.items()},
    }


def _same_input_response(
    message: AgentMessage,
    *,
    run: AgentRun,
    command: SubmitAgentMessageCommand,
    content_hash: str,
) -> bool:
    return (
        message.workspace_id == run.workspace_id
        and message.session_id == run.session_id
        and message.run_id == run.run_id
        and message.message_type == AgentMessageType.INPUT_RESPONSE.value
        and message.pending_input_id == command.pending_input_id
        and message.actor_type == command.actor_type
        and message.actor_id == command.actor_id
        and message.content_hash == content_hash
    )


def _validate_answers(
    request_message: AgentMessage,
    command: SubmitAgentMessageCommand,
) -> None:
    content = request_message.content
    if (
        request_message.content_schema_version != _MESSAGE_SCHEMA_VERSION
        or request_message.message_type != AgentMessageType.INPUT_REQUEST.value
        or request_message.pending_input_id != command.pending_input_id
        or not isinstance(content, dict)
        or content.get("pending_input_id") != command.pending_input_id
        or content.get("pending_input_version") != command.pending_input_version
        or content.get("checkpoint_version") != command.expected_checkpoint_version
        or request_message.content_hash
        != agent_message_content_hash(
            schema_version=_MESSAGE_SCHEMA_VERSION,
            content=content,
        )
    ):
        raise AgentControlIntegrityError(
            "pending input request binding or content hash is invalid"
        )
    questions = content.get("questions") if isinstance(content, dict) else None
    if not isinstance(questions, list) or not questions:
        raise AgentControlIntegrityError("pending input request questions are invalid")
    question_ids: list[str] = []
    for question in questions:
        question_id = (
            question.get("question_id") if isinstance(question, dict) else None
        )
        if not isinstance(question_id, str) or not question_id:
            raise AgentControlIntegrityError(
                "pending input request question identity is invalid"
            )
        question_ids.append(question_id)
    if len(set(question_ids)) != len(question_ids):
        raise AgentControlIntegrityError(
            "pending input request contains duplicate question identities"
        )
    if set(command.answers) != set(question_ids):
        raise AgentRunConflictError("回答必须与当前问题集合完全一致")


__all__ = [
    "AgentConfiguration",
    "AgentConfigurationCapabilitiesResult",
    "AgentControlCommand",
    "AgentControlIntegrityError",
    "AgentRunConflictError",
    "AgentRunEventPageResult",
    "AgentRunEventResult",
    "AgentRunIdempotencyConflictError",
    "AgentRunNotFoundError",
    "AgentRunPageResult",
    "AgentRunSnapshot",
    "AgentMessagePageResult",
    "AgentMessageResult",
    "AgentRuntimeReadiness",
    "AgentRuntimeComponentStatus",
    "AgentRunsUnavailableError",
    "AgentSessionNotFoundError",
    "AgentSessionStateConflictError",
    "AgentSessionConfigurationRevisionConflictError",
    "AgentSessionConfigurationResult",
    "AgentSessionResult",
    "CreateAgentRunCommand",
    "CreateAgentSessionCommand",
    "F1A_RUNTIME_NOT_READY",
    "RunControlCommand",
    "RunControlService",
    "SubmitAgentMessageCommand",
    "UpdateAgentSessionConfigurationCommand",
    "AgentModelOption",
]
