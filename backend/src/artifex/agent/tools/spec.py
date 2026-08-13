"""Typed Tool contracts separated from runtime handlers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel, Field, field_validator, model_validator

from artifex.agent.contracts import (
    DecisionSource,
    ExactToolRef,
    IdempotencyStrategy,
    Identifier,
    NonEmptyString,
    RedactionPolicy,
    ReconciliationStrategy,
    RiskAssessment,
    RiskClassificationStatus,
    RiskLevel,
    SchemaRef,
    SideEffectKind,
    StrictContract,
    SupervisionMode,
    ToolConcurrency,
    ToolExecutionContext,
    ToolName,
    ToolVersion,
    VersionedRef,
)
from artifex.agent.digest import schema_digest, tool_spec_digest
from artifex.identity.permissions import Permission


InputT = TypeVar("InputT", bound=BaseModel)
OutputT = TypeVar("OutputT", bound=BaseModel)


class ToolSpecContract(StrictContract):
    """Serializable and digestable security contract for one exact Tool version."""

    name: ToolName
    version: ToolVersion
    description: NonEmptyString
    input_schema: SchemaRef
    output_schema: SchemaRef
    required_permissions: tuple[Permission, ...]
    allowed_modes: tuple[SupervisionMode, ...]
    allowed_decision_sources: tuple[DecisionSource, ...]
    risk_level: RiskLevel
    impact_class: Identifier
    side_effect_kind: SideEffectKind
    idempotency: IdempotencyStrategy
    provider_idempotency_required: bool
    reconciliation: ReconciliationStrategy
    concurrency: ToolConcurrency
    timeout_seconds: float = Field(gt=0, le=300)
    max_calls_per_run: int = Field(ge=1, le=100)
    redaction_policy: RedactionPolicy

    @field_validator("required_permissions", "allowed_modes")
    @classmethod
    def normalize_required_sets(cls, values: tuple) -> tuple:
        if not values:
            raise ValueError("Tool security allowlists cannot be empty")
        if len(values) != len(set(values)):
            raise ValueError("Tool security allowlists must be unique")
        return tuple(sorted(values, key=str))

    @field_validator("allowed_decision_sources")
    @classmethod
    def normalize_decision_sources(
        cls,
        values: tuple[DecisionSource, ...],
    ) -> tuple[DecisionSource, ...]:
        if len(values) != len(set(values)):
            raise ValueError("Tool decision sources must be unique")
        return tuple(sorted(values, key=str))

    @model_validator(mode="after")
    def validate_safety_contract(self) -> ToolSpecContract:
        if self.risk_level <= RiskLevel.R1:
            if self.side_effect_kind is not SideEffectKind.NONE:
                raise ValueError("R0/R1 Tools cannot declare side effects")
            if self.idempotency is not IdempotencyStrategy.NONE:
                raise ValueError("read-only Tools do not use a write idempotency strategy")
            if self.provider_idempotency_required:
                raise ValueError("read-only Tools cannot require provider idempotency")
            if self.reconciliation is not ReconciliationStrategy.NONE:
                raise ValueError("read-only Tools cannot declare reconciliation")
            if self.allowed_decision_sources:
                raise ValueError("R0/R1 Tools execute without a Decision actor")
            return self

        if self.side_effect_kind is SideEffectKind.NONE:
            raise ValueError("R2/R3 Tools must declare their side-effect boundary")
        if self.idempotency is IdempotencyStrategy.NONE:
            raise ValueError("R2/R3 Tools require a deterministic idempotency strategy")
        if not self.allowed_decision_sources:
            raise ValueError("R2/R3 Tools require an exact Decision source allowlist")
        if self.concurrency is not ToolConcurrency.SERIAL:
            raise ValueError("R2/R3 Tools must execute serially")
        if self.side_effect_kind is SideEffectKind.EXTERNAL:
            if not self.provider_idempotency_required:
                raise ValueError("external Tools require provider idempotency")
            if self.idempotency is not IdempotencyStrategy.PROVIDER_KEY:
                raise ValueError("external Tools require provider-key idempotency")
            if self.reconciliation is ReconciliationStrategy.NONE:
                raise ValueError("external Tools require reconciliation")
        return self


@dataclass(frozen=True, slots=True)
class ToolSpec(Generic[InputT, OutputT]):
    contract: ToolSpecContract
    input_model: type[InputT]
    output_model: type[OutputT]

    @property
    def name(self) -> str:
        return self.contract.name

    @property
    def version(self) -> str:
        return self.contract.version

    @property
    def digest(self) -> str:
        return tool_spec_digest(self.contract)

    @property
    def exact_ref(self) -> ExactToolRef:
        return ExactToolRef(
            name=self.name,
            version=self.version,
            impact_class=self.contract.impact_class,
            tool_spec_digest=self.digest,
            declared_risk=self.contract.risk_level,
            required_permissions=self.contract.required_permissions,
        )


class ToolHandler(Protocol, Generic[InputT, OutputT]):
    async def invoke(
        self,
        value: InputT,
        *,
        context: ToolExecutionContext,
    ) -> OutputT: ...


class RiskClassifier(Protocol, Generic[InputT]):
    async def classify(
        self,
        spec: ToolSpec[InputT, BaseModel],
        value: InputT,
        *,
        context: ToolExecutionContext,
    ) -> RiskAssessment: ...


@dataclass(frozen=True, slots=True)
class RegisteredTool(Generic[InputT, OutputT]):
    spec: ToolSpec[InputT, OutputT]
    handler: ToolHandler[InputT, OutputT]
    risk_classifier: RiskClassifier[InputT]


class DeclaredRiskClassifier:
    """Deterministic baseline classifier that can never lower declared risk."""

    def __init__(self, *, revision: int = 1) -> None:
        self._ref = VersionedRef(id="declared_risk_classifier", revision=revision)

    async def classify(
        self,
        spec: ToolSpec,
        value: BaseModel,
        *,
        context: ToolExecutionContext,
    ) -> RiskAssessment:
        del value, context
        return RiskAssessment(
            declared_risk=spec.contract.risk_level,
            classifier_ref=self._ref,
            status=RiskClassificationStatus.CLASSIFIED,
            classified_risk=spec.contract.risk_level,
            effective_risk=spec.contract.risk_level,
            reason_code="declared_risk",
        )


def build_tool_spec(
    *,
    name: str,
    version: str,
    description: str,
    input_model: type[InputT],
    output_model: type[OutputT],
    required_permissions: tuple[Permission, ...],
    allowed_modes: tuple[SupervisionMode, ...],
    allowed_decision_sources: tuple[DecisionSource, ...],
    risk_level: RiskLevel,
    impact_class: str,
    side_effect_kind: SideEffectKind,
    idempotency: IdempotencyStrategy,
    provider_idempotency_required: bool,
    reconciliation: ReconciliationStrategy,
    concurrency: ToolConcurrency,
    timeout_seconds: float,
    max_calls_per_run: int,
    redaction_policy: RedactionPolicy,
    input_schema_version: str = "1",
    output_schema_version: str = "1",
) -> ToolSpec[InputT, OutputT]:
    if not issubclass(input_model, BaseModel) or not issubclass(output_model, BaseModel):
        raise TypeError("Tool input and output must be Pydantic BaseModel classes")
    input_schema = input_model.model_json_schema()
    output_schema = output_model.model_json_schema()
    contract = ToolSpecContract(
        name=name,
        version=version,
        description=description,
        input_schema=SchemaRef(
            id=f"{name}.input",
            version=input_schema_version,
            sha256=schema_digest(input_schema),
        ),
        output_schema=SchemaRef(
            id=f"{name}.output",
            version=output_schema_version,
            sha256=schema_digest(output_schema),
        ),
        required_permissions=required_permissions,
        allowed_modes=allowed_modes,
        allowed_decision_sources=allowed_decision_sources,
        risk_level=risk_level,
        impact_class=impact_class,
        side_effect_kind=side_effect_kind,
        idempotency=idempotency,
        provider_idempotency_required=provider_idempotency_required,
        reconciliation=reconciliation,
        concurrency=concurrency,
        timeout_seconds=timeout_seconds,
        max_calls_per_run=max_calls_per_run,
        redaction_policy=redaction_policy,
    )
    return ToolSpec(
        contract=contract,
        input_model=input_model,
        output_model=output_model,
    )


def validate_registered_tool(tool: RegisteredTool) -> None:
    validated_contract = ToolSpecContract.model_validate(
        tool.spec.contract.model_dump(mode="python")
    )
    if validated_contract != tool.spec.contract:
        raise ValueError("Tool contract is not in canonical validated form")
    expected_input = schema_digest(tool.spec.input_model.model_json_schema())
    expected_output = schema_digest(tool.spec.output_model.model_json_schema())
    if expected_input != tool.spec.contract.input_schema.sha256:
        raise ValueError("Tool input model no longer matches its frozen Schema digest")
    if expected_output != tool.spec.contract.output_schema.sha256:
        raise ValueError("Tool output model no longer matches its frozen Schema digest")


__all__ = [
    "DeclaredRiskClassifier",
    "InputT",
    "OutputT",
    "RegisteredTool",
    "RiskClassifier",
    "ToolHandler",
    "ToolSpec",
    "ToolSpecContract",
    "build_tool_spec",
    "validate_registered_tool",
]
