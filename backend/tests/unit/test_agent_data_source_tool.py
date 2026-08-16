from __future__ import annotations

import asyncio

import pytest
from pydantic import ValidationError

from artifex.agent.contracts import (
    AgentDecisionResume,
    AgentPendingAction,
    DecisionOutcome,
    DecisionSource,
    IdempotencyStrategy,
    ObservationStatus,
    ProposedToolCall,
    ReconciliationStrategy,
    RiskLevel,
    SideEffectKind,
    SupervisionMode,
    ToolConcurrency,
    ToolExecutionContext,
    ToolObservation,
    VersionedRef,
)
from artifex.agent.permissions import ToolAdmissionService
from artifex.agent.tools import ToolCallPipeline, ToolRegistry
from artifex.agent.tools.data_sources import (
    CreateDataSourceToolInput,
    DATA_SOURCE_CREATE_TOOL,
)
from artifex.agent.tools.execution import invocation_signature
from artifex.identity.permissions import Permission


_DIGEST = "a" * 64


class CapturingActionPort:
    def __init__(self) -> None:
        self.proposals = []
        self.executions = []

    async def propose(
        self,
        tool,
        value,
        call,
        *,
        context,
        risk,
        input_digest,
    ) -> AgentPendingAction:
        self.proposals.append((tool, value, call, context, risk, input_digest))
        return AgentPendingAction(
            action_id="agact_1",
            action_version=1,
            action_digest=_DIGEST,
            invocation_id="aginv_1",
            call_id=call.call_id,
            tool_name=call.tool_name,
            tool_version=call.tool_version,
            input_digest=input_digest,
            risk_level=risk.effective_risk,
            summary={"name": value.name},
        )

    async def execute(
        self,
        pending: AgentPendingAction,
        decision: AgentDecisionResume,
        *,
        context: ToolExecutionContext,
    ) -> ToolObservation:
        self.executions.append((pending, decision, context))
        return ToolObservation(
            call_id=pending.call_id,
            tool_name=pending.tool_name,
            tool_version=pending.tool_version,
            status=ObservationStatus.SUCCEEDED,
            output={"source_id": "src_1"},
            input_digest=pending.input_digest,
        )


def test_data_source_create_tool_freezes_exact_write_contract() -> None:
    contract = DATA_SOURCE_CREATE_TOOL.spec.contract

    assert (DATA_SOURCE_CREATE_TOOL.spec.name, DATA_SOURCE_CREATE_TOOL.spec.version) == (
        "data_sources.create",
        "1",
    )
    assert contract.risk_level is RiskLevel.R2
    assert contract.impact_class == "data_source_create"
    assert contract.side_effect_kind is SideEffectKind.LOCAL_TRANSACTION
    assert contract.idempotency is IdempotencyStrategy.INVOCATION_KEY
    assert contract.reconciliation is ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY
    assert contract.concurrency is ToolConcurrency.SERIAL
    assert contract.required_permissions == (Permission.DATA_MANAGE,)
    assert contract.allowed_modes == (SupervisionMode.ASK_ME,)
    assert contract.allowed_decision_sources == (
        DecisionSource.AI,
        DecisionSource.HUMAN,
    )
    assert len(DATA_SOURCE_CREATE_TOOL.spec.digest) == 64


@pytest.mark.parametrize(
    "base_url",
    [
        "https://user:password@jobs.example.com",
        "https://jobs.example.com?token=secret",
        "https://jobs.example.com#private",
    ],
)
def test_data_source_create_tool_rejects_credentials_in_reviewed_url(
    base_url: str,
) -> None:
    with pytest.raises(ValidationError):
        CreateDataSourceToolInput(
            name="示例招聘站",
            source_type="job_board",
            base_url=base_url,
            trust_level="high",
        )


def test_data_source_create_pipeline_persists_action_before_handler_execution() -> None:
    port = CapturingActionPort()
    registry = ToolRegistry((DATA_SOURCE_CREATE_TOOL,))
    pipeline = ToolCallPipeline(registry, ToolAdmissionService(), port)

    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_create_source_1",
                tool_name="data_sources.create",
                tool_version="1",
                arguments={
                    "name": "示例招聘站",
                    "source_type": "job_board",
                    "base_url": "https://jobs.example.com",
                    "license": "authorized",
                    "trust_level": "high",
                    "description": "经授权的职位数据源",
                },
            ),
            context=_context(),
        )
    )

    assert observation.status is ObservationStatus.WAITING_HUMAN
    assert observation.error_code == "HUMAN_DECISION_REQUIRED"
    assert observation.pending_action is not None
    assert observation.pending_action.action_id == "agact_1"
    assert len(port.proposals) == 1
    proposed_value = port.proposals[0][1]
    proposed_call = port.proposals[0][2]
    assert isinstance(proposed_value, CreateDataSourceToolInput)
    assert proposed_call.arguments["base_url"] == "https://jobs.example.com/"
    assert observation.input_digest == invocation_signature(proposed_call)
    assert not port.executions


def test_data_source_create_pipeline_resumes_only_the_bound_decision() -> None:
    port = CapturingActionPort()
    registry = ToolRegistry((DATA_SOURCE_CREATE_TOOL,))
    pipeline = ToolCallPipeline(registry, ToolAdmissionService(), port)
    pending = AgentPendingAction(
        action_id="agact_1",
        action_version=1,
        action_digest=_DIGEST,
        invocation_id="aginv_1",
        call_id="call_create_source_1",
        tool_name="data_sources.create",
        tool_version="1",
        input_digest="b" * 64,
        risk_level=RiskLevel.R2,
        summary={"name": "示例招聘站"},
    )
    decision = AgentDecisionResume(
        decision_id="agdec_1",
        action_id=pending.action_id,
        action_version=pending.action_version,
        action_digest=pending.action_digest,
        outcome=DecisionOutcome.APPROVE,
    )

    result = asyncio.run(
        pipeline.resume_action(pending, decision, context=_context())
    )

    assert result.status is ObservationStatus.SUCCEEDED
    assert result.output == {"source_id": "src_1"}
    assert port.executions == [(pending, decision, _context())]


def _context() -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="创建经批准的数据源",
        mode=SupervisionMode.ASK_ME,
        permissions=(Permission.AGENT_RUN, Permission.DATA_MANAGE),
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )
