from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from artifex.agent.contracts import (
    AgentBudget,
    ApprovalPolicy,
    DecisionOutcome,
    DecisionSource,
    ModelIdentifier,
    SupervisionMode,
)
from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ApiMeta
from artifex.core.reasoning import ReasoningEffort
from artifex.models.agent import (
    AgentMessageRole,
    AgentMessageType,
    AgentNotificationKind,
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


class StrictAgentRequest(StrictRequestModel):
    model_config = ConfigDict(allow_inf_nan=False)


class AgentConfigurationPatchRequest(StrictAgentRequest):
    # Non-Optional annotations deliberately reject explicit JSON null while the
    # None default keeps omission distinguishable through exclude_unset.
    model: ModelIdentifier = None  # type: ignore[assignment]
    reasoning_effort: ReasoningEffort | None = None
    permission_mode: Literal[SupervisionMode.ASK_ME] = None  # type: ignore[assignment]
    approval_policy: Literal[ApprovalPolicy.ALWAYS_ASK] = None  # type: ignore[assignment]


class UpdateAgentSessionConfigurationRequest(StrictAgentRequest):
    expected_revision: int = Field(ge=0)
    configuration: AgentConfigurationPatchRequest


class CreateAgentSessionRequest(StrictAgentRequest):
    title: OptionalTitle | None = None
    configuration: AgentConfigurationPatchRequest | None = None


class CreateAgentRunRequest(StrictAgentRequest):
    workflow_name: Identifier
    workflow_version: ToolVersion
    purpose: NonEmptyText
    mode: Literal[SupervisionMode.ASK_ME] = SupervisionMode.ASK_ME
    model: ModelIdentifier | None = None
    reasoning_effort: ReasoningEffort | None = None
    approval_policy: Literal[ApprovalPolicy.ALWAYS_ASK] | None = None
    user_message: NonEmptyText


class AgentNotificationPreferencesRequest(StrictAgentRequest):
    desktop: bool
    web_push: bool
    email: bool
    sound: bool
    tab_badge: bool
    waiting_input: bool
    waiting_approval: bool
    completed: bool
    failed: bool


class AgentContextPreferencesRequest(StrictAgentRequest):
    history_enabled: bool
    history_retention_days: int = Field(ge=1, le=365, strict=True)


class UpdateAgentWorkbenchPreferencesRequest(StrictAgentRequest):
    expected_revision: int = Field(ge=0, strict=True)
    notifications: AgentNotificationPreferencesRequest
    context: AgentContextPreferencesRequest


class AgentPushSubscriptionKeysRequest(StrictAgentRequest):
    p256dh: str = Field(min_length=1, max_length=500)
    auth: str = Field(min_length=1, max_length=500)


class AgentPushSubscriptionRequest(StrictAgentRequest):
    endpoint: str = Field(min_length=1, max_length=4096)
    keys: AgentPushSubscriptionKeysRequest


class DisableAgentPushSubscriptionRequest(StrictAgentRequest):
    endpoint: str = Field(min_length=1, max_length=4096)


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


class AgentConfigurationData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    model: str
    reasoning_effort: ReasoningEffort | None
    permission_mode: Literal[SupervisionMode.ASK_ME]
    approval_policy: Literal[ApprovalPolicy.ALWAYS_ASK]


class AgentModelOptionData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    label: str
    supported_reasoning_efforts: list[ReasoningEffort]


class AgentConfigurationCapabilitiesData(BaseModel):
    default_configuration: AgentConfigurationData
    available_models: list[AgentModelOptionData]
    permission_modes: list[Literal[SupervisionMode.ASK_ME]]
    approval_policies: list[Literal[ApprovalPolicy.ALWAYS_ASK]]


class AgentSessionConfigurationData(BaseModel):
    session_id: str
    revision: int = Field(ge=0)
    configuration: AgentConfigurationData
    available_models: list[AgentModelOptionData]
    permission_modes: list[Literal[SupervisionMode.ASK_ME]]
    approval_policies: list[Literal[ApprovalPolicy.ALWAYS_ASK]]
    updated_at: datetime


class AgentNotificationPreferencesData(BaseModel):
    desktop: bool
    web_push: bool
    email: bool
    sound: bool
    tab_badge: bool
    waiting_input: bool
    waiting_approval: bool
    completed: bool
    failed: bool


class AgentContextPreferencesData(BaseModel):
    history_enabled: bool
    history_retention_days: int = Field(ge=1, le=365)


class AgentWorkbenchPreferencesData(BaseModel):
    revision: int = Field(ge=0)
    notifications: AgentNotificationPreferencesData
    context: AgentContextPreferencesData
    updated_at: datetime | None


class AgentNotificationData(BaseModel):
    notification_id: str
    run_id: str
    session_id: str
    kind: AgentNotificationKind
    source_event_sequence: int = Field(ge=1)
    title: str
    body: str
    read_at: datetime | None
    created_at: datetime


class AgentNotificationPageData(BaseModel):
    items: list[AgentNotificationData]
    unread_count: int = Field(ge=0)


class AgentNotificationDeliveryCapabilitiesData(BaseModel):
    web_push_enabled: bool
    web_push_public_key: str | None
    email_enabled: bool


class AgentPushSubscriptionData(BaseModel):
    subscription_id: str | None
    active: bool


class AgentSessionData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    session_id: str
    workspace_id: str
    created_by_actor_id: str
    title: str | None
    created_at: datetime
    updated_at: datetime
    pinned_at: datetime | None
    archived_at: datetime | None
    configuration: AgentConfigurationData | None = None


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
    requested_model: str | None = None
    effective_model: str | None = None
    approval_policy: ApprovalPolicy | None = None


class AgentRunSummaryData(BaseModel):
    """Task-track projection of a Run; use ``getAgentRun`` for the full state."""

    model_config = ConfigDict(from_attributes=True)

    run_id: str
    session_id: str
    workflow_name: str
    workflow_version: str
    purpose: str
    status: AgentRunStatus
    last_event_sequence: int = Field(ge=0)
    budget_usage: AgentBudgetUsage
    terminal_reason: str | None
    error_code: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AgentRunPageData(BaseModel):
    items: list[AgentRunSummaryData]
    after_sequence: int = Field(ge=0)
    next_after_sequence: int = Field(ge=0)
    has_more: bool


class AgentSessionSummaryData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    session_id: str
    workspace_id: str
    created_by_actor_id: str
    title: str | None
    run_count: int = Field(ge=0)
    active_run_count: int = Field(ge=0)
    latest_run: AgentRunSummaryData | None
    created_at: datetime
    updated_at: datetime
    pinned_at: datetime | None
    archived_at: datetime | None


class AgentSessionPageData(BaseModel):
    items: list[AgentSessionSummaryData]
    next_cursor: str | None = Field(
        description=(
            "不透明游标：仅可原样回传给下一次请求，"
            "客户端不得解析、拼接或自行构造。has_more 为 false 时恒为 null。"
        )
    )
    has_more: bool


class AgentRunArtifactLinkData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    relation: Literal["job", "job_version", "resume"]
    target_id: str


class AgentRunArtifactData(BaseModel):
    """One entity an approved Tool produced, projected from its Receipt.

    Only reviewed ``(tool_name, tool_version)`` pairs project an artifact, and
    only whitelisted output fields reach ``attributes``; raw Tool output is
    never forwarded.
    """

    model_config = ConfigDict(from_attributes=True)

    artifact_kind: Literal[
        "emerging_role_analysis",
        "job_graph",
        "match_report",
        "job_posting_import",
        "data_source",
    ]
    artifact_id: str
    invocation_id: str
    action_id: str
    tool_name: str
    tool_version: str
    attributes: dict[str, JsonValue]
    links: list[AgentRunArtifactLinkData]
    produced_at: datetime


class AgentRunArtifactListData(BaseModel):
    items: list[AgentRunArtifactData]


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
    type: Literal["connection.ready"]
    schema_version: Literal["artifex-agent-stream/1.0"]
    connection_id: str
    generation: int = Field(ge=1)
    workspace_id: str
    head_sequence: int = Field(ge=0)
    heartbeat_interval_ms: int = Field(ge=1)


class AgentEventFrame(BaseModel):
    type: Literal["agent.event"]
    schema_version: Literal["artifex-agent-stream/1.0"]
    event: AgentWorkspaceEventData


class AgentResyncRequiredFrame(BaseModel):
    type: Literal["connection.resync_required"]
    schema_version: Literal["artifex-agent-stream/1.0"]
    reason: Literal["cursor_gap"]
    requested_after_sequence: int = Field(ge=0)
    available_from_sequence: int = Field(ge=1)
    head_sequence: int = Field(ge=0)


class AgentHeartbeatFrame(BaseModel):
    type: Literal["connection.heartbeat"]
    schema_version: Literal["artifex-agent-stream/1.0"]
    head_sequence: int = Field(ge=0)
    sent_at: datetime


class AgentSessionResponse(BaseModel):
    success: Literal[True]
    data: AgentSessionData
    error: None
    meta: ApiMeta


class AgentConfigurationCapabilitiesResponse(BaseModel):
    success: Literal[True]
    data: AgentConfigurationCapabilitiesData
    error: None
    meta: ApiMeta


class AgentSessionConfigurationResponse(BaseModel):
    success: Literal[True]
    data: AgentSessionConfigurationData
    error: None
    meta: ApiMeta


class AgentRunResponse(BaseModel):
    success: Literal[True]
    data: AgentRunData
    error: None
    meta: ApiMeta


class AgentRunPageResponse(BaseModel):
    success: Literal[True]
    data: AgentRunPageData
    error: None
    meta: ApiMeta


class AgentActionResponse(BaseModel):
    success: Literal[True]
    data: AgentActionData
    error: None
    meta: ApiMeta


class AgentSessionPageResponse(BaseModel):
    success: Literal[True]
    data: AgentSessionPageData
    error: None
    meta: ApiMeta


class AgentRunArtifactListResponse(BaseModel):
    success: Literal[True]
    data: AgentRunArtifactListData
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
    cost_per_accepted_rmb、success_rate 等业务口径，不暴露 per_model 明细。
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
    total_cost_rmb: float = Field(ge=0)
    cost_per_accepted_rmb: float | None = Field(ge=0)


class AgentObservationSummaryResponse(BaseModel):
    success: Literal[True]
    data: AgentObservationSummaryData
    error: None
    meta: ApiMeta


class AgentRuntimeReadinessData(BaseModel):
    """服务端自有的 Run 处理就绪证明。

    ``accepts_runs`` 只由运行时生命周期在活体探测成功后置位；配置项与请求数据
    永远不能充当就绪证据。worker 中途退出会把它翻回 false，客户端据此禁用输入
    区，而不是让用户点下去才拿到 503。
    """

    accepts_runs: bool
    # 未就绪的组件名，已就绪时为空列表。
    missing_components: list[
        Literal["agent_worker", "postgres_checkpointer", "run_lease"]
    ]
    checked_at: datetime
    backend_version: str
    node: str
    components: list["AgentRuntimeComponentData"]


class AgentRuntimeComponentData(BaseModel):
    component: Literal["agent_worker", "postgres_checkpointer", "run_lease"]
    ready: bool
    checked_at: datetime
    version: str | None
    reason_code: str | None
    detail: str | None


class AgentRuntimeReadinessResponse(BaseModel):
    success: Literal[True]
    data: AgentRuntimeReadinessData
    error: None
    meta: ApiMeta


class AgentWorkbenchPreferencesResponse(BaseModel):
    success: Literal[True]
    data: AgentWorkbenchPreferencesData
    error: None
    meta: ApiMeta


class AgentNotificationPageResponse(BaseModel):
    success: Literal[True]
    data: AgentNotificationPageData
    error: None
    meta: ApiMeta


class AgentNotificationResponse(BaseModel):
    success: Literal[True]
    data: AgentNotificationData
    error: None
    meta: ApiMeta


class AgentNotificationDeliveryCapabilitiesResponse(BaseModel):
    success: Literal[True]
    data: AgentNotificationDeliveryCapabilitiesData
    error: None
    meta: ApiMeta


class AgentPushSubscriptionResponse(BaseModel):
    success: Literal[True]
    data: AgentPushSubscriptionData
    error: None
    meta: ApiMeta


class AgentRolloutStateData(BaseModel):
    """按 Workspace 的 Agent 放量状态。"""

    workspace_id: str
    stage: Literal["shadow", "ask_me", "review_for_me", "full_access"]
    updated_at: datetime
    # The service always returns these nullable fields.  Keep them required so
    # generated FastAPI OpenAPI matches the static public contract instead of
    # allowing clients to distinguish two equivalent response shapes.
    updated_by: str | None
    reason: str | None


class AgentRolloutStateResponse(BaseModel):
    success: Literal[True]
    data: AgentRolloutStateData
    error: None
    meta: ApiMeta


__all__ = [
    "AgentActionData",
    "AgentActionResponse",
    "AgentConfigurationCapabilitiesData",
    "AgentConfigurationCapabilitiesResponse",
    "AgentConfigurationData",
    "AgentConfigurationPatchRequest",
    "AgentLatency",
    "AgentMessageData",
    "AgentMessagePageData",
    "AgentMessagePageResponse",
    "AgentModelOptionData",
    "AgentNotificationData",
    "AgentNotificationDeliveryCapabilitiesData",
    "AgentNotificationDeliveryCapabilitiesResponse",
    "AgentNotificationPageData",
    "AgentNotificationPageResponse",
    "AgentNotificationResponse",
    "AgentNotificationPreferencesData",
    "AgentNotificationPreferencesRequest",
    "AgentPushSubscriptionData",
    "AgentPushSubscriptionKeysRequest",
    "AgentPushSubscriptionRequest",
    "AgentPushSubscriptionResponse",
    "AgentConnectionReadyFrame",
    "AgentEventFrame",
    "AgentHeartbeatFrame",
    "AgentObservationSummaryData",
    "AgentObservationSummaryResponse",
    "AgentResyncRequiredFrame",
    "AgentRolloutStateData",
    "AgentRolloutStateResponse",
    "AgentRunArtifactData",
    "AgentRunArtifactLinkData",
    "AgentRunArtifactListData",
    "AgentRunArtifactListResponse",
    "AgentRunControlRequest",
    "AgentRunData",
    "AgentRunEventData",
    "AgentRunEventPageData",
    "AgentRunEventPageResponse",
    "AgentRunPageData",
    "AgentRunPageResponse",
    "AgentRunResponse",
    "AgentRunStatus",
    "AgentRunSummaryData",
    "AgentRuntimeReadinessData",
    "AgentRuntimeComponentData",
    "AgentRuntimeReadinessResponse",
    "AgentStreamRunData",
    "AgentSessionData",
    "AgentSessionConfigurationData",
    "AgentSessionConfigurationResponse",
    "AgentSessionPageData",
    "AgentSessionPageResponse",
    "AgentSessionResponse",
    "AgentSessionSummaryData",
    "AgentWorkspaceEventData",
    "AgentWorkspaceEventPageData",
    "AgentWorkspaceEventPageResponse",
    "AgentWorkbenchPreferencesData",
    "AgentWorkbenchPreferencesResponse",
    "AgentContextPreferencesData",
    "AgentContextPreferencesRequest",
    "CreateAgentRunRequest",
    "DisableAgentPushSubscriptionRequest",
    "CreateAgentSessionRequest",
    "HumanActionDecisionRequest",
    "SubmitAgentMessageRequest",
    "UpdateAgentSessionConfigurationRequest",
    "UpdateAgentWorkbenchPreferencesRequest",
]
