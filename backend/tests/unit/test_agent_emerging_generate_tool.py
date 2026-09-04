from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from artifex.agent import action_runtime as action_runtime_module
from artifex.agent.action_runtime import PostgresToolActionPort
from artifex.agent.contracts import (
    AgentDecisionResume,
    AgentPendingAction,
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
    VersionedRef,
)
from artifex.agent.permissions import (
    AutomaticToolDecisionService,
    ToolAdmissionService,
)
from artifex.agent.security import (
    AgentCapability,
    SafetyDecision,
    SafetyGateway,
    ToolActionRequest,
    default_manifests,
)
from artifex.agent.tools import ToolCallPipeline, ToolRegistry
from artifex.agent.tools.emerging_jobs_generate import (
    EMERGING_GENERATE_TOOL,
    EmergingGenerateToolInput,
    EmergingGenerateToolOutput,
    emerging_generate_output,
    emerging_generate_safe_summary,
)
from artifex.identity.permissions import Permission
from artifex.models.agent_action import AgentActionStatus
from artifex.models.enums import JobLevel


_DIGEST = "a" * 64


def test_emerging_generate_tool_freezes_exact_write_contract() -> None:
    contract = EMERGING_GENERATE_TOOL.spec.contract

    assert (EMERGING_GENERATE_TOOL.spec.name, EMERGING_GENERATE_TOOL.spec.version) == (
        "emerging_jobs.generate",
        "1",
    )
    assert contract.risk_level is RiskLevel.R2
    assert contract.impact_class == "publish_generated_role"
    assert contract.side_effect_kind is SideEffectKind.LOCAL_TRANSACTION
    assert contract.idempotency is IdempotencyStrategy.INVOCATION_KEY
    assert contract.reconciliation is ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY
    assert contract.concurrency is ToolConcurrency.SERIAL
    assert contract.required_permissions == (Permission.CATALOG_EDIT,)
    assert contract.allowed_modes == (SupervisionMode.ASK_ME,)
    assert contract.allowed_decision_sources == (
        DecisionSource.AI,
        DecisionSource.HUMAN,
    )
    assert len(EMERGING_GENERATE_TOOL.spec.digest) == 64


def test_emerging_generate_security_manifest_requires_scope_and_approval() -> None:
    manifests = default_manifests()
    manifest = manifests["emerging_jobs.generate"]
    gateway = SafetyGateway(manifests=manifests)
    action = ToolActionRequest(
        action_id="action-emerging-generate",
        run_id="run-1",
        workspace_id="workspace_1",
        tool_name="emerging_jobs.generate",
        arguments={"direction": "大模型评测与红队对抗工程方向"},
    )
    capability = AgentCapability(
        allowed_tools=frozenset({"emerging_jobs.generate"}),
        readable_resources=frozenset({"jobs", "knowledge", "ecosystem_trends"}),
        writable_resources=frozenset(),
        allowed_workspace_ids=frozenset({"workspace_1"}),
        max_risk_level=RiskLevel.R2,
    )

    assert manifest.default_risk is RiskLevel.R2
    assert manifest.persistent_side_effect is True
    assert manifest.write_resources == frozenset({"jobs", "data_sources"})
    assert manifest.approval_required is True

    missing_scope = asyncio.run(gateway.evaluate_action(action, capability))
    assert missing_scope.reason_code == "AGENT_RESOURCE_SCOPE_DENIED"

    granted = capability.model_copy(
        update={"writable_resources": frozenset({"jobs", "data_sources"})}
    )
    pending = asyncio.run(gateway.evaluate_action(action, granted))
    assert pending.decision is SafetyDecision.ASK_USER
    assert pending.reason_code == "AGENT_APPROVAL_REQUIRED"


def test_emerging_generate_input_is_bounded() -> None:
    value = EmergingGenerateToolInput(direction="  大模型   评测方向  ")
    assert value.direction == "大模型 评测方向"
    assert value.allow_web_search is True
    assert value.level is None
    assert EmergingGenerateToolInput(
        direction="大模型评测与红队对抗工程",
        field="software_development",
        level=JobLevel.SENIOR,
        allow_web_search=False,
    ).level is JobLevel.SENIOR
    with pytest.raises(ValidationError):
        EmergingGenerateToolInput(direction="太短")
    with pytest.raises(ValidationError):
        EmergingGenerateToolInput(direction="x" * 1001)
    with pytest.raises(ValidationError):
        EmergingGenerateToolInput(direction="大模型评测与红队对抗工程", field="Software")
    with pytest.raises(ValidationError):
        EmergingGenerateToolInput(direction="大模型评测与红队对抗工程", level="principal")


def test_emerging_generate_pipeline_waits_for_human_decision() -> None:
    class _CapturingPort:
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
                summary={"effect": "publish_generated_role"},
            )

        async def execute(
            self,
            pending: AgentPendingAction,
            decision: AgentDecisionResume,
            *,
            context: ToolExecutionContext,
        ) -> object:
            self.executions.append((pending, decision, context))
            raise AssertionError("execute must not run before approval")

    port = _CapturingPort()
    registry = ToolRegistry((EMERGING_GENERATE_TOOL,))
    pipeline = ToolCallPipeline(registry, ToolAdmissionService(), port)

    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_generate_1",
                tool_name="emerging_jobs.generate",
                tool_version="1",
                arguments={"direction": "大模型评测与红队对抗工程"},
            ),
            context=_generate_context(),
        )
    )

    assert observation.status is ObservationStatus.WAITING_HUMAN
    assert observation.error_code == "HUMAN_DECISION_REQUIRED"
    assert observation.pending_action is not None
    assert len(port.proposals) == 1
    proposed_value = port.proposals[0][1]
    assert isinstance(proposed_value, EmergingGenerateToolInput)
    assert not port.executions


def test_emerging_generate_approval_only_handler_is_a_tripwire() -> None:
    with pytest.raises(
        RuntimeError,
        match="must execute through the approved Action port",
    ):
        asyncio.run(
            EMERGING_GENERATE_TOOL.handler.invoke(
                EmergingGenerateToolInput(direction="大模型评测与红队对抗工程"),
                context=_generate_context(),
            )
        )


@pytest.mark.parametrize(
    ("message", "allowed"),
    [
        ("帮我生成并发布一个新兴岗位", True),
        ("请基于现有语料创建一个新岗位", True),
        ("Please generate and publish a new emerging role", True),
        ("把 AI 评测工程师这个新岗位发布进岗位库", True),
        ("不要帮我生成新岗位", False),
        ("请问什么是新兴岗位？", False),
        ("帮我看看已有的新兴岗位趋势", False),
        ("随便发点什么", False),
    ],
)
def test_emerging_generate_automatic_decision_requires_explicit_intent(
    message: str,
    allowed: bool,
) -> None:
    decision = AutomaticToolDecisionService().decide(
        EMERGING_GENERATE_TOOL,
        user_message=message,
    )
    assert decision.allowed is allowed
    assert (decision.error_code is None) is allowed


def test_emerging_generate_safe_summary_is_bounded_and_deterministic() -> None:
    value = EmergingGenerateToolInput(
        direction="大模型评测与红队对抗工程",
        level=JobLevel.SENIOR,
    )
    summary = emerging_generate_safe_summary(value)

    assert summary["direction"] == "大模型评测与红队对抗工程"
    assert summary["level"] == "senior"
    assert summary["allow_web_search"] is True
    assert summary["target"] == "workspace_job_catalog"
    assert summary["effect"] == "publish_generated_role"
    assert emerging_generate_safe_summary(
        EmergingGenerateToolInput(direction="大模型评测与红队对抗工程", level=JobLevel.SENIOR)
    ) == summary


def test_emerging_generate_output_is_a_bounded_safe_projection() -> None:
    result = _publish_result()
    output = emerging_generate_output(result)

    assert isinstance(output, EmergingGenerateToolOutput)
    assert output.job_id == "job_gen_1"
    assert output.job_number == "JOB-0001"
    assert output.status == "published"
    assert output.version == 1
    assert output.skill_count == 3
    assert output.overall_quality_score == 82.5
    assert output.effect == "publish_generated_role"
    assert output.idempotent_replay is False


def test_execute_emerging_generate_requires_service_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """没有注入生成服务工厂时 fail-closed，不产生任何成功输出。"""
    port = _build_execution_port(monkeypatch, factory=None)

    observation = asyncio.run(
        port._execute_emerging_generate(
            _FakeSession(),
            pending=object(),
            decision_resume=object(),
            locked=_locked(),
            repository=object(),
            invocation=_invocation(),
            action=_action(),
            decision=SimpleNamespace(),
            context=_generate_context(),
            live=SimpleNamespace(permissions=()),
        )
    )

    assert observation.error_code == "TOOL_ACTION_UNSUPPORTED"
    port._fail_execution.assert_awaited_once()
    assert port._fail_execution.await_args.kwargs["error_code"] == (
        "TOOL_ACTION_UNSUPPORTED"
    )


def test_execute_emerging_generate_maps_service_failure_to_error_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """生成服务的证据不足异常映射为稳定错误码，并回滚会话。"""
    from artifex.discovery.job_generator import JobGenerationEvidenceInsufficientError

    session = _FakeSession()
    service = SimpleNamespace(
        generate_and_publish=AsyncMock(
            side_effect=JobGenerationEvidenceInsufficientError(
                "参考岗位证据不足",
            )
        )
    )
    port = _build_execution_port(monkeypatch, factory=lambda _session: service)

    asyncio.run(
        port._execute_emerging_generate(
            session,
            pending=object(),
            decision_resume=object(),
            locked=_locked(),
            repository=object(),
            invocation=_invocation(),
            action=_action(),
            decision=SimpleNamespace(),
            context=_generate_context(),
            live=SimpleNamespace(permissions=()),
        )
    )

    assert port._fail_execution.await_args.kwargs["error_code"] == (
        "JOB_GENERATION_EVIDENCE_INSUFFICIENT"
    )
    port._succeed_execution.assert_not_awaited()
    session.rollback.assert_awaited()


def test_execute_emerging_generate_publishes_and_reports_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """批准后调用定向生成服务，幂等键由 action id 派生，输出安全投影。"""
    session = _FakeSession()
    result = _publish_result()
    service = SimpleNamespace(
        generate_and_publish=AsyncMock(return_value=result)
    )
    port = _build_execution_port(monkeypatch, factory=lambda _session: service)

    observation = asyncio.run(
        port._execute_emerging_generate(
            session,
            pending=object(),
            decision_resume=object(),
            locked=_locked(),
            repository=object(),
            invocation=_invocation(),
            action=_action(),
            decision=SimpleNamespace(),
            context=_generate_context(),
            live=SimpleNamespace(permissions=()),
        )
    )

    assert observation.error_code is None
    port._fail_execution.assert_not_awaited()
    port._succeed_execution.assert_awaited_once()
    kwargs = service.generate_and_publish.await_args.kwargs
    assert kwargs["direction"] == "大模型评测与红队对抗工程"
    assert kwargs["idempotency_key"] == "agent-action:agact_1"
    assert kwargs["request_id"] == "agent-action:agact_1"
    assert kwargs["allow_web_search"] is True
    action = port._succeed_execution.await_args.kwargs["action"]
    assert action.status == AgentActionStatus.EXECUTING.value
    assert action.row_version == 2
    output = port._succeed_execution.await_args.kwargs["output"]
    assert output["job_id"] == "job_gen_1"
    assert output["effect"] == "publish_generated_role"


def _build_execution_port(monkeypatch, *, factory) -> PostgresToolActionPort:
    def _validate(_invocation, _action):
        return (
            EmergingGenerateToolInput(direction="大模型评测与红队对抗工程"),
            object(),
        )

    monkeypatch.setattr(
        action_runtime_module,
        "validate_emerging_generate_action",
        _validate,
    )
    port = PostgresToolActionPort(
        lambda: object(),
        SimpleNamespace(workspace_id="workspace_1", run_id="run_1"),
        SimpleNamespace(),
        directed_job_generation_factory=factory,
    )
    port._fail_execution = AsyncMock(
        return_value=SimpleNamespace(
            status=ObservationStatus.FAILED,
            error_code="TOOL_ACTION_UNSUPPORTED",
        )
    )
    port._succeed_execution = AsyncMock(
        return_value=SimpleNamespace(
            status=ObservationStatus.SUCCEEDED,
            error_code=None,
        )
    )
    port._relock_approved_execution = AsyncMock(
        return_value=SimpleNamespace(
            locked=_locked(),
            live=SimpleNamespace(permissions=()),
            repository=object(),
            invocation=_invocation(),
            action=_action(),
            decision=SimpleNamespace(),
            replay=None,
            error_code=None,
        )
    )
    return port


def _publish_result() -> SimpleNamespace:
    return SimpleNamespace(
        job_id="job_gen_1",
        job_number="JOB-0001",
        job_name="AI 评测工程师",
        field="artificial_intelligence",
        level="senior",
        status="published",
        source_id="src_gen",
        source_name="AI 新岗位发现",
        job_version_id="jobv_gen_1",
        version=1,
        extraction_revision_id="rev_gen_1",
        extraction_revision_no=1,
        definition="负责" + "评测" * 100,
        responsibilities=("设计评测方案",),
        application_scenarios=("模型上线评估",),
        skills=({"skill_id": "s1"}, {"skill_id": "s2"}, {"skill_id": "s3"}),
        direction="大模型评测与红队对抗工程",
        generation_summary="基于已发布岗位与生态趋势生成",
        generated_quality=SimpleNamespace(overall_score=82.5),
        reference_jobs=(),
        matched_topics=(),
        web_sources=(),
        discovery_candidate_count=2,
        model_name="test-model",
        prompt_version="directed-job-generation/1.5.0",
        llm_requests=1,
        input_tokens=100,
        output_tokens=200,
        latency_ms=10.0,
        estimated_cost_cny=None,
        idempotent_replay=False,
    )


def _locked():
    return SimpleNamespace(
        run=SimpleNamespace(workspace_id="workspace_1"),
        now=SimpleNamespace(),
    )


def _invocation():
    return SimpleNamespace(
        tool_name="emerging_jobs.generate",
        tool_version="1",
        tool_spec_digest=EMERGING_GENERATE_TOOL.spec.digest,
        call_id="call_1",
        input_digest="b" * 64,
    )


def _action():
    return SimpleNamespace(
        action_id="agact_1",
        invocation_id="aginv_1",
        status=AgentActionStatus.APPROVED.value,
        row_version=1,
        updated_at=None,
    )


class _FakeSession:
    def __init__(self) -> None:
        self.rollback = AsyncMock()


def _generate_context() -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="定向生成并发布新岗位",
        mode=SupervisionMode.ASK_ME,
        permissions=(Permission.AGENT_RUN, Permission.CATALOG_EDIT),
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )

