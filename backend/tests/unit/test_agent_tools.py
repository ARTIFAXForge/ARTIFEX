from __future__ import annotations

import asyncio
from dataclasses import replace

from pydantic import BaseModel, ConfigDict, ValidationError
import pytest

from artifex.agent.contracts import (
    DecisionSource,
    IdempotencyStrategy,
    ObservationStatus,
    ProposedToolCall,
    RedactionPolicy,
    ReconciliationStrategy,
    RiskLevel,
    SideEffectKind,
    SupervisionMode,
    ToolConcurrency,
    ToolExecutionContext,
    VersionedRef,
)
from artifex.agent.errors import ToolRegistrationError
from artifex.agent.permissions import ToolAdmissionService
from artifex.agent.tools import (
    DeclaredRiskClassifier,
    RegisteredTool,
    ToolCallPipeline,
    ToolRegistry,
    build_tool_spec,
)
from artifex.identity.permissions import Permission


class LookupInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str


class LookupOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int


class CountingHandler:
    def __init__(self, output: object | None = None) -> None:
        self.calls = 0
        self.output = output if output is not None else LookupOutput(count=1)

    async def invoke(self, value: LookupInput, *, context) -> object:
        del value, context
        self.calls += 1
        return self.output


class BrokenRiskClassifier:
    async def classify(self, spec, value, *, context):
        del spec, value, context
        raise RuntimeError("classifier offline")


class DowngradingRiskClassifier:
    async def classify(self, spec, value, *, context):
        del value, context
        valid = await DeclaredRiskClassifier().classify(
            spec,
            LookupInput(query="unused"),
            context=_context(),
        )
        return valid.model_copy(
            update={"classified_risk": RiskLevel.R0, "effective_risk": RiskLevel.R0}
        )


def test_registry_rejects_duplicate_exact_tool_and_r3() -> None:
    tool = _registered_tool()

    with pytest.raises(ToolRegistrationError) as duplicate:
        ToolRegistry([tool, tool])
    assert duplicate.value.code == "TOOL_DUPLICATE"

    r3 = _registered_tool(
        risk_level=RiskLevel.R3,
        side_effect_kind=SideEffectKind.LOCAL_TRANSACTION,
        idempotency=IdempotencyStrategy.BUSINESS_KEY,
        concurrency=ToolConcurrency.SERIAL,
        allowed_decision_sources=(DecisionSource.HUMAN,),
    )
    with pytest.raises(ToolRegistrationError) as too_risky:
        ToolRegistry([r3])
    assert too_risky.value.code == "TOOL_RISK_NOT_REGISTERABLE"


def test_tool_spec_rejects_unsafe_side_effect_contracts() -> None:
    with pytest.raises(ValidationError, match="R0/R1 Tools cannot declare"):
        _registered_tool(side_effect_kind=SideEffectKind.LOCAL_TRANSACTION)
    with pytest.raises(ValidationError, match="idempotency"):
        _registered_tool(
            risk_level=RiskLevel.R2,
            side_effect_kind=SideEffectKind.LOCAL_TRANSACTION,
            allowed_decision_sources=(DecisionSource.HUMAN,),
            concurrency=ToolConcurrency.SERIAL,
        )


def test_registry_revalidates_a_model_copy_that_bypassed_contract_validators() -> None:
    tool = _registered_tool()
    unsafe_contract = tool.spec.contract.model_copy(
        update={"side_effect_kind": SideEffectKind.LOCAL_TRANSACTION}
    )
    unsafe_tool = replace(
        tool,
        spec=replace(tool.spec, contract=unsafe_contract),
    )

    with pytest.raises(ToolRegistrationError) as rejected:
        ToolRegistry([unsafe_tool])
    assert rejected.value.code == "TOOL_SPEC_MISMATCH"
    with pytest.raises(ValidationError, match="provider idempotency"):
        _registered_tool(
            risk_level=RiskLevel.R2,
            side_effect_kind=SideEffectKind.EXTERNAL,
            idempotency=IdempotencyStrategy.PROVIDER_KEY,
            allowed_decision_sources=(DecisionSource.HUMAN,),
            concurrency=ToolConcurrency.SERIAL,
            reconciliation=ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY,
        )


def test_pipeline_executes_valid_r0_and_validates_output() -> None:
    handler = CountingHandler()
    tool = _registered_tool(handler=handler)
    pipeline = ToolCallPipeline(ToolRegistry([tool]), ToolAdmissionService())

    success = asyncio.run(
        pipeline.execute(_call(), context=_context())
    )
    assert success.status is ObservationStatus.SUCCEEDED
    assert success.output == {"count": 1}
    assert handler.calls == 1

    invalid_output_handler = CountingHandler(output={"unexpected": True})
    invalid_output_tool = _registered_tool(handler=invalid_output_handler)
    invalid_output = asyncio.run(
        ToolCallPipeline(
            ToolRegistry([invalid_output_tool]),
            ToolAdmissionService(),
        ).execute(_call(), context=_context())
    )
    assert invalid_output.status is ObservationStatus.FAILED
    assert invalid_output.error_code == "TOOL_OUTPUT_INVALID"


def test_pipeline_rejects_invalid_input_permission_and_classifier_failure() -> None:
    handler = CountingHandler()
    tool = _registered_tool(handler=handler)
    pipeline = ToolCallPipeline(ToolRegistry([tool]), ToolAdmissionService())

    invalid = asyncio.run(
        pipeline.execute(
            _call(arguments={"query": "python", "extra": "forbidden"}),
            context=_context(),
        )
    )
    assert invalid.status is ObservationStatus.INVALID
    assert invalid.error_code == "TOOL_INPUT_INVALID"

    missing_permission = asyncio.run(
        pipeline.execute(
            _call(),
            context=_context(permissions=(Permission.AGENT_RUN,)),
        )
    )
    assert missing_permission.status is ObservationStatus.DENIED
    assert missing_permission.error_code == "TOOL_PERMISSION_MISSING"

    broken_tool = _registered_tool(
        handler=handler,
        risk_classifier=BrokenRiskClassifier(),
    )
    classifier_failed = asyncio.run(
        ToolCallPipeline(
            ToolRegistry([broken_tool]),
            ToolAdmissionService(),
        ).execute(_call(), context=_context())
    )
    assert classifier_failed.status is ObservationStatus.DENIED
    assert classifier_failed.error_code == "RISK_CLASSIFICATION_ERROR"
    assert handler.calls == 0

    downgraded_tool = _registered_tool(
        handler=handler,
        risk_classifier=DowngradingRiskClassifier(),
        risk_level=RiskLevel.R2,
        side_effect_kind=SideEffectKind.LOCAL_TRANSACTION,
        idempotency=IdempotencyStrategy.BUSINESS_KEY,
        concurrency=ToolConcurrency.SERIAL,
        allowed_decision_sources=(DecisionSource.HUMAN,),
    )
    downgraded = asyncio.run(
        ToolCallPipeline(
            ToolRegistry([downgraded_tool]),
            ToolAdmissionService(),
        ).execute(_call(), context=_context())
    )
    assert downgraded.status is ObservationStatus.DENIED
    assert downgraded.error_code == "RISK_CLASSIFICATION_ERROR"
    assert handler.calls == 0


def test_tool_call_rejects_non_finite_json_before_execution() -> None:
    with pytest.raises(ValidationError, match="finite number"):
        ProposedToolCall(
            call_id="call-1",
            tool_name="analysis.lookup",
            tool_version="1",
            arguments={"query": float("nan")},
        )


def test_r2_waits_for_formal_human_decision_and_never_calls_handler() -> None:
    handler = CountingHandler()
    tool = _registered_tool(
        handler=handler,
        risk_level=RiskLevel.R2,
        side_effect_kind=SideEffectKind.LOCAL_TRANSACTION,
        idempotency=IdempotencyStrategy.BUSINESS_KEY,
        concurrency=ToolConcurrency.SERIAL,
        allowed_decision_sources=(DecisionSource.HUMAN,),
    )
    observation = asyncio.run(
        ToolCallPipeline(
            ToolRegistry([tool]),
            ToolAdmissionService(),
        ).execute(_call(), context=_context())
    )

    assert observation.status is ObservationStatus.WAITING_HUMAN
    assert observation.error_code == "HUMAN_DECISION_REQUIRED"
    assert handler.calls == 0


def test_runtime_risk_capability_denies_tool_before_handler() -> None:
    handler = CountingHandler()
    tool = _registered_tool(handler=handler, risk_level=RiskLevel.R1)
    denied = asyncio.run(
        ToolCallPipeline(
            ToolRegistry([tool]),
            ToolAdmissionService(),
        ).execute(
            _call(),
            context=_context(maximum_tool_risk=RiskLevel.R0),
        )
    )

    assert denied.status is ObservationStatus.DENIED
    assert denied.error_code == "RISK_CAPABILITY_EXCEEDED"
    assert handler.calls == 0


def _registered_tool(
    *,
    handler: CountingHandler | None = None,
    risk_classifier=None,
    risk_level: RiskLevel = RiskLevel.R0,
    side_effect_kind: SideEffectKind = SideEffectKind.NONE,
    idempotency: IdempotencyStrategy = IdempotencyStrategy.NONE,
    concurrency: ToolConcurrency = ToolConcurrency.PARALLEL_READ,
    allowed_decision_sources: tuple[DecisionSource, ...] = (),
    reconciliation: ReconciliationStrategy = ReconciliationStrategy.NONE,
) -> RegisteredTool:
    spec = build_tool_spec(
        name="analysis.lookup",
        version="1",
        description="Read a bounded analysis projection",
        input_model=LookupInput,
        output_model=LookupOutput,
        required_permissions=(Permission.ANALYSIS_RUN,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        allowed_decision_sources=allowed_decision_sources,
        risk_level=risk_level,
        impact_class="analysis_read",
        side_effect_kind=side_effect_kind,
        idempotency=idempotency,
        provider_idempotency_required=False,
        reconciliation=reconciliation,
        concurrency=concurrency,
        timeout_seconds=2,
        max_calls_per_run=3,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    )
    return RegisteredTool(
        spec=spec,
        handler=handler or CountingHandler(),
        risk_classifier=risk_classifier or DeclaredRiskClassifier(),
    )


def _call(arguments: dict | None = None) -> ProposedToolCall:
    return ProposedToolCall(
        call_id="call-1",
        tool_name="analysis.lookup",
        tool_version="1",
        arguments=arguments or {"query": "python"},
    )


def _context(
    *,
    permissions: tuple[Permission, ...] = (
        Permission.AGENT_RUN,
        Permission.ANALYSIS_RUN,
    ),
    maximum_tool_risk: RiskLevel = RiskLevel.R2,
) -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run-1",
        authorization_snapshot_ref=VersionedRef(id="authz", revision=1),
        workspace_id="workspace-1",
        actor_id="actor-1",
        purpose="Answer an analysis question",
        mode=SupervisionMode.ASK_ME,
        permissions=permissions,
        maximum_tool_risk=maximum_tool_risk,
    )
