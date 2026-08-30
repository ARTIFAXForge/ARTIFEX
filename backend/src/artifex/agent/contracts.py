"""Strict, persistence-neutral contracts for the ARTIFEX Agent foundation."""

from __future__ import annotations

from enum import IntEnum, StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    NonNegativeInt,
    PositiveInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from artifex.core.reasoning import ReasoningEffort
from artifex.identity.permissions import Permission


AGENT_CONTRACT_VERSION = "artifex-agent/1.0"
ACTION_SCHEMA_VERSION = "artifex-action/1.0"

NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
Identifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
ModelIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=300,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/#-]*$",
    ),
]
InputQuestionIdentifier = Annotated[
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
ToolName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=3,
        pattern=r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$",
    ),
]
ToolVersion = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        pattern=r"^[1-9][0-9]*(?:\.[0-9]+){0,2}$",
    ),
]
Sha256Hex = Annotated[
    str,
    StringConstraints(pattern=r"^[0-9a-f]{64}$"),
]


class StrictContract(BaseModel):
    """Base for immutable contracts crossing Agent component boundaries."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class SupervisionMode(StrEnum):
    ASK_ME = "ask_me"
    REVIEW_FOR_ME = "review_for_me"
    FULL_ACCESS = "full_access"


class ApprovalPolicy(StrEnum):
    """Server-enforced approval behavior for governed Agent actions."""

    ALWAYS_ASK = "always_ask"


class DecisionSource(StrEnum):
    HUMAN = "human"
    AI = "ai"
    POLICY = "policy"


class DecisionOutcome(StrEnum):
    APPROVE = "approve"
    DENY = "deny"
    ESCALATE = "escalate"
    ABSTAIN = "abstain"


class DecisionPath(StrEnum):
    HUMAN_REVIEW = "human_review"
    AI_REVIEW = "ai_review"
    POLICY_DENY = "policy_deny"
    POLICY_APPROVE = "policy_approve"


class RiskLevel(IntEnum):
    R0 = 0
    R1 = 1
    R2 = 2
    R3 = 3
    R4 = 4


class RiskClassificationStatus(StrEnum):
    CLASSIFIED = "classified"
    UNKNOWN = "unknown"
    ERROR = "error"


class SideEffectKind(StrEnum):
    NONE = "none"
    LOCAL_TRANSACTION = "local_transaction"
    EXTERNAL = "external"


class ToolConcurrency(StrEnum):
    SERIAL = "serial"
    PARALLEL_READ = "parallel_read"


class IdempotencyStrategy(StrEnum):
    NONE = "none"
    INVOCATION_KEY = "invocation_key"
    BUSINESS_KEY = "business_key"
    PROVIDER_KEY = "provider_key"


class ReconciliationStrategy(StrEnum):
    NONE = "none"
    LOOKUP_BY_IDEMPOTENCY_KEY = "lookup_by_idempotency_key"
    MANUAL_REPAIR = "manual_repair"


class RedactionPolicy(StrEnum):
    """F0 registration assertion for outputs already shaped as safe DTOs.

    This is deliberately not a generic runtime sanitizer. The production
    Registry stays empty until each real Tool has a reviewed projection DTO;
    content-aware redactors belong with those future domain adapters.
    """

    SAFE_PROJECTION_V1 = "safe_projection_v1"


class AdmissionRoute(StrEnum):
    EXECUTE_NOW = "execute_now"
    REQUIRE_HUMAN = "require_human"
    REQUIRE_AI = "require_ai"
    DENY = "deny"


class ObservationStatus(StrEnum):
    SUCCEEDED = "succeeded"
    INVALID = "invalid"
    DENIED = "denied"
    WAITING_HUMAN = "waiting_human"
    WAITING_AI = "waiting_ai"
    FAILED = "failed"


class PlannerTurnKind(StrEnum):
    FINAL = "final"
    TOOL_CALLS = "tool_calls"
    INPUT_REQUEST = "input_request"


class TerminalReason(StrEnum):
    COMPLETED = "completed"
    WAITING_INPUT = "waiting_input"
    WAITING_HUMAN = "waiting_human"
    WAITING_AI = "waiting_ai"
    DENIED = "denied"
    BUDGET_EXHAUSTED = "budget_exhausted"
    FAILED = "failed"


class VersionedRef(StrictContract):
    id: Identifier
    revision: PositiveInt


class SchemaRef(StrictContract):
    id: Identifier
    version: ToolVersion
    sha256: Sha256Hex


class ExactToolRef(StrictContract):
    name: ToolName
    version: ToolVersion
    impact_class: Identifier
    tool_spec_digest: Sha256Hex
    declared_risk: RiskLevel
    required_permissions: tuple[Permission, ...]

    @field_validator("required_permissions")
    @classmethod
    def normalize_required_permissions(
        cls,
        values: tuple[Permission, ...],
    ) -> tuple[Permission, ...]:
        if not values or len(values) != len(set(values)):
            raise ValueError("exact Tool permissions must be non-empty and unique")
        return tuple(sorted(values, key=str))


class ResourceBinding(StrictContract):
    resource_type: Identifier
    resource_id: Identifier
    version: NonEmptyString
    content_hash: Sha256Hex
    precondition: NonEmptyString | None = None


class EvidenceHashRef(StrictContract):
    evidence_id: Identifier
    version: NonEmptyString
    content_hash: Sha256Hex


class RiskAssessment(StrictContract):
    declared_risk: RiskLevel
    classifier_ref: VersionedRef
    status: RiskClassificationStatus
    classified_risk: RiskLevel | None
    effective_risk: RiskLevel
    reason_code: Identifier

    @model_validator(mode="after")
    def validate_fail_closed_risk(self) -> RiskAssessment:
        if self.status is RiskClassificationStatus.CLASSIFIED:
            if self.classified_risk is None:
                raise ValueError("classified risk requires classified_risk")
            expected = max(self.declared_risk, self.classified_risk)
            if self.effective_risk != expected:
                raise ValueError("effective_risk must not downgrade declared risk")
            return self
        if self.classified_risk is not None:
            raise ValueError("unclassified risk cannot carry classified_risk")
        if self.effective_risk is not RiskLevel.R3:
            raise ValueError("unknown or errored risk must fail closed as R3")
        return self


class ActionDigestPayload(StrictContract):
    schema_version: Literal["artifex-action/1.0"] = ACTION_SCHEMA_VERSION
    action_id: Identifier
    invocation_id: Identifier
    workspace_id: Identifier
    run_id: Identifier
    on_behalf_of_actor_id: Identifier
    effective_mode: SupervisionMode
    tool: ExactToolRef
    canonical_input_digest: Sha256Hex
    purpose: NonEmptyString
    risk: RiskAssessment
    resource_bindings: tuple[ResourceBinding, ...]
    required_permissions: tuple[Permission, ...]

    @field_validator("resource_bindings")
    @classmethod
    def normalize_resource_bindings(
        cls,
        values: tuple[ResourceBinding, ...],
    ) -> tuple[ResourceBinding, ...]:
        keys = [(item.resource_type, item.resource_id) for item in values]
        if len(keys) != len(set(keys)):
            raise ValueError("resource bindings must be unique")
        return tuple(
            sorted(values, key=lambda item: (item.resource_type, item.resource_id))
        )

    @field_validator("required_permissions")
    @classmethod
    def normalize_permissions(
        cls,
        values: tuple[Permission, ...],
    ) -> tuple[Permission, ...]:
        if len(values) != len(set(values)):
            raise ValueError("required permissions must be unique")
        return tuple(sorted(values, key=str))

    @model_validator(mode="after")
    def validate_against_exact_tool(self) -> ActionDigestPayload:
        if self.risk.declared_risk != self.tool.declared_risk:
            raise ValueError("Action risk must match the exact Tool contract")
        if self.required_permissions != self.tool.required_permissions:
            raise ValueError("Action permissions must match the exact Tool contract")
        return self


class ProposedToolCall(StrictContract):
    call_id: Identifier
    tool_name: ToolName
    tool_version: ToolVersion
    arguments: dict[str, JsonValue]


class AgentInputOption(StrictContract):
    """One optional convenience choice; free-text answers remain valid."""

    label: NonEmptyString
    description: NonEmptyString | None = None


class AgentInputQuestion(StrictContract):
    """A bounded, read-only clarification question proposed by the Planner."""

    question_id: InputQuestionIdentifier
    prompt: NonEmptyString
    options: tuple[AgentInputOption, ...] = ()

    @field_validator("options")
    @classmethod
    def validate_options(
        cls,
        values: tuple[AgentInputOption, ...],
    ) -> tuple[AgentInputOption, ...]:
        if values and not 2 <= len(values) <= 4:
            raise ValueError("question options must contain between 2 and 4 items")
        labels = [item.label for item in values]
        if len(labels) != len(set(labels)):
            raise ValueError("question option labels must be unique")
        return values


class ProposedInputRequest(StrictContract):
    """Planner-owned question proposal without server-owned correlation data."""

    questions: tuple[AgentInputQuestion, ...]

    @field_validator("questions")
    @classmethod
    def validate_questions(
        cls,
        values: tuple[AgentInputQuestion, ...],
    ) -> tuple[AgentInputQuestion, ...]:
        if not 1 <= len(values) <= 3:
            raise ValueError("input request must contain between 1 and 3 questions")
        question_ids = [item.question_id for item in values]
        if len(question_ids) != len(set(question_ids)):
            raise ValueError("input request question ids must be unique")
        return values


class AgentInputRequest(ProposedInputRequest):
    """Server-correlated request stored in graph state and persistence."""

    pending_input_id: PendingInputIdentifier
    pending_input_version: PositiveInt


class AgentInputResponse(StrictContract):
    """A response bound to one exact pending request and version."""

    pending_input_id: PendingInputIdentifier
    pending_input_version: PositiveInt
    answers: dict[InputQuestionIdentifier, NonEmptyString]

    @field_validator("answers")
    @classmethod
    def normalize_answers(
        cls,
        values: dict[str, str],
    ) -> dict[str, str]:
        if not values:
            raise ValueError("input response requires at least one answer")
        return dict(sorted(values.items()))


class AgentInputExchange(StrictContract):
    """Completed clarification supplied to the next Planner turn as data."""

    request: AgentInputRequest
    response: AgentInputResponse

    @model_validator(mode="after")
    def validate_binding(self) -> AgentInputExchange:
        if (
            self.response.pending_input_id != self.request.pending_input_id
            or self.response.pending_input_version != self.request.pending_input_version
        ):
            raise ValueError("input response does not match its pending request")
        expected = {question.question_id for question in self.request.questions}
        if set(self.response.answers) != expected:
            raise ValueError(
                "input response must answer every pending question exactly"
            )
        return self


class AgentPendingAction(StrictContract):
    """Checkpoint-safe projection of one immutable ActionRequest."""

    action_id: Identifier
    action_version: PositiveInt
    action_digest: Sha256Hex
    invocation_id: Identifier
    call_id: Identifier
    tool_name: ToolName
    tool_version: ToolVersion
    input_digest: Sha256Hex
    risk_level: RiskLevel
    summary: dict[str, JsonValue]


class AgentDecisionResume(StrictContract):
    """Server-owned resume value for one exact persisted Decision."""

    decision_id: Identifier
    action_id: Identifier
    action_version: PositiveInt
    action_digest: Sha256Hex
    outcome: DecisionOutcome


class PlannerTurn(StrictContract):
    schema_version: Literal["artifex-agent/1.0"] = AGENT_CONTRACT_VERSION
    kind: PlannerTurnKind
    final_response: NonEmptyString | None = None
    tool_calls: tuple[ProposedToolCall, ...] = ()
    input_request: ProposedInputRequest | None = None

    @model_validator(mode="after")
    def validate_turn_shape(self) -> PlannerTurn:
        if self.kind is PlannerTurnKind.FINAL:
            if (
                self.final_response is None
                or self.tool_calls
                or self.input_request is not None
            ):
                raise ValueError("final turn requires only final_response")
            return self
        if self.kind is PlannerTurnKind.TOOL_CALLS:
            if (
                self.final_response is not None
                or not self.tool_calls
                or self.input_request is not None
            ):
                raise ValueError("tool_calls turn requires only tool calls")
            call_ids = [call.call_id for call in self.tool_calls]
            if len(call_ids) != len(set(call_ids)):
                raise ValueError("tool call ids must be unique within a turn")
            return self
        if (
            self.final_response is not None
            or self.tool_calls
            or self.input_request is None
        ):
            raise ValueError("input_request turn requires only an input request")
        return self


class ToolObservation(StrictContract):
    call_id: Identifier
    tool_name: ToolName
    tool_version: ToolVersion
    status: ObservationStatus
    output: JsonValue | None = None
    error_code: Identifier | None = None
    message: NonEmptyString | None = None
    input_digest: Sha256Hex | None = None
    pending_action: AgentPendingAction | None = None

    @model_validator(mode="after")
    def validate_observation_shape(self) -> ToolObservation:
        if self.status is ObservationStatus.SUCCEEDED:
            if (
                self.output is None
                or self.error_code is not None
                or self.pending_action is not None
            ):
                raise ValueError("successful observation requires output only")
            return self
        if self.error_code is None:
            raise ValueError("non-success observation requires an error_code")
        if (
            self.status
            not in {
                ObservationStatus.WAITING_HUMAN,
                ObservationStatus.WAITING_AI,
            }
            and self.pending_action is not None
        ):
            raise ValueError("only a decision wait can carry a pending Action")
        return self


class AgentBudget(StrictContract):
    max_turns: int = Field(default=8, ge=1, le=100)
    max_llm_requests: int = Field(default=12, ge=1, le=200)
    max_tool_calls: int = Field(default=16, ge=0, le=500)
    max_repeated_action: int = Field(default=2, ge=1, le=20)


class BudgetState(StrictContract):
    turns: int = Field(default=0, ge=0)
    llm_requests: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    signature_counts: dict[str, int] = Field(default_factory=dict)
    tool_counts: dict[str, int] = Field(default_factory=dict)

    @field_validator("signature_counts", "tool_counts")
    @classmethod
    def validate_count_maps(cls, values: dict[str, int]) -> dict[str, int]:
        if any(not key or count < 0 for key, count in values.items()):
            raise ValueError("budget count maps require non-empty keys and counts >= 0")
        return values


class AgentRuntimeCapabilities(StrictContract):
    enabled_modes: tuple[SupervisionMode, ...] = (SupervisionMode.ASK_ME,)
    enabled_decision_sources: tuple[DecisionSource, ...] = ()
    maximum_tool_risk: RiskLevel = RiskLevel.R2

    @field_validator("enabled_modes", "enabled_decision_sources")
    @classmethod
    def require_unique_capabilities(cls, values: tuple) -> tuple:
        if len(values) != len(set(values)):
            raise ValueError("capabilities must be unique")
        return values


class AgentRunRequest(StrictContract):
    """Untrusted run command; identity and permissions are never accepted here."""

    schema_version: Literal["artifex-agent/1.0"] = AGENT_CONTRACT_VERSION
    run_id: Identifier
    session_id: Identifier
    workflow_name: Identifier
    workflow_version: ToolVersion
    purpose: NonEmptyString
    mode: SupervisionMode = SupervisionMode.ASK_ME
    model: ModelIdentifier | None = None
    reasoning_effort: ReasoningEffort | None = None
    approval_policy: ApprovalPolicy = ApprovalPolicy.ALWAYS_ASK
    user_message: NonEmptyString
    budget: AgentBudget = Field(default_factory=AgentBudget)
    request_id: str | None = None


class AgentContextMessage(StrictContract):
    sequence: NonNegativeInt
    role: Literal["user", "assistant", "system"]
    text: NonEmptyString
    token_count: NonNegativeInt


class AgentAuthorizationSnapshot(StrictContract):
    """Server-owned identity/RBAC snapshot, kept outside the public command."""

    snapshot_ref: VersionedRef
    actor_id: Identifier
    workspace_id: Identifier
    permissions: tuple[Permission, ...]
    workspace_authz_epoch: NonNegativeInt

    @field_validator("permissions")
    @classmethod
    def normalize_permissions(
        cls,
        values: tuple[Permission, ...],
    ) -> tuple[Permission, ...]:
        if len(values) != len(set(values)):
            raise ValueError("permissions must be unique")
        return tuple(sorted(values, key=str))


class ToolCatalogEntry(StrictContract):
    name: ToolName
    version: ToolVersion
    description: NonEmptyString
    input_schema: dict[str, JsonValue]
    risk_level: RiskLevel
    impact_class: Identifier
    required_permissions: tuple[Permission, ...]
    allowed_decision_sources: tuple[DecisionSource, ...]


class PlannerRequest(StrictContract):
    run_id: Identifier
    workspace_id: Identifier
    actor_id: Identifier
    workflow_name: Identifier
    workflow_version: ToolVersion
    purpose: NonEmptyString
    mode: SupervisionMode
    model: ModelIdentifier | None = None
    reasoning_effort: ReasoningEffort | None = None
    user_message: NonEmptyString
    observations: tuple[ToolObservation, ...]
    input_exchanges: tuple[AgentInputExchange, ...] = ()
    context_history: tuple[AgentContextMessage, ...] = ()
    tools: tuple[ToolCatalogEntry, ...]
    turn_number: PositiveInt
    remaining_llm_requests: PositiveInt
    request_id: str | None = None


class ToolExecutionContext(StrictContract):
    run_id: Identifier
    authorization_snapshot_ref: VersionedRef
    workspace_id: Identifier
    actor_id: Identifier
    purpose: NonEmptyString
    mode: SupervisionMode
    permissions: tuple[Permission, ...]
    enabled_decision_sources: tuple[DecisionSource, ...] = ()
    maximum_tool_risk: RiskLevel

    @field_validator("permissions", "enabled_decision_sources")
    @classmethod
    def require_unique_context_values(cls, values: tuple) -> tuple:
        if len(values) != len(set(values)):
            raise ValueError("Tool context capabilities must be unique")
        return tuple(sorted(values, key=str))


class AgentRunResult(StrictContract):
    run_id: Identifier
    terminal_reason: TerminalReason
    final_response: str | None = None
    pending_call_id: str | None = None
    pending_input: AgentInputRequest | None = None
    error_code: str | None = None
    observations: tuple[ToolObservation, ...] = ()
    budget_state: BudgetState


__all__ = [
    "ACTION_SCHEMA_VERSION",
    "AGENT_CONTRACT_VERSION",
    "ActionDigestPayload",
    "AdmissionRoute",
    "ApprovalPolicy",
    "AgentInputExchange",
    "AgentInputOption",
    "AgentInputQuestion",
    "AgentInputRequest",
    "AgentInputResponse",
    "AgentPendingAction",
    "AgentDecisionResume",
    "AgentAuthorizationSnapshot",
    "AgentBudget",
    "AgentRunRequest",
    "AgentRunResult",
    "AgentRuntimeCapabilities",
    "BudgetState",
    "DecisionOutcome",
    "DecisionPath",
    "DecisionSource",
    "EvidenceHashRef",
    "ExactToolRef",
    "IdempotencyStrategy",
    "ModelIdentifier",
    "ObservationStatus",
    "PlannerRequest",
    "PlannerTurn",
    "PlannerTurnKind",
    "ProposedInputRequest",
    "ProposedToolCall",
    "RedactionPolicy",
    "ReconciliationStrategy",
    "ResourceBinding",
    "RiskAssessment",
    "RiskClassificationStatus",
    "RiskLevel",
    "SchemaRef",
    "SideEffectKind",
    "StrictContract",
    "SupervisionMode",
    "TerminalReason",
    "ToolCatalogEntry",
    "ToolConcurrency",
    "ToolExecutionContext",
    "ToolName",
    "ToolObservation",
    "ToolVersion",
    "VersionedRef",
]
