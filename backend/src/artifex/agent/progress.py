"""Safe, durable progress updates for the remote Agent timeline.

The Agent never sends hidden model reasoning to the client.  It emits short
user-facing summaries and redacted Tool metadata through the same append-only
Workspace event stream used for Run recovery and WebSocket downlink.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

from artifex.models.agent import AgentRunEventType
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.agent import AgentRunLeaseRepository, RunLeaseClaim
from artifex.storage.postgres.workspace_scope import set_workspace_scope


ProgressPhase = Literal["planning", "tool", "waiting", "finalizing", "error"]
ProgressStatus = Literal[
    "started",
    "succeeded",
    "failed",
    "denied",
    "invalid",
    "waiting_human",
    "waiting_ai",
]
SafeSummary = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=240),
]
SafeIdentifier = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
SafeErrorCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z][A-Za-z0-9_.:-]*$",
    ),
]


class AgentProgressPayload(BaseModel):
    """Bounded event payload; raw prompts, arguments, and Tool outputs are absent."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    phase: ProgressPhase
    summary: SafeSummary
    call_id: SafeIdentifier | None = None
    tool_name: SafeIdentifier | None = None
    tool_version: SafeIdentifier | None = None
    status: ProgressStatus | None = None
    risk_level: int | None = Field(default=None, ge=0, le=3)
    input_digest: Digest | None = None
    output_digest: Digest | None = None
    error_code: SafeErrorCode | None = None
    action_id: SafeIdentifier | None = None
    action_version: int | None = Field(default=None, ge=1)
    approval_required: bool | None = None
    result_keys: list[SafeIdentifier] | None = Field(default=None, max_length=50)


class AgentProgressSink(Protocol):
    """One bounded progress event emitted during a fenced Run attempt."""

    async def emit(
        self,
        *,
        event_type: AgentRunEventType,
        payload: Mapping[str, object],
        node: str | None = None,
    ) -> None: ...


class NullAgentProgressSink:
    """Default sink for in-memory graphs and unit tests."""

    async def emit(
        self,
        *,
        event_type: AgentRunEventType,
        payload: Mapping[str, object],
        node: str | None = None,
    ) -> None:
        del event_type, payload, node


class AgentProgressLeaseLostError(RuntimeError):
    """The attempt lost its exact Run fence while publishing progress."""


class PostgresAgentProgressSink:
    """Persist progress in short transactions and the current Run fence."""

    _EVENT_TYPES = frozenset(
        {
            AgentRunEventType.RUN_PROGRESS,
            AgentRunEventType.RUN_TOOL_CALLED,
            AgentRunEventType.RUN_TOOL_RESULT,
        }
    )

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        claim: RunLeaseClaim,
    ) -> None:
        self._session_factory = session_factory
        self._claim = claim

    async def emit(
        self,
        *,
        event_type: AgentRunEventType,
        payload: Mapping[str, object],
        node: str | None = None,
    ) -> None:
        try:
            event_type = AgentRunEventType(event_type)
        except ValueError as exc:
            raise ValueError(
                "Agent progress sink only accepts progress/tool events"
            ) from exc
        if event_type not in self._EVENT_TYPES:
            raise ValueError("Agent progress sink only accepts progress/tool events")
        normalized = AgentProgressPayload.model_validate(dict(payload)).model_dump(
            mode="json",
            exclude_none=True,
        )
        async with self._session_factory() as session:
            set_workspace_scope(session, self._claim.workspace_id)
            try:
                repository = AgentRunLeaseRepository(session)
                accepted = await repository.append_runtime_event(
                    workspace_id=self._claim.workspace_id,
                    run_id=self._claim.run_id,
                    worker_id=self._claim.worker_id,
                    attempt_count=self._claim.attempt_count,
                    event_type=event_type,
                    node=node,
                    payload=normalized,
                )
                if not accepted:
                    raise AgentProgressLeaseLostError(
                        "Agent progress publish lost its Run fence"
                    )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise


__all__ = [
    "AgentProgressLeaseLostError",
    "AgentProgressPayload",
    "AgentProgressSink",
    "NullAgentProgressSink",
    "PostgresAgentProgressSink",
]
