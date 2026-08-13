from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from artifex.agent.contracts import AgentBudget, SupervisionMode
from artifex.api.schemas.data_source import ApiMeta
from artifex.models.agent import AgentRunStatus


Identifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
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
    user_message: NonEmptyText
    budget: AgentBudget = Field(default_factory=AgentBudget)


class AgentRunControlRequest(StrictAgentRequest):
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
    status: AgentRunStatus
    revision: int = Field(ge=1)
    command_sequence: int = Field(ge=0)
    last_event_sequence: int = Field(ge=0)
    budget_limits: AgentBudget
    budget_usage: AgentBudgetUsage
    terminal_reason: str | None = None
    error_code: str | None = None
    created_at: datetime
    updated_at: datetime


class AgentRunEventData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: str
    run_id: str
    sequence: int = Field(ge=1)
    event_type: str
    payload: dict[str, JsonValue]
    created_at: datetime


class AgentRunEventPageData(BaseModel):
    items: list[AgentRunEventData]
    after_sequence: int = Field(ge=0)
    next_after_sequence: int = Field(ge=0)
    has_more: bool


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


class AgentRunEventPageResponse(BaseModel):
    success: Literal[True]
    data: AgentRunEventPageData
    error: None
    meta: ApiMeta


__all__ = [
    "AgentRunControlRequest",
    "AgentRunData",
    "AgentRunEventData",
    "AgentRunEventPageData",
    "AgentRunEventPageResponse",
    "AgentRunResponse",
    "AgentRunStatus",
    "AgentSessionData",
    "AgentSessionResponse",
    "CreateAgentRunRequest",
    "CreateAgentSessionRequest",
]
