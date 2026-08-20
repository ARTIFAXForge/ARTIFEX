from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from artifex.agent.contracts import (
    AgentBudget,
    DecisionOutcome,
    DecisionSource,
    SupervisionMode,
)
from artifex.api.schemas.data_source import ApiMeta
from artifex.core.reasoning import ReasoningEffort
from artifex.models.agent import (
    AgentMessageRole,
    AgentMessageType,
    AgentRunStatus,
    AgentRunEventType,
)
from artifex.models.agent_action import AgentActionStatus


Identifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
PendingInputIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
ToolVersion = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=32,
        pattern=r"^[1-9][0-9]*(?:\.[0-9]+){0,2}$",
    ),
]
NonEmptyText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000),
]
OptionalTitle = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
OptionalReason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=1_000),
]


class StrictAgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class CreateAgentSessionRequest(StrictAgentRequest):
    title: OptionalTitle | None = None


class CreateAgentRunRequest(StrictAgentRequest):
    workflow_name: Identifier
    workflow_version: ToolVersion
    purpose: NonEmptyText
    mode: Literal[SupervisionMode.ASK_ME] = SupervisionMode.ASK_ME
    reasoning_effort: ReasoningEffort | None = None
    user_message: NonEmptyText
    budget: AgentBudget = Field(default_factory=AgentBudget)


class AgentRunControlRequest(StrictAgentRequest):
    reason: OptionalReason | None = None


class SubmitAgentMessageRequest(StrictAgentRequest):
    """Bound answer to the single durable input currently awaited by a Run."""

    pending_input_id: PendingInputIdentifier
    pending_input_version: int = Field(ge=1, strict=True)
    expected_checkpoint_version: int = Field(ge=1, strict=True)
    answers: dict[Identifier, NonEmptyText] = Field(
        min_length=1,
        max_length=3,
        json_schema_extra={
            "propertyNames": {
                "minLength": 1,
                "maxLength": 200,
                "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
            },
            "additionalProperties": {
                "type": "string",
                "minLength": 1,
                "maxLength": 20_000,
            },
        },
    )


class HumanActionDecisionRequest(StrictAgentRequest):
    outcome: Literal[DecisionOutcome.APPROVE, DecisionOutcome.DENY]
    expected_action_digest: Annotated[
        str,
        StringConstraints(pattern=r"^[0-9a-f]{64}$"),
    ]
    expected_action_version: int = Field(ge=1, strict=True)
    reason: OptionalReason | None = None


class AgentSessionData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    session_id: str
    workspace_id: str
    created_by_actor_id: str
    title: str | None = None
    created_at: datetime
    updated_at: datetime


class AgentBudgetUsage(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    turns: int = Field(ge=0)
    llm_requests: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    tool_calls: int = Field(ge=0)


class AgentRunData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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
    revision: int = Field(ge=1)
    command_sequence: int = Field(ge=0)
    last_event_sequence: int = Field(ge=0)
    pending_input_id: str | None
    pending_input_version: int | None = Field(ge=0)
    pending_action_id: str | None
    pending_action_version: int | None = Field(ge=1)
    checkpoint_version: int | None = Field(ge=0)
    budget_limits: AgentBudget
    budget_usage: AgentBudgetUsage
    terminal_reason: str | None
    error_code: str | None
    created_at: datetime
    updated_at: datetime


class AgentRunEventData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: str
    run_id: str
    sequence: int = Field(ge=1)
    stream_sequence: int = Field(ge=1)
    event_type: AgentRunEventType
    payload: dict[str, JsonValue] = Field(
        description=(
            "run.progress/run.tool_called/run.tool_result 仅包含高层摘要、工具版本、"
            "风险/状态和 hash；不包含隐藏思维链、原始工具参数或工具结果正文。"
        )
    )
    created_at: datetime


class AgentRunEventPageData(BaseModel):
    items: list[AgentRunEventData]
    after_sequence: int = Field(ge=0)
    next_after_sequence: int = Field(ge=0)
    has_more: bool


class AgentMessageData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    message_id: str
    session_id: str
    run_id: str | None
    sequence: int = Field(ge=1)
    role: AgentMessageRole
    message_type: AgentMessageType
    content_schema_version: str
    content: dict[str, JsonValue]
    pending_input_id: str | None
    created_at: datetime


class AgentMessagePageData(BaseModel):
    items: list[AgentMessageData]
    after_sequence: int = Field(ge=0)
    next_after_sequence: int = Field(ge=0)
    has_more: bool


class AgentActionData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    action_id: str
    run_id: str
    invocation_id: str
    tool_name: str
    tool_version: str
    action_version: int = Field(ge=1)
    action_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    input_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    risk_level: int = Field(ge=0, le=3)
    status: AgentActionStatus
    summary: dict[str, JsonValue]
    current_decision_id: str | None
    current_decision_source: DecisionSource | None
    current_decision_outcome: DecisionOutcome | None
    created_at: datetime
    updated_at: datetime


class AgentStreamRunData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: str
    session_id: str
    status: AgentRunStatus
    revision: int = Field(ge=1)
    last_event_sequence: int = Field(ge=1)


class AgentWorkspaceEventData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: str
    stream_sequence: int = Field(ge=1)
    session_id: str
    run_id: str
    run_sequence: int = Field(ge=1)
    event_type: AgentRunEventType
    run: AgentStreamRunData | None
    message: AgentMessageData | None
    payload: dict[str, JsonValue] = Field(
        description=(
            "与 Run 事件相同的安全摘要载荷；Workspace 流不下发隐藏思维链、"
            "原始工具参数或工具结果正文。"
        )
    )
    occurred_at: datetime


class AgentWorkspaceEventPageData(BaseModel):
    items: list[AgentWorkspaceEventData]
    after_sequence: int = Field(ge=0)
    next_after_sequence: int = Field(ge=0)
    has_more: bool
    head_sequence: int = Field(ge=0)


class AgentConnectionReadyFrame(BaseModel):
    type: Literal["connection.ready"] = "connection.ready"
    schema_version: Literal["artifex-agent-stream/1.0"] = (
        "artifex-agent-stream/1.0"
    )
    connection_id: str
    generation: int = Field(ge=1)
    workspace_id: str
    head_sequence: int = Field(ge=0)
    heartbeat_interval_ms: int = Field(ge=1)


class AgentEventFrame(BaseModel):
    type: Literal["agent.event"] = "agent.event"
    schema_version: Literal["artifex-agent-stream/1.0"] = (
        "artifex-agent-stream/1.0"
    )
    event: AgentWorkspaceEventData


class AgentResyncRequiredFrame(BaseModel):
    type: Literal["connection.resync_required"] = "connection.resync_required"
    schema_version: Literal["artifex-agent-stream/1.0"] = (
        "artifex-agent-stream/1.0"
    )
    reason: Literal["cursor_gap"] = "cursor_gap"
    requested_after_sequence: int = Field(ge=0)
    available_from_sequence: int = Field(ge=1)
    head_sequence: int = Field(ge=0)


class AgentHeartbeatFrame(BaseModel):
    type: Literal["connection.heartbeat"] = "connection.heartbeat"
    schema_version: Literal["artifex-agent-stream/1.0"] = (
        "artifex-agent-stream/1.0"
    )
    head_sequence: int = Field(ge=0)
    sent_at: datetime


class AgentSessionResponse(BaseModel):
    success: Literal[True]
    data: AgentSessionData
    error: None
    meta: ApiMeta


class AgentRunResponse(BaseModel):
    success: Literal[True]
    data: AgentRunData
    error: None
    meta: ApiMeta


class AgentActionResponse(BaseModel):
    success: Literal[True]
    data: AgentActionData
    error: None
    meta: ApiMeta


class AgentRunEventPageResponse(BaseModel):
    success: Literal[True]
    data: AgentRunEventPageData
    error: None
    meta: ApiMeta


class AgentMessagePageResponse(BaseModel):
    success: Literal[True]
    data: AgentMessagePageData
    error: None
    meta: ApiMeta


class AgentWorkspaceEventPageResponse(BaseModel):
    success: Literal[True]
    data: AgentWorkspaceEventPageData
    error: None
    meta: ApiMeta


class AgentLatency(BaseModel):
    """Agent 观测延迟百分位（毫秒）。"""

    p50: int | None = Field(ge=0)
    p95: int | None = Field(ge=0)
    p99: int | None = Field(ge=0)


class AgentObservationSummaryData(BaseModel):
    """Agent 观测摘要：对外暴露的关键指标子集。

    聚合 :class:`ObservationSummary` 结果，聚焦 p50/p95/p99 延迟、
    cost_per_accepted_usd、success_rate 等业务口径，不暴露 per_model 明细。
    """

    total_records: int = Field(ge=0)
    total_requests: int = Field(ge=0)
    total_input_tokens: int = Field(ge=0)
    total_output_tokens: int = Field(ge=0)
    total_cache_read_tokens: int = Field(ge=0)
    total_cache_write_tokens: int = Field(ge=0)
    latency_ms: AgentLatency
    cache_hit_rate: float | None = Field(ge=0, le=1)
    empty_result_rate: float | None = Field(ge=0, le=1)
    success_rate: float | None = Field(ge=0, le=1)
    expert_intervention_rate: float | None = Field(ge=0, le=1)
    accepted_count: int = Field(ge=0)
    total_cost_usd: float = Field(ge=0)
    cost_per_accepted_usd: float | None = Field(ge=0)


class AgentObservationSummaryResponse(BaseModel):
    success: Literal[True]
    data: AgentObservationSummaryData
    error: None
    meta: ApiMeta


class AgentRolloutStateData(BaseModel):
    """按 Workspace 的 Agent 放量状态。"""

    workspace_id: str
    stage: Literal["shadow", "ask_me", "review_for_me", "full_access"]
    updated_at: datetime
    updated_by: str | None = None
    reason: str | None = None


class AgentRolloutStateResponse(BaseModel):
    success: Literal[True]
    data: AgentRolloutStateData
    error: None
    meta: ApiMeta


__all__ = [
    "AgentActionData",
    "AgentActionResponse",
    "AgentLatency",
    "AgentMessageData",
    "AgentMessagePageData",
    "AgentMessagePageResponse",
    "AgentConnectionReadyFrame",
    "AgentEventFrame",
    "AgentHeartbeatFrame",
    "AgentObservationSummaryData",
    "AgentObservationSummaryResponse",
    "AgentResyncRequiredFrame",
    "AgentRolloutStateData",
    "AgentRolloutStateResponse",
    "AgentRunControlRequest",
    "AgentRunData",
    "AgentRunEventData",
    "AgentRunEventPageData",
    "AgentRunEventPageResponse",
    "AgentRunResponse",
    "AgentRunStatus",
    "AgentStreamRunData",
    "AgentSessionData",
    "AgentSessionResponse",
    "AgentWorkspaceEventData",
    "AgentWorkspaceEventPageData",
    "AgentWorkspaceEventPageResponse",
    "CreateAgentRunRequest",
    "CreateAgentSessionRequest",
    "HumanActionDecisionRequest",
    "SubmitAgentMessageRequest",
]
